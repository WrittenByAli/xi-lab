"""Opponent-adjusted ball-outcome ratings for the match simulator.

Each batter and bowler gets, per phase, a multiplier on the league rate of each of the 9
ball outcomes (dot, 1, 2, 3, 4, 6, wicket, wide, no-ball), stored as a log. A ball is then

    log p(outcome) = league rate in this situation + batter + bowler + venue   (normalised)

Ratings are walked forward a month at a time. A month's balls are scored against the ratings
held at the start of that month and only then added to them, so the ratings "as of" month M
use nothing dated in M or later. For each player we keep two decayed counts per outcome:

    O  how often it happened
    E  how often it should have, for an average player facing the same opponents, at the
       same venues, in the same situations

and the rating is log((O + k * prior) / (E + k)): a player with little history sits at the
prior for players used the way he is (a No. 10, a part-time bowler), not at the average.
Taking E against the actual opponents is what makes runs in a weak league worth less than
runs in a strong one; plain strike rates and economies cannot tell them apart.
"""

# O and E are the observed and expected counts above, B/W/V/T* the ratings they give.
# ruff: noqa: N803, N806, E741

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

OUTCOMES = ["dot", "1", "2", "3", "4", "6", "wicket", "wide", "noball"]
N_OUT = len(OUTCOMES)
N_PHASE = 3
PHASE_OF_OVER = np.array([0] * 6 + [1] * 10 + [2] * 4)

# Typical share of balls per outcome: turns pseudo-balls into pseudo-counts.
TYPICAL = np.array([0.32, 0.37, 0.07, 0.004, 0.10, 0.05, 0.052, 0.034, 0.004])

BAT_EDGES = np.array([1.5, 3.0, 4.5, 6.0, 7.5])  # mean batting slot -> 6 buckets, + unknown
BOWL_EDGES = np.array([1.0, 6.0, 12.0, 17.0])  # balls bowled per match -> 5 buckets, + unknown
PLAYED_EDGES = np.array([2.0, 8.0, 20.0])  # matches in about the last year -> 4 buckets
N_PLAYED = len(PLAYED_EDGES) + 1
N_BAT_BUCKET = (len(BAT_EDGES) + 2) * N_PLAYED
N_BOWL_BUCKET = (len(BOWL_EDGES) + 2) * N_PLAYED

N_WKT = 10
RRR_EDGES = np.array([4.0, 6.0, 7.5, 9.0, 10.5, 12.5, 16.0])
N_RRR = len(RRR_EDGES) + 1


@dataclass
class RatingConfig:
    half_life_days: float = 1095.0
    usage_half_life_days: float = 365.0
    # pseudo-balls of prior, by kind of outcome: runs off the bat, wicket, extras
    k_bat: tuple[float, float, float] = (150.0, 600.0, 3000.0)
    k_bowl: tuple[float, float, float] = (600.0, 1200.0, 600.0)
    k_venue: tuple[float, float, float] = (1500.0, 3000.0, 3000.0)
    # extra pseudo-balls tying a phase rating to the player's overall rating
    k_phase_bat: float = 1000.0
    k_phase_bowl: float = 1000.0
    # how much of his team-mates' level a player is assumed to share before he has a record
    team_prior: float = 0.5
    # pseudo-balls behind a national side's level, which all its players share
    k_team: tuple[float, float, float] = (3000.0, 6000.0, 20000.0)
    use_team: bool = True
    use_played: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


def _kvec(k: tuple[float, float, float]) -> np.ndarray:
    runs, wkt, extra = k
    return np.array([runs] * 6 + [wkt] + [extra] * 2) * TYPICAL


@dataclass
class Balls:
    """Ball-by-ball data as integer arrays, sorted by month."""

    months: pd.DatetimeIndex
    month: np.ndarray
    bat: np.ndarray
    bowl: np.ndarray
    venue: np.ndarray
    bat_team: np.ndarray  # national side batting, 0 outside internationals
    bowl_team: np.ndarray
    inn: np.ndarray
    over: np.ndarray
    wkt: np.ndarray
    rrr: np.ndarray
    y: np.ndarray
    players: list[str]
    venues: list[str]
    teams: list[str]  # national sides; code 0 is "none"
    slots: pd.DataFrame  # month, player, slot_sum, n: matches played per month
    team_player: np.ndarray  # (n, 3): month, team-in-match, player


def load_balls(
    balls: pd.DataFrame,
    matches: pd.DataFrame,
    xi: pd.DataFrame,
    innings: pd.DataFrame,
    end: str,
) -> Balls:
    """Main innings of matches dated before `end`."""
    m = matches[matches["date"] < pd.Timestamp(end)][
        ["match_id", "date", "venue_id", "is_international"]
    ]
    xi = xi.merge(m[["match_id", "date"]], on="match_id")
    b = balls[balls["innings_no"] <= 2].merge(m, on="match_id")
    b = b[b["over"] < 20].merge(
        innings[["match_id", "innings_no", "batting_team", "bowling_team"]],
        on=["match_id", "innings_no"],
        how="left",
    )
    start = b["date"].min().to_period("M").to_timestamp()
    months = pd.date_range(start, pd.Timestamp(end), freq="MS")

    def month_idx(d: pd.Series) -> np.ndarray:
        return ((d.dt.year - start.year) * 12 + d.dt.month - start.month).to_numpy()

    b = b.assign(month=month_idx(b["date"])).sort_values("month", kind="stable")
    players = sorted(set(b["batter_id"]) | set(b["bowler_id"]) | set(xi["player_name"]))
    code = {p: i for i, p in enumerate(players)}
    venues = sorted(b["venue_id"].fillna("unknown").unique())
    vcode = {v: i for i, v in enumerate(venues)}
    intl = b["is_international"].fillna(False).to_numpy(dtype=bool)
    sides = b.loc[intl, "batting_team"], b.loc[intl, "bowling_team"]
    teams = ["", *sorted(set(sides[0].dropna()) | set(sides[1].dropna()))]
    tcode = {t: i for i, t in enumerate(teams)}
    bat_team, bowl_team = (
        np.where(intl, b[c].map(tcode).fillna(0), 0).astype(np.int64)
        for c in ("batting_team", "bowling_team")
    )
    rrr = pd.to_numeric(b["rrr_before"], errors="coerce").to_numpy(dtype=float)

    xi = xi.assign(month=month_idx(xi["date"]), p=xi["player_name"].map(code))
    # The order an XI is listed in is its batting order: past usage, used for priors only.
    slots = (
        xi.groupby(["month", "p"])["xi_slot"]
        .agg(slot_sum=lambda s: np.minimum(s, 10).sum(), n="count")
        .reset_index()
    )
    tm = pd.factorize(xi["match_id"].astype(str) + "|" + xi["team"].astype(str))[0]
    return Balls(
        months=months,
        month=b["month"].to_numpy(),
        bat=b["batter_id"].map(code).to_numpy(),
        bowl=b["bowler_id"].map(code).to_numpy(),
        venue=b["venue_id"].fillna("unknown").map(vcode).to_numpy(),
        bat_team=bat_team,
        bowl_team=bowl_team,
        inn=(b["innings_no"].to_numpy() - 1).astype(np.int64),
        over=b["over"].to_numpy(),
        wkt=np.minimum(b["wkts_before"].to_numpy(), N_WKT - 1),
        rrr=np.searchsorted(RRR_EDGES, np.nan_to_num(rrr, nan=8.0)),
        y=b["outcome_class"].map({c: i for i, c in enumerate(OUTCOMES)}).to_numpy(),
        players=players,
        venues=venues,
        teams=teams,
        slots=slots,
        team_player=np.column_stack([xi["month"], tm, xi["p"]]).astype(np.int64),
    )


# ── league rates by situation ────────────────────────────────────────────────


@dataclass
class Situation:
    """League log rates: innings x over, plus wickets down and required rate by phase."""

    over: np.ndarray  # (2, 20, 9)
    wkt: np.ndarray  # (2, 3, 10, 9)
    rrr: np.ndarray  # (3, N_RRR, 9), second innings only

    def logits(self, inn, over, wkt, rrr) -> np.ndarray:
        ph = PHASE_OF_OVER[over]
        chase = (np.asarray(inn) == 1)[..., None]
        return self.over[inn, over] + self.wkt[inn, ph, wkt] + chase * self.rrr[ph, rrr]


def situation_for_engine(s: Situation, league: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """League rates as ml.simulate.engine.Situation wants them: multipliers on the engine's
    per-phase league probabilities."""
    base = np.stack([league[k] for k in ("powerplay", "middle", "death")])[PHASE_OF_OVER]
    first, second = (
        np.exp(s.over[i][:, None] + s.wkt[i][PHASE_OF_OVER]) / base[:, None] for i in (0, 1)
    )
    return {"first": first, "second": second, "chase": np.exp(s.rrr), "rate_edges": RRR_EDGES}


def softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)


def _count(idx: np.ndarray, n: int, w: np.ndarray) -> np.ndarray:
    """Sum the rows of `w` (m, 9) into n groups."""
    out = np.empty((n, w.shape[1]))
    for c in range(w.shape[1]):
        out[:, c] = np.bincount(idx, weights=w[:, c], minlength=n)
    return out


def _onehot(y: np.ndarray) -> np.ndarray:
    return np.eye(N_OUT)[y]


def fit_situation(b: Balls, keep: np.ndarray, offset: np.ndarray, n_iter: int = 6) -> Situation:
    """Fit the league rates on the rows in `keep`, given each ball's player offsets."""
    inn, over, wkt, rrr = b.inn[keep], b.over[keep], b.wkt[keep], b.rrr[keep]
    ph, y, off = PHASE_OF_OVER[over], _onehot(b.y[keep]), offset[keep]
    s = Situation(
        np.tile(np.log(y.mean(axis=0)), (2, 20, 1)),
        np.zeros((2, 3, N_WKT, N_OUT)),
        np.zeros((3, N_RRR, N_OUT)),
    )
    prior = 200 * TYPICAL
    chase = inn == 1
    for _ in range(n_iter):
        for part, idx, mask in (
            ("over", inn * 20 + over, slice(None)),
            ("wkt", (inn * 3 + ph) * N_WKT + wkt, slice(None)),
            ("rrr", (ph * N_RRR + rrr)[chase], chase),
        ):
            p = softmax(s.logits(inn, over, wkt, rrr) + off)[mask]
            arr = getattr(s, part)
            n = arr.size // N_OUT
            step = np.log((_count(idx, n, y[mask]) + prior) / (_count(idx, n, p) + prior))
            setattr(s, part, arr + step.reshape(arr.shape))
    return s


# ── the walk ─────────────────────────────────────────────────────────────────


@dataclass
class Priors:
    bat: np.ndarray  # (N_BAT_BUCKET, 9) log multipliers
    bowl: np.ndarray  # (N_BOWL_BUCKET, 9)

    @staticmethod
    def flat() -> Priors:
        return Priors(np.zeros((N_BAT_BUCKET, N_OUT)), np.zeros((N_BOWL_BUCKET, N_OUT)))


@dataclass
class AsOf:
    """Ratings held at the start of one month."""

    bat: np.ndarray  # (players, 3, 9)
    bowl: np.ndarray
    venue: np.ndarray  # (venues, 9)
    slot: np.ndarray  # mean batting slot, NaN when never seen
    bowl_per_match: np.ndarray  # balls bowled per match, NaN when never seen
    bowl_phase: np.ndarray  # (players, 3) decayed balls bowled by phase
    team_bat: np.ndarray  # (teams, 9) what a national side's batters share
    team_bowl: np.ndarray
    nation: np.ndarray  # (players,) the national side each last played for, 0 if none

    def batting(self, i) -> np.ndarray:
        """Batters' ratings with their national side's level included."""
        return self.bat[i] + self.team_bat[self.nation[i]][..., None, :]

    def bowling(self, i) -> np.ndarray:
        return self.bowl[i] + self.team_bowl[self.nation[i]][..., None, :]


class Walk:
    def __init__(self, b: Balls, cfg: RatingConfig):
        self.b, self.cfg = b, cfg
        self.n = len(b.players)

    def _bucket(self, value: np.ndarray, edges: np.ndarray) -> np.ndarray:
        return np.where(np.isnan(value), len(edges) + 1, np.searchsorted(edges, value))

    @staticmethod
    def _rating(O, E, prior, k, k_phase) -> np.ndarray:
        """(n, 3, 9) from phase counts: overall rating first, then each phase around it."""
        base = np.exp(prior)
        total = (O.sum(1) + k * base) / (E.sum(1) + k)
        kp = k_phase * TYPICAL
        return np.log((O + kp * total[:, None]) / (E + kp))

    def run(self, sit: Situation, priors: Priors, want=(), fit_before: int | None = None):
        """Walk every month. Returns ({month index: AsOf}, per-ball offsets, new Priors)."""
        b, cfg, n = self.b, self.cfg, self.n
        nv = len(b.venues)
        kb, kw, kv = _kvec(cfg.k_bat), _kvec(cfg.k_bowl), _kvec(cfg.k_venue)
        d = 0.5 ** (30.4 / cfg.half_life_days)
        du = 0.5 ** (30.4 / cfg.usage_half_life_days)
        Ob, Eb = np.zeros((n, 3, N_OUT)), np.zeros((n, 3, N_OUT))
        Ow, Ew = np.zeros((n, 3, N_OUT)), np.zeros((n, 3, N_OUT))
        Ov, Ev = np.zeros((nv, N_OUT)), np.zeros((nv, N_OUT))
        nt, kt = len(b.teams), _kvec(cfg.k_team)
        Tbo, Tbe, Two, Twe = (np.zeros((nt, N_OUT)) for _ in range(4))
        nation = np.zeros(n, dtype=np.int64)
        slot_sum, played = np.zeros(n), np.zeros(n)
        bowled = np.zeros((n, 3))
        shift_b, shift_w = np.zeros((n, N_OUT)), np.zeros((n, N_OUT))
        offsets = np.zeros((len(b.y), N_OUT))
        PO = [np.zeros((N_BAT_BUCKET, N_OUT)), np.zeros((N_BOWL_BUCKET, N_OUT))]
        PE = [np.zeros((N_BAT_BUCKET, N_OUT)), np.zeros((N_BOWL_BUCKET, N_OUT))]
        edges = np.searchsorted(b.month, np.arange(len(b.months) + 1))
        slot_groups = {k: g for k, g in b.slots.groupby("month")}
        tp = b.team_player[np.argsort(b.team_player[:, 0], kind="stable")]
        tp_edges = np.searchsorted(tp[:, 0], np.arange(len(b.months) + 1))
        want, out = set(want), {}

        for t in range(len(b.months)):
            with np.errstate(invalid="ignore", divide="ignore"):
                slot = np.where(played > 0, slot_sum / played, np.nan)
                bpm = np.where(played > 0, bowled.sum(1) / played, np.nan)
            bb, wb = self._bucket(slot, BAT_EDGES), self._bucket(bpm, BOWL_EDGES)
            ex = np.searchsorted(PLAYED_EDGES, played) if cfg.use_played else 0
            bb, wb = bb * N_PLAYED + ex, wb * N_PLAYED + ex
            if cfg.team_prior and tp_edges[t] < tp_edges[t + 1]:
                self._share_team_level(tp[tp_edges[t] : tp_edges[t + 1]], played, bb, wb,
                                       (Ob, Eb, kb, priors.bat, shift_b),
                                       (Ow, Ew, kw, priors.bowl, shift_w))  # fmt: skip
            B = self._rating(Ob, Eb, priors.bat[bb] + shift_b, kb, cfg.k_phase_bat)
            W = self._rating(Ow, Ew, priors.bowl[wb] + shift_w, kw, cfg.k_phase_bowl)
            V = np.log((Ov + kv) / (Ev + kv))
            TB, TW = np.log((Tbo + kt) / (Tbe + kt)), np.log((Two + kt) / (Twe + kt))
            if t in want:
                out[t] = AsOf(B.astype(np.float32), W.astype(np.float32), V.astype(np.float32),
                              slot.copy(), bpm.copy(), bowled.copy(),
                              TB.astype(np.float32), TW.astype(np.float32), nation.copy())  # fmt: skip
            i, j = edges[t], edges[t + 1]
            Ob *= d
            Eb *= d
            Ow *= d
            Ew *= d
            Ov *= d
            Ev *= d
            Tbo *= d
            Tbe *= d
            Two *= d
            Twe *= d
            slot_sum *= du
            played *= du
            bowled *= du
            if t in slot_groups:
                g = slot_groups[t]
                slot_sum[g["p"].to_numpy()] += g["slot_sum"].to_numpy()
                played[g["p"].to_numpy()] += g["n"].to_numpy()
            if i == j:
                continue
            sl = slice(i, j)
            ph = PHASE_OF_OVER[b.over[sl]]
            base = sit.logits(b.inn[sl], b.over[sl], b.wkt[sl], b.rrr[sl])
            eb, ew, ev = B[b.bat[sl], ph], W[b.bowl[sl], ph], V[b.venue[sl]]
            tb, tw = TB[b.bat_team[sl]], TW[b.bowl_team[sl]]
            ev = ev + tb + tw
            offsets[sl] = eb + ew + ev
            y = _onehot(b.y[sl])
            for ids, other, O, E, side, bucket in (
                (b.bat[sl], ew + ev, Ob, Eb, 0, bb),
                (b.bowl[sl], eb + ev, Ow, Ew, 1, wb),
            ):
                p = softmax(base + other)
                u, inv = np.unique(ids, return_inverse=True)
                O[u] += _count(inv * 3 + ph, len(u) * 3, y).reshape(-1, 3, N_OUT)
                E[u] += _count(inv * 3 + ph, len(u) * 3, p).reshape(-1, 3, N_OUT)
                if fit_before is not None and t < fit_before:
                    PO[side] += _count(bucket[ids], len(PO[side]), y)
                    PE[side] += _count(bucket[ids], len(PE[side]), p)
            if cfg.use_team:
                for ids, own, O2, E2 in (
                    (b.bat_team[sl], tb, Tbo, Tbe),
                    (b.bowl_team[sl], tw, Two, Twe),
                ):
                    p = softmax(base + offsets[sl] - own)
                    O2 += _count(ids, nt, y)
                    E2 += _count(ids, nt, p)
                    O2[0] = E2[0] = 0.0  # code 0: not an international
                    k = ids > 0
                    who = (b.bat if own is tb else b.bowl)[sl]
                    nation[who[k]] = ids[k]
            p = softmax(base + eb + ew + tb + tw)
            Ov += _count(b.venue[sl], nv, y)
            Ev += _count(b.venue[sl], nv, p)
            bowled += np.bincount(b.bowl[sl] * 3 + ph, minlength=n * 3).reshape(n, 3)

        k0 = 500 * TYPICAL
        new = Priors(*(np.log((o + k0) / (e + k0)) for o, e in zip(PO, PE, strict=True)))
        return out, offsets, new

    def _share_team_level(self, rows, played, bb, wb, *sides) -> None:
        """Give players with no history a share of their team-mates' level, so a debutant in
        a strong league starts above a debutant in a weak one."""
        new = played == 0
        rows = rows[np.lexsort((rows[:, 1],))]
        for (O, E, k, prior, shift), bucket in zip(sides, (bb, wb), strict=True):
            level = np.log((O.sum(1) + k) / (E.sum(1) + k)) - prior[bucket] * (played > 0)[:, None]
            p, tm = rows[:, 2], np.unique(rows[:, 1], return_inverse=True)[1]
            known = ~new[p]
            w = np.minimum(E[p].sum((1, 2)), 200.0) * known
            tot = np.bincount(tm, weights=w)
            lv = _count(tm, len(tot), level[p] * w[:, None]) / np.maximum(tot, 200.0)[:, None]
            fresh = np.flatnonzero(new[p])
            shift[p[fresh]] = self.cfg.team_prior * lv[tm[fresh]]


def fit(b: Balls, cfg: RatingConfig, fit_end: str, want=(), n_outer: int = 3):
    """Alternate the walk with refits of the league rates and priors (both on months before
    `fit_end` only), then walk once more. Returns (Situation, Priors, {month: AsOf}, offsets)."""
    cut = int(np.searchsorted(b.months, pd.Timestamp(fit_end)))
    # T20 scoring before 2015 is a different game; the ratings use it, the league rates don't.
    recent = int(np.searchsorted(b.months, pd.Timestamp("2015-01-01")))
    keep = (b.month >= recent) & (b.month < cut)
    walk = Walk(b, cfg)
    offsets = np.zeros((len(b.y), N_OUT))
    priors = Priors.flat()
    sit = fit_situation(b, keep, offsets)
    for _ in range(n_outer):
        _, offsets, priors = walk.run(sit, priors, fit_before=cut)
        sit = fit_situation(b, keep, offsets)
    asof, offsets, _ = walk.run(sit, priors, want=want)
    return sit, priors, asof, offsets
