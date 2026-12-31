"""
Walk-forward (as-of) match features for the match-outcome model.

Every feature for a match dated D is computed from matches dated strictly
before D. Matches on the same date are featurised together from the same
state and only then used to update it, so same-day matches never see each
other's results. All state updates happen in date order, in one pass.

Prediction moments
------------------
* pre-toss  : playing XIs (official `info.players`), venue, city, history.
* post-toss : the above + toss winner and decision (hence who bats first).
Nothing from the match itself (innings, scores, result, player of match,
who batted/bowled) is ever used for that match's features.

Orientation
-----------
Rows are oriented A = team1 as listed by Cricsheet. Cricsheet lists the
side that batted first as team1 in ~89% of T20 men's matches, so raw
orientation leaks post-toss information. Every model feature is therefore
built antisymmetrically (A minus B, or a +/-1 indicator times a context
value) and models are trained on both orientations; see
`ml/models/match/model.py`.

Player identity
---------------
Players are keyed by Cricsheet registry id when available (66 distinct
names map to more than one registry id in T20 men's data, e.g. two
different "A Mishra"), falling back to the name.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]

BOWLER_WICKETS = frozenset(
    ["bowled", "caught", "caught and bowled", "lbw", "stumped", "hit wicket"]
)
NOT_OUT_KINDS = frozenset(["retired hurt", "retired not out"])


@dataclass
class FeatureConfig:
    half_life_days: float = 730.0  # decay of player stat sums
    player_k: float = 24.0  # player-Elo K (points split across the XI)
    team_k: float = 32.0  # team-name Elo K
    newcomer_offset: float = -30.0  # newcomer starts this far below known teammates
    shrink_balls: float = 120.0  # pseudo-balls for batting/bowling rate shrinkage
    shrink_outs: float = 4.0  # pseudo-dismissals for batting average shrinkage
    form_half_life_matches: float = 8.0
    elo_scale: float = 400.0

    def to_dict(self) -> dict:
        return dict(self.__dict__)


# ── Data loading ────────────────────────────────────────────────────────────


def load_inputs(fmt: str = "t20", gender: str = "male") -> dict[str, pd.DataFrame]:
    base = ROOT / "data" / "interim" / fmt / gender
    matches = pd.read_parquet(base / "matches.parquet")
    info = pd.read_parquet(base / "match_info.parquet")
    xi = pd.read_parquet(base / "playing_xi.parquet")
    balls = pd.read_parquet(
        base / "balls.parquet",
        columns=[
            "match_id",
            "innings_no",
            "batter_id",
            "bowler_id",
            "runs_batter",
            "runs_extras",
            "is_wide",
            "is_noball",
            "is_legal",
            "wicket_kind",
            "player_out_id",
        ],
    )
    innings = pd.read_parquet(base / "innings.parquet")
    matches["date"] = pd.to_datetime(matches["date"])
    return {"matches": matches, "info": info, "xi": xi, "balls": balls, "innings": innings}


def build_match_table(inp: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per match with label and pre-match context. Label rules:
    winner -> that team; tie decided by super over -> eliminator; tie with
    no eliminator, no result, or 'Awarded' -> label NaN (excluded from
    training and evaluation, but still processed for state where data
    exists)."""
    m = inp["matches"].merge(
        inp["info"][
            [
                "match_id",
                "team_type",
                "city",
                "outcome_result",
                "eliminator",
                "method",
                "event_name",
            ]
        ],
        on="match_id",
        how="left",
    )
    inn = inp["innings"]
    first = inn[(inn["innings_no"] == 1) & (~inn["is_super_over"])][["match_id", "batting_team"]]
    m = m.merge(first.rename(columns={"batting_team": "bat_first_team"}), on="match_id", how="left")
    # Who bats first is DERIVED from the toss (public before the first
    # ball), so it is computed from toss fields, not from the innings
    # table. The innings-derived value is kept only for auditing.
    tw, td = m["toss_winner"], m["toss_decision"]
    other = np.where(tw == m["team1"], m["team2"], m["team1"])
    m["bat_first_from_toss"] = np.where(td == "bat", tw, np.where(td == "field", other, None))
    win = m["winner"].where(m["winner"].notna(), m["eliminator"])
    win = win.where(m["method"] != "Awarded")
    m["label_winner"] = win
    m["y"] = np.where(win == m["team1"], 1.0, np.where(win == m["team2"], 0.0, np.nan))
    m["is_tie"] = m["outcome_result"] == "tie"
    return m.sort_values(["date", "match_id"]).reset_index(drop=True)


def player_match_lines(inp: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per (match, player) batting and bowling lines from ball-by-ball data.
    Used ONLY to update state after the match date has been featurised."""
    b = inp["balls"]
    legal = b["is_legal"].to_numpy()
    rb = b["runs_batter"].to_numpy()
    rx = b["runs_extras"].to_numpy()
    wide = b["is_wide"].to_numpy()
    nb = b["is_noball"].to_numpy()
    conceded = rb + np.where(wide | nb, rx, 0)
    kind = b["wicket_kind"].fillna("").to_numpy()
    bowl_w = np.isin(kind, list(BOWLER_WICKETS))
    df = pd.DataFrame(
        {
            "match_id": b["match_id"].to_numpy(),
            "batter": b["batter_id"].to_numpy(),
            "bowler": b["bowler_id"].to_numpy(),
            "bat_ball": (~wide).astype(float),  # balls faced: legal + no-balls
            "runs": rb.astype(float),
            "bowl_ball": legal.astype(float),
            "conceded": conceded.astype(float),
            "bowl_wkt": bowl_w.astype(float),
        }
    )
    bat = df.groupby(["match_id", "batter"], sort=False)[["bat_ball", "runs"]].sum()
    bowl = df.groupby(["match_id", "bowler"], sort=False)[
        ["bowl_ball", "conceded", "bowl_wkt"]
    ].sum()
    outs = b[(b["player_out_id"].notna()) & (~b["wicket_kind"].isin(NOT_OUT_KINDS))]
    outs = outs.groupby(["match_id", "player_out_id"], sort=False).size().rename("outs")
    bat.index.names = ["match_id", "player"]
    bowl.index.names = ["match_id", "player"]
    outs.index.names = ["match_id", "player"]
    lines = bat.join(bowl, how="outer").join(outs, how="outer").fillna(0.0).reset_index()
    return lines


# ── Online state ────────────────────────────────────────────────────────────

# per-player decayed sums: bat_ball, runs, outs, bowl_ball, conceded, bowl_wkt, matches
_N_STAT = 7


@dataclass
class State:
    cfg: FeatureConfig
    stats: dict = field(default_factory=dict)  # pid -> (np.array(7), last_day)
    p_elo: dict = field(default_factory=dict)
    p_n: dict = field(default_factory=lambda: defaultdict(int))
    t_elo: dict = field(default_factory=dict)
    t_n: dict = field(default_factory=lambda: defaultdict(int))
    t_form: dict = field(default_factory=dict)  # team -> (wsum, nsum)
    h2h: dict = field(default_factory=dict)  # (a,b) sorted -> (wins of first, n)
    t_city: dict = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    t_venue: dict = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    t_total: dict = field(default_factory=lambda: defaultdict(int))
    venue_bf: dict = field(default_factory=lambda: defaultdict(lambda: [0.0, 0.0]))
    glob: np.ndarray = field(default_factory=lambda: np.zeros(_N_STAT))
    glob_day: int = 0
    bf_wins: float = 0.0
    bf_n: float = 0.0

    def _decay(self, vec: np.ndarray, last: int, day: int) -> np.ndarray:
        if day == last:
            return vec
        return vec * 0.5 ** ((day - last) / self.cfg.half_life_days)

    def player_stats(self, pid: str, day: int) -> np.ndarray:
        rec = self.stats.get(pid)
        if rec is None:
            return np.zeros(_N_STAT)
        return self._decay(rec[0], rec[1], day)

    def global_rates(self, day: int) -> tuple[float, float, float, float]:
        g = self._decay(self.glob, self.glob_day, day)
        rpb = g[1] / g[0] if g[0] > 0 else 1.15
        avg = g[1] / g[2] if g[2] > 0 else 22.0
        cpb = g[4] / g[3] if g[3] > 0 else 1.30
        wpb = g[5] / g[3] if g[3] > 0 else 0.05
        return rpb, avg, cpb, wpb


def _team_player_features(state: State, pids: list[str], day: int) -> dict:
    cfg = state.cfg
    if not pids:
        return {}
    rpb0, avg0, cpb0, wpb0 = state.global_rates(day)
    known = [state.p_elo[p] for p in pids if p in state.p_elo]
    base = (np.mean(known) + cfg.newcomer_offset) if known else 1500.0
    elos = np.array([state.p_elo.get(p, base) for p in pids])
    st = np.array([state.player_stats(p, day) for p in pids])
    bat_b, runs, outs, bowl_b, conc, wk, nm = st.T
    bat_rpb = (runs + cfg.shrink_balls * rpb0) / (bat_b + cfg.shrink_balls)
    bat_avg = (runs + cfg.shrink_outs * avg0) / (outs + cfg.shrink_outs)
    bowl_cpb = (conc + cfg.shrink_balls * cpb0) / (bowl_b + cfg.shrink_balls)
    bowl_wpb = (wk + cfg.shrink_balls * wpb0) / (bowl_b + cfg.shrink_balls)
    # Batting depth: the 7 players with most (decayed) batting volume.
    bi = np.argsort(-bat_b, kind="stable")[:7]
    wi = np.argsort(-bowl_b, kind="stable")[:5]
    # runs-per-innings proxy combining SR and average (both shrunk).
    bat_idx = bat_rpb * np.minimum(bat_avg, 60.0)
    n_hist = np.array([state.p_n.get(p, 0) for p in pids])
    return {
        "p_elo_mean": float(elos.mean()),
        "p_elo_top6": float(np.sort(elos)[-6:].mean()),
        "bat_rpb": float(bat_rpb[bi].mean() - rpb0),
        "bat_avg": float(bat_avg[bi].mean() - avg0),
        "bat_index": float(bat_idx[bi].mean()),
        "bowl_cpb": float(bowl_cpb[wi].mean() - cpb0),
        "bowl_wpb": float(bowl_wpb[wi].mean() - wpb0),
        "exp_log_matches": float(np.log1p(n_hist).mean()),
        "n_newcomers": float((n_hist < 3).sum()),
        "bowl_depth": float((bowl_b > 60).sum()),
    }


def _expected(diff: float, scale: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-diff / scale))


TEAM_FEATS = [
    "p_elo_mean",
    "p_elo_top6",
    "bat_rpb",
    "bat_avg",
    "bat_index",
    "bowl_cpb",
    "bowl_wpb",
    "exp_log_matches",
    "n_newcomers",
    "bowl_depth",
    "t_elo",
    "form",
    "city_share",
    "venue_share",
    "team_log_matches",
]


def _team_level(state: State, team: str, city: str | None, venue: str | None) -> dict:
    w, n = state.t_form.get(team, (0.0, 0.0))
    tot = state.t_total.get(team, 0)
    return {
        "t_elo": state.t_elo.get(team, 1500.0),
        "form": (w + 1.0) / (n + 2.0),
        "city_share": (state.t_city[team].get(city, 0) / tot) if (tot and city) else 0.0,
        "venue_share": (state.t_venue[team].get(venue, 0) / tot) if (tot and venue) else 0.0,
        "team_log_matches": math.log1p(state.t_n.get(team, 0)),
    }


def featurise_one(
    state: State,
    day: int,
    team_a: str,
    team_b: str,
    xi_a: list[str],
    xi_b: list[str],
    venue: str | None,
    city: str | None,
    bat_first: str | None,
    toss_winner: str | None,
) -> dict:
    """Features for A vs B from the current (pre-match) state."""
    fa = {**_team_player_features(state, xi_a, day), **_team_level(state, team_a, city, venue)}
    fb = {**_team_player_features(state, xi_b, day), **_team_level(state, team_b, city, venue)}
    row: dict = {}
    for k in TEAM_FEATS:
        row[f"d_{k}"] = fa.get(k, np.nan) - fb.get(k, np.nan)
    key = tuple(sorted((team_a, team_b)))
    hw, hn = state.h2h.get(key, (0.0, 0.0))
    first_rate = (hw + 1.0) / (hn + 2.0)
    row["h2h"] = (first_rate - 0.5) * (1 if key[0] == team_a else -1)
    row["h2h_n"] = hn
    # Post-toss context (antisymmetric: +1 if A, -1 if B, 0 unknown)
    row["toss_a"] = 0.0 if toss_winner is None else (1.0 if toss_winner == team_a else -1.0)
    bf = 0.0 if bat_first is None else (1.0 if bat_first == team_a else -1.0)
    row["bat_first_a"] = bf
    vw, vn = state.venue_bf[venue] if venue else (0.0, 0.0)
    g = (state.bf_wins + 1.0) / (state.bf_n + 2.0)
    venue_rate = (vw + 10.0 * g) / (vn + 10.0)
    row["bf_x_venue"] = bf * (venue_rate - 0.5)
    row["bf_x_global"] = bf * (g - 0.5)
    # bat-first effect scaled by the size of the mismatch. NB: bf * d (two
    # antisymmetric terms) would be SYMMETRIC and break antisymmetry, so the
    # magnitude |d| is used.
    row["bf_x_dpelo"] = bf * abs(row["d_p_elo_mean"]) / 100.0
    # Symmetric context (identical in both orientations)
    row["venue_n"] = vn
    row["xi_known_min"] = float(min(len(xi_a), len(xi_b)))
    return row


def _update(
    state: State,
    day: int,
    m: pd.Series,
    xi_a: list[str],
    xi_b: list[str],
    lines: pd.DataFrame | None,
    name_to_pid: dict,
) -> None:
    cfg = state.cfg
    a, b = m["team1"], m["team2"]
    # Player stats (from the match's own deliveries; used for FUTURE matches)
    if lines is not None and len(lines):
        for r in lines.itertuples(index=False):
            pid = name_to_pid.get(r.player, r.player)
            vec = np.array([r.bat_ball, r.runs, r.outs, r.bowl_ball, r.conceded, r.bowl_wkt, 1.0])
            rec = state.stats.get(pid)
            cur = state._decay(rec[0], rec[1], day) if rec else np.zeros(_N_STAT)
            state.stats[pid] = (cur + vec, day)
            state.glob = state._decay(state.glob, state.glob_day, day) + vec
            state.glob_day = day
    for p in xi_a + xi_b:
        state.p_n[p] += 1
    for t in (a, b):
        state.t_n[t] += 1
        state.t_total[t] += 1
        if isinstance(m.get("city"), str):
            state.t_city[t][m["city"]] += 1
        if isinstance(m.get("venue_id"), str):
            state.t_venue[t][m["venue_id"]] += 1
    y = m["y"]
    if np.isnan(y):
        return
    # Player Elo
    known_a = [state.p_elo[p] for p in xi_a if p in state.p_elo]
    known_b = [state.p_elo[p] for p in xi_b if p in state.p_elo]
    base_a = (np.mean(known_a) + cfg.newcomer_offset) if known_a else 1500.0
    base_b = (np.mean(known_b) + cfg.newcomer_offset) if known_b else 1500.0
    for p in xi_a:
        state.p_elo.setdefault(p, base_a)
    for p in xi_b:
        state.p_elo.setdefault(p, base_b)
    if xi_a and xi_b:
        ra = np.mean([state.p_elo[p] for p in xi_a])
        rb = np.mean([state.p_elo[p] for p in xi_b])
        e = _expected(ra - rb, cfg.elo_scale)
        delta = cfg.player_k * (y - e)
        for p in xi_a:
            state.p_elo[p] += delta
        for p in xi_b:
            state.p_elo[p] -= delta
    # Team Elo
    ta, tb = state.t_elo.get(a, 1500.0), state.t_elo.get(b, 1500.0)
    e = _expected(ta - tb, cfg.elo_scale)
    state.t_elo[a] = ta + cfg.team_k * (y - e)
    state.t_elo[b] = tb - cfg.team_k * (y - e)
    # Form (exponentially weighted over matches)
    lam = 0.5 ** (1.0 / cfg.form_half_life_matches)
    for t, res in ((a, y), (b, 1.0 - y)):
        w, n = state.t_form.get(t, (0.0, 0.0))
        state.t_form[t] = (w * lam + res, n * lam + 1.0)
    key = tuple(sorted((a, b)))
    hw, hn = state.h2h.get(key, (0.0, 0.0))
    first_won = y if key[0] == a else 1.0 - y
    state.h2h[key] = (hw + first_won, hn + 1.0)
    # Bat-first outcome stats (venue and global), from the toss-derived side
    bft = m.get("bat_first_from_toss")
    if isinstance(bft, str):
        bf_won = 1.0 if m["label_winner"] == bft else 0.0
        v = m.get("venue_id")
        if isinstance(v, str):
            state.venue_bf[v][0] += bf_won
            state.venue_bf[v][1] += 1.0
        state.bf_wins += bf_won
        state.bf_n += 1.0


def build_features(
    inp: dict[str, pd.DataFrame],
    cfg: FeatureConfig | None = None,
    return_state: bool = False,
    no_update: frozenset | set = frozenset(),
):
    """Walk-forward feature table, one row per match (A = team1). Matches in
    `no_update` get features but their own play never enters the state."""
    cfg = cfg or FeatureConfig()
    mt = build_match_table(inp)
    xi = inp["xi"].copy()
    xi["pid"] = xi["registry_id"].fillna(xi["player_name"])
    xi = xi.sort_values(["match_id", "team", "xi_slot"])
    xi_map = xi.groupby(["match_id", "team"])["pid"].apply(list).to_dict()
    # per-match name -> pid (names in deliveries are the same strings as in info.players)
    nm = (
        xi.groupby("match_id")
        .apply(lambda g: dict(zip(g["player_name"], g["pid"], strict=False)), include_groups=False)
        .to_dict()
    )
    lines = player_match_lines(inp)
    lines_by_match = dict(tuple(lines.groupby("match_id", sort=False)))

    state = State(cfg)
    epoch = pd.Timestamp("2000-01-01")
    rows: list[dict] = []
    for date, day_df in mt.groupby("date", sort=True):
        day = int((date - epoch).days)
        feats = []
        for _, m in day_df.iterrows():
            xa = xi_map.get((m["match_id"], m["team1"]), [])
            xb = xi_map.get((m["match_id"], m["team2"]), [])
            f = featurise_one(
                state,
                day,
                m["team1"],
                m["team2"],
                xa,
                xb,
                m["venue_id"] if isinstance(m["venue_id"], str) else None,
                m["city"] if isinstance(m["city"], str) else None,
                m["bat_first_from_toss"] if isinstance(m["bat_first_from_toss"], str) else None,
                m["toss_winner"] if isinstance(m["toss_winner"], str) else None,
            )
            f["match_id"] = m["match_id"]
            feats.append((f, m, xa, xb))
        rows.extend(f for f, *_ in feats)
        for _f, m, xa, xb in feats:  # update only after the whole day is featurised
            if m["match_id"] in no_update:
                continue
            _update(
                state, day, m, xa, xb, lines_by_match.get(m["match_id"]), nm.get(m["match_id"], {})
            )
    F = pd.DataFrame(rows)
    keep = [
        "match_id",
        "date",
        "team1",
        "team2",
        "venue_id",
        "city",
        "competition",
        "league_id",
        "team_type",
        "is_international",
        "toss_winner",
        "toss_decision",
        "bat_first_from_toss",
        "bat_first_team",
        "y",
        "is_tie",
        "result_type",
        "method",
    ]
    out = mt[keep].merge(F, on="match_id", how="left")
    if return_state:
        return out, state
    return out


def state_to_dict(state: State, last_day: int) -> dict:
    """JSON-serialisable snapshot of the online state (no pickle)."""
    return {
        "cfg": state.cfg.to_dict(),
        "last_day": last_day,
        "stats": {p: [v[0].tolist(), v[1]] for p, v in state.stats.items()},
        "p_elo": state.p_elo,
        "p_n": dict(state.p_n),
        "t_elo": state.t_elo,
        "t_n": dict(state.t_n),
        "t_form": {t: list(v) for t, v in state.t_form.items()},
        "h2h": {"\u0001".join(k): list(v) for k, v in state.h2h.items()},
        "t_city": {t: dict(v) for t, v in state.t_city.items()},
        "t_venue": {t: dict(v) for t, v in state.t_venue.items()},
        "t_total": dict(state.t_total),
        "venue_bf": {k: list(v) for k, v in state.venue_bf.items()},
        "glob": state.glob.tolist(),
        "glob_day": state.glob_day,
        "bf_wins": state.bf_wins,
        "bf_n": state.bf_n,
    }


def state_from_dict(d: dict) -> State:
    s = State(FeatureConfig(**d["cfg"]))
    s.stats = {p: (np.asarray(v[0], float), int(v[1])) for p, v in d["stats"].items()}
    s.p_elo = {p: float(v) for p, v in d["p_elo"].items()}
    s.p_n.update(d["p_n"])
    s.t_elo = {t: float(v) for t, v in d["t_elo"].items()}
    s.t_n.update(d["t_n"])
    s.t_form = {t: tuple(v) for t, v in d["t_form"].items()}
    s.h2h = {tuple(k.split("\u0001")): tuple(v) for k, v in d["h2h"].items()}
    for t, v in d["t_city"].items():
        s.t_city[t].update(v)
    for t, v in d["t_venue"].items():
        s.t_venue[t].update(v)
    s.t_total.update(d["t_total"])
    for k, v in d["venue_bf"].items():
        s.venue_bf[k] = list(v)
    s.glob = np.asarray(d["glob"], float)
    s.glob_day = int(d["glob_day"])
    s.bf_wins = float(d["bf_wins"])
    s.bf_n = float(d["bf_n"])
    return s


PRE_TOSS_FEATURES = [f"d_{k}" for k in TEAM_FEATS] + ["h2h"]
POST_TOSS_FEATURES = PRE_TOSS_FEATURES + [
    "toss_a",
    "bat_first_a",
    "bf_x_venue",
    "bf_x_global",
    "bf_x_dpelo",
]
# Features that flip sign when A and B are swapped (everything model-facing).
ANTISYMMETRIC = set(POST_TOSS_FEATURES)
