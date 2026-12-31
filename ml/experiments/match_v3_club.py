"""
Club-match experiments (v3) on top of the frozen v2 model: candidate features
that need their own walk-forward pass. Matches dated >= 2026-01-01 are dropped
when the inputs are loaded. Tables are cached; nothing here is served.

    python ml/experiments/match_v3_club.py --part pp|mid|death|pace|spin|club|context
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict, deque

import numpy as np
import pandas as pd

from ml.experiments.common import CACHE, ROOT
from ml.experiments.match_v2 import load_pre_holdout
from ml.models.match.features import build_match_table
from ml.models.match.ratings import (
    EPOCH,
    RatingConfig,
    RatingFitter,
    _norm,
    prepare,
    run_expectancy,
)

FULL = {
    "Afghanistan", "Australia", "Bangladesh", "England", "India", "Ireland", "New Zealand",
    "Pakistan", "South Africa", "Sri Lanka", "West Indies", "Zimbabwe",
}  # fmt: skip
PHASES = {"pp": (0, 36), "mid": (36, 90), "death": (90, 120)}


class SubsetFitter(RatingFitter):
    """Ratings from a subset of deliveries, valued with the full run expectancy."""

    def __init__(self, P, cfg, mask):
        self.full = P.ball
        self.mask = mask
        P.ball = {k: v[mask] for k, v in self.full.items()}
        super().__init__(P, cfg)

    def _values(self, asof):
        ref = pd.Timestamp(f"{asof.year}-01-01") if asof.year >= 2010 else asof
        if self._re_year == ref:
            return
        n = np.searchsorted(self.day, (ref - EPOCH).days)
        B = self.full
        s = (B["inn"] == 1) & (B["m"] < n)
        RE = run_expectancy(B["b"][s], B["w"][s], B["runs"][s], B["out"][s], B["legal"][s])
        B = self.P.ball
        nb = B["b"] + B["legal"].astype(int)
        nw = np.minimum(B["w"] + B["out"].astype(int), 10)
        self.gv = np.bincount(self.inv, B["runs"] + RE[nb, nw] - RE[B["b"], B["w"]])
        self.margin = np.zeros(self.nM)
        self._re_year = ref


def spin_flags(P) -> pd.Series:
    """Per player: 1 spin, 0 pace, nan unknown (static bowling style, not form)."""
    meta = pd.read_csv(ROOT / "data/reference/player_meta.csv", comment="#")
    kind = meta.drop_duplicates("player_id").set_index("player_id")["bowl_type"]
    return kind


def subset_table(part: str) -> pd.DataFrame:
    inp, balls = load_pre_holdout()
    mt = build_match_table(inp)
    if part == "club":
        keep = set(mt.loc[mt["team_type"] == "club", "match_id"])
        mt = mt[mt["match_id"].isin(keep)].reset_index(drop=True)
        balls = balls[balls["match_id"].isin(keep)]
    P = prepare(inp, balls, mt)
    B = P.ball
    # bowling style per player code, by the names used in deliveries
    xi = inp["xi"]
    kind = spin_flags(P)
    pid_name = dict(
        zip(xi["registry_id"].fillna(xi["player_name"]), xi["player_name"], strict=True)
    )
    st = np.array([kind.get(pid_name.get(p, p), "unknown") for p in P.players])
    is_spin = np.isin(st.astype(str), ["off", "leg", "left_orth", "left_wrist"])
    is_pace = st.astype(str) == "pace"
    total, cap = 120.0, (60.0, 24.0)
    if part in PHASES:
        lo, hi = PHASES[part]
        mask = (B["b"] >= lo) & (B["b"] < hi)
        total = float(hi - lo)
        cap = (total * 0.5, 12.0)
    elif part == "spin":
        mask = is_spin[B["bowl"]]
    elif part == "pace":
        mask = is_pace[B["bowl"]]
    else:
        mask = np.ones(len(B["m"]), bool)
    lam = {"pp": 0.4, "mid": 0.5, "death": 0.35, "spin": 0.4, "pace": 0.6}.get(part, 1.0)
    cfg = RatingConfig(
        half_life_days=1460.0,
        lam_player=800.0 * lam**0.5,
        lam_team=50.0 if part != "club" else 100.0,
    )
    F = SubsetFitter(P, cfg, mask)
    T = pd.Index(P.teams)
    t1, t2 = T.get_indexer(mt["team1"]), T.get_indexer(mt["team2"])
    rows = []
    sel = mt[(mt["date"] >= "2010-01-01") & (mt["team_type"] == "club")]
    for per, d in sel.groupby(sel["date"].dt.to_period("M")):
        s = F.fit(per.start_time)
        for i in d.index:
            r = {"match_id": mt.at[i, "match_id"]}
            for tag, x, t in (("a", P.xi[i][0], t1[i]), ("b", P.xi[i][1], t2[i])):
                ub, uo = _norm(s["u_bat"][x], total, cap[0]), _norm(s["u_bowl"][x], total, cap[1])
                r[f"bat_{tag}"] = float(ub @ s["bat"][x]) + total * s["t_bat"][t]
                r[f"bowl_{tag}"] = float(uo @ s["bowl"][x]) + total * s["t_bowl"][t]
                r[f"spinshare_{tag}"] = float(uo @ is_spin[x]) / max(
                    float(uo @ (is_spin | is_pace)[x]), 1.0
                )
            rows.append(r)
    return pd.DataFrame(rows)


def context_table() -> pd.DataFrame:
    """Day-by-day pass: squad, season, ground and travel context for club games.
    All state is updated only after every match of a date is featurised."""
    inp, _ = load_pre_holdout()
    mt = build_match_table(inp)
    info = inp["info"].set_index("match_id")
    inn = inp["innings"]
    inn = inn[~inn["is_super_over"] & (inn["innings_no"] == 1)].set_index("match_id")
    xi = inp["xi"].copy()
    xi["pid"] = xi["registry_id"].fillna(xi["player_name"])
    xm = xi.groupby(["match_id", "team"])["pid"].apply(list).to_dict()
    R = pd.read_parquet(CACHE / "ratings_t20_male_v2.parquet").set_index("match_id")
    rv = R["d_rv_net"].to_dict()

    stage = {}
    raw = ROOT / "data" / "raw" / "cricsheet" / "t20s"
    paths = {p.name: p for p in raw.rglob("*.json")}
    club = mt[mt["team_type"] == "club"]
    for mid in club["match_id"]:
        ev = json.loads(paths[info.at[mid, "cricsheet_file"]].read_text(encoding="utf-8"))["info"]
        stage[mid] = float("stage" in ev.get("event", {}))

    last_xi: dict = {}
    usual: dict = defaultdict(lambda: deque(maxlen=8))
    caps: dict = defaultdict(lambda: deque(maxlen=60))  # full-member caps (days)
    lg_n: dict = defaultdict(int)  # player, league -> matches
    pt_n: dict = defaultdict(int)  # player, team -> matches
    pv_n: dict = defaultdict(int)  # player, venue -> matches
    p_last: dict = defaultdict(lambda: deque(maxlen=40))  # player -> days played
    seas: dict = defaultdict(lambda: [0.0, 0.0, 0.0])  # team, league, season: n, wins, residual
    tv: dict = defaultdict(lambda: [0.0, 0.0])  # team, venue: n, residual
    tn: dict = defaultdict(lambda: deque(maxlen=30))  # team -> venues of recent games
    where: dict = {}
    vs: dict = defaultdict(lambda: [0.0, 0.0])  # venue runs, n
    ls: dict = defaultdict(lambda: [0.0, 0.0])  # league runs, n
    rows = []
    for date, day in mt.groupby("date", sort=True):
        D = (date - EPOCH).days
        for m in day.itertuples():
            if m.team_type != "club":
                continue
            lg, ss = m.league_id, m.season
            r = {"match_id": m.match_id, "ko": stage[m.match_id], "league": lg}
            for tag, t in (("a", m.team1), ("b", m.team2)):
                x = xm.get((m.match_id, t), [])
                n = max(len(x), 1)
                r[f"cont_{tag}"] = (
                    len(set(x) & last_xi.get((t, ss), set())) / n if (t, ss) in last_xi else 0.7
                )
                u = usual[t]
                r[f"core_{tag}"] = (
                    float(np.mean([sum(p in q for q in u) for p in x])) / 8 if u else 0.0
                )
                r[f"caps_{tag}"] = sum(any(D - c < 730 for c in caps[p]) for p in x)
                r[f"ncaps_{tag}"] = float(
                    np.log1p([sum(D - c < 1095 for c in caps[p]) for p in x]).sum()
                )
                r[f"lgexp_{tag}"] = float(np.log1p([lg_n[p, lg] for p in x]).mean())
                r[f"tmexp_{tag}"] = float(np.log1p([pt_n[p, t] for p in x]).mean())
                r[f"vnexp_{tag}"] = float(np.log1p([pv_n[p, m.venue_id] for p in x]).mean())
                r[f"act30_{tag}"] = float(np.mean([sum(D - q <= 30 for q in p_last[p]) for p in x]))
                k, w, e = seas[t, lg, ss]
                r[f"swin_{tag}"] = (w + 2) / (k + 4)
                r[f"sres_{tag}"] = e / (k + 4)
                k, e = tv[t, m.venue_id]
                r[f"vres_{tag}"] = e / (k + 6)
                h = tn[t]
                r[f"hshare_{tag}"] = sum(v == m.venue_id for v in h) / (len(h) + 4)
                r[f"away_{tag}"] = float(t in where and where[t] != m.city)
            a, n = vs[m.venue_id]
            la, ln = ls[lg]
            base = (la + 160 * 5) / (ln + 5)
            r["vlevel"] = (a + base * 8) / (n + 8) - base
            rows.append(r)
        for m in day.itertuples():
            lg, ss = m.league_id, m.season
            fm = m.team_type == "international"
            for t in (m.team1, m.team2):
                x = xm.get((m.match_id, t), [])
                for p in x:
                    p_last[p].append(D)
                    if fm:
                        if t in FULL:
                            caps[p].append(D)
                    else:
                        lg_n[p, lg] += 1
                        pt_n[p, t] += 1
                        pv_n[p, m.venue_id] += 1
                if not fm:
                    last_xi[t, ss] = set(x)
                    usual[t].append(set(x))
                    tn[t].append(m.venue_id)
                    where[t] = m.city
            if not fm and m.match_id in inn.index:
                run = float(inn.at[m.match_id, "total_runs"])
                if (
                    inn.at[m.match_id, "total_legal_balls"] >= 114
                    or inn.at[m.match_id, "total_wickets"] >= 10
                ):
                    for z in (vs[m.venue_id], ls[lg]):
                        z[0] += run
                        z[1] += 1
            if not fm and not np.isnan(m.y):
                e = m.y - 1 / (1 + np.exp(-0.02 * rv.get(m.match_id, 0.0)))
                for t, w, q in ((m.team1, m.y, e), (m.team2, 1 - m.y, -e)):
                    s = seas[t, lg, ss]
                    s[0] += 1
                    s[1] += w
                    s[2] += q
                    tv[t, m.venue_id][0] += 1
                    tv[t, m.venue_id][1] += q
    return pd.DataFrame(rows)


def table(part: str) -> pd.DataFrame:
    path = CACHE / f"v3club_{part}.parquet"
    if not path.exists():
        t0 = time.time()
        (context_table() if part == "context" else subset_table(part)).to_parquet(path, index=False)
        print(f"{part}: {time.time() - t0:.0f}s", flush=True)
    return pd.read_parquet(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", required=True)
    for p in ap.parse_args().part.split(","):
        print(p, table(p).describe().T[["mean", "std"]].round(3).to_string())
