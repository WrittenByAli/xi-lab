"""
Opposition-adjusted player and team ratings for the match-outcome model.

Two walk-forward ridge regressions, refitted on the first day of every week
or month (cfg.refit) from matches dated strictly before that day:

* ball level: the run value of each batter v bowler spell is explained by
  batter + batting team - bowler - bowling team + match conditions. A batter
  who scores against strong attacks is rated above one with the same raw rate
  against weak ones, and players who move between leagues link them.
* match level: the victory margin is explained by the two elevens, the two
  team names and home city.

Run value of a delivery = runs scored + change in expected remaining first
innings runs (by over and wickets lost), so wickets and runs share one unit.

A snapshot holds plain numbers per player and team; `rating_features` turns
two elevens into A-minus-B features. Training and serving both call it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

EPOCH = pd.Timestamp("2000-01-01")


@dataclass
class RatingConfig:
    half_life_days: float = 730.0  # ball-level ratings
    lam_player: float = 350.0  # ridge penalties, in balls
    lam_team: float = 150.0
    lam_match: float = 150.0
    usage_half_life_days: float = 365.0  # expected balls faced / bowled
    usage_prior: float = 2.0  # pseudo-matches
    margin_half_life_days: float = 730.0
    margin_lam_player: float = 40.0  # ridge penalties, in matches (XI mean coding)
    margin_lam_team: float = 6.0
    margin_lam_home: float = 5.0
    margin_cap: float = 60.0
    min_weight: float = 0.02
    refit: str = "M"  # refit on the first day of every month ("M") or week ("W")

    def to_dict(self) -> dict:
        return dict(self.__dict__)


RATING_FEATURES = [
    "d_rv_bat",
    "d_rv_bowl",
    "d_rv_net",
    "d_mg_player",
    "d_mg_team",
    "d_mg_net",
    "home",
]

# default balls faced / bowled per match for a player without history
_DEF_BAT, _DEF_BOWL = 9.0, 9.0


# ── Inputs ─────────────────────────────────────────────────────────────────


def load_balls(fmt: str, gender: str, root) -> pd.DataFrame:
    return pd.read_parquet(
        root / "data" / "interim" / fmt / gender / "balls.parquet",
        columns=[
            "match_id",
            "innings_no",
            "batter_id",
            "bowler_id",
            "runs_batter",
            "runs_extras",
            "is_legal",
            "wkts_before",
            "legal_balls_before",
            "player_out_id",
        ],
    )


def run_expectancy(b: np.ndarray, w: np.ndarray, runs: np.ndarray, out: np.ndarray, legal):
    """Expected remaining runs RE[balls bowled 0..120, wickets 0..10], by
    backward recursion on smoothed per-over run and wicket rates."""
    o = np.minimum(b // 6, 19)
    w = np.minimum(w, 9)
    idx = o * 10 + w
    n = np.bincount(idx, legal, 200).reshape(20, 10)
    r = np.bincount(idx, runs, 200).reshape(20, 10)
    k = np.bincount(idx, out, 200).reshape(20, 10)
    no = n.sum(1, keepdims=True) + 1.0
    pr = (r.sum(1, keepdims=True) + 1.2) / no
    pk = (k.sum(1, keepdims=True) + 0.05) / no
    rate = (r + 300.0 * pr) / (n + 300.0)
    haz = (k + 300.0 * pk) / (n + 300.0)
    RE = np.zeros((121, 11))
    for bb in range(119, -1, -1):
        ov = bb // 6
        RE[bb, :10] = rate[ov] + (1 - haz[ov]) * RE[bb + 1, :10] + haz[ov] * RE[bb + 1, 1:]
    return RE


@dataclass
class Prepared:
    """Integer-coded deliveries and matches, sorted by date."""

    matches: pd.DataFrame
    players: list
    teams: list
    ball: dict
    xi: list  # per match: (codes A, codes B)


def prepare(inp: dict, balls: pd.DataFrame, mt: pd.DataFrame) -> Prepared:
    """`mt` is features.build_match_table(inp): date-sorted, one row per match."""
    mt = mt.reset_index(drop=True)
    midx = pd.Series(np.arange(len(mt)), index=mt["match_id"])
    xi = inp["xi"][inp["xi"]["match_id"].isin(midx.index)].copy()
    xi["pid"] = xi["registry_id"].fillna(xi["player_name"])
    b = balls[balls["match_id"].isin(midx.index) & (balls["innings_no"] <= 2)].copy()
    b["m"] = midx.reindex(b["match_id"]).to_numpy()
    # names in deliveries -> registry id, within the match
    nm = xi.drop_duplicates(["match_id", "player_name"])[["match_id", "player_name", "pid"]]
    for col in ("batter", "bowler"):
        b = b.merge(
            nm.rename(columns={"player_name": f"{col}_id", "pid": f"{col}_pid"}),
            on=["match_id", f"{col}_id"],
            how="left",
        )
        b[f"{col}_pid"] = b[f"{col}_pid"].fillna(b[f"{col}_id"])
    inn = inp["innings"][["match_id", "innings_no", "batting_team"]].drop_duplicates(
        ["match_id", "innings_no"]
    )
    b = b.merge(inn, on=["match_id", "innings_no"], how="left")
    b = b[b["batting_team"].notna()].sort_values(
        ["m", "innings_no", "legal_balls_before"], kind="stable"
    )
    players = pd.Index(
        pd.unique(np.concatenate([xi["pid"], b["batter_pid"], b["bowler_pid"]]).astype(object))
    )
    teams = pd.Index(pd.unique(np.concatenate([mt["team1"], mt["team2"]]).astype(object)))
    m = b["m"].to_numpy()
    bat_t = teams.get_indexer(b["batting_team"])
    t1, t2 = teams.get_indexer(mt["team1"]), teams.get_indexer(mt["team2"])
    ball = {
        "m": m,
        "inn": b["innings_no"].to_numpy(),
        "bat": players.get_indexer(b["batter_pid"]),
        "bowl": players.get_indexer(b["bowler_pid"]),
        "bt": bat_t,
        "ft": np.where(bat_t == t1[m], t2[m], t1[m]),
        "runs": (b["runs_batter"] + b["runs_extras"]).to_numpy(float),
        "legal": b["is_legal"].to_numpy(float),
        "out": b["player_out_id"].notna().to_numpy(float),
        "b": np.minimum(b["legal_balls_before"].to_numpy(int), 119),
        "w": np.minimum(b["wkts_before"].to_numpy(int), 9),
    }
    xi = xi.sort_values(["match_id", "team", "xi_slot"])
    xi["code"] = players.get_indexer(xi["pid"])
    g = {k: v.to_numpy() for k, v in xi.groupby(["match_id", "team"])["code"]}
    none = np.array([], int)
    pairs = [
        (g.get((i, a), none), g.get((i, c), none))
        for i, a, c in zip(mt["match_id"], mt["team1"], mt["team2"], strict=True)
    ]
    return Prepared(mt, list(players), list(teams), ball, pairs)


def _home(mt: pd.DataFrame, learn: np.ndarray) -> np.ndarray:
    """+1/-1/0: whose city is it, from earlier dates only. A side is at home
    where it has played at least 25% of that city's matches (and five of them)."""
    cnt: dict = {}
    tot: dict = {}
    h = np.zeros(len(mt))
    for _, d in mt.groupby("date", sort=True):
        for i, a, b, c in zip(d.index, d["team1"], d["team2"], d["city"], strict=True):
            if isinstance(c, str):
                h[i] = home_sign(cnt, tot, a, b, c)
        for i, a, b, c in zip(d.index, d["team1"], d["team2"], d["city"], strict=True):
            if isinstance(c, str) and learn[i]:
                tot[c] = tot.get(c, 0) + 1
                for t in (a, b):
                    cnt[(t, c)] = cnt.get((t, c), 0) + 1
    return h


def home_sign(cnt: dict, tot: dict, a: str, b: str, city: str | None) -> float:
    n = tot.get(city, 0) if city else 0
    if not n:
        return 0.0

    def at_home(t):
        k = cnt.get((t, city), 0)
        return float(k >= 5 and k / n >= 0.25)

    return at_home(a) - at_home(b)


def margins(P: Prepared, RE: np.ndarray, cap: float) -> np.ndarray:
    """Team1's victory margin in runs. A successful chase is credited with the
    runs it would be expected to add with its remaining balls and wickets.
    Shortened (D/L) games get a fixed +/-15; ties 0; no label NaN."""
    mt, B = P.matches, P.ball
    n = len(mt)
    t1 = pd.Index(P.teams).get_indexer(mt["team1"])
    tot = np.zeros((n, 2))
    np.add.at(tot, (B["m"], B["inn"] - 1), B["runs"])
    legal = np.zeros(n)
    wk = np.zeros(n)
    s = B["inn"] == 2
    np.add.at(legal, B["m"][s], B["legal"][s])
    np.add.at(wk, B["m"][s], B["out"][s])
    bat1 = np.full(n, -1)
    f = B["inn"] == 1
    bat1[B["m"][f]] = B["bt"][f]
    y = mt["y"].to_numpy(float)
    first_won = np.where(bat1 == t1, y, 1 - y)
    diff = tot[:, 0] - tot[:, 1]  # first side's margin
    left = RE[np.minimum(legal, 120).astype(int), np.minimum(wk, 10).astype(int)]
    mg = np.where(first_won == 1, np.maximum(diff, 1.0), -np.maximum(1.0, left - diff))
    dl = mt["method"].notna().to_numpy() | (bat1 < 0)
    mg = np.where(dl, np.where(first_won == 1, 15.0, -15.0), mg)
    mg = np.where(bat1 == t1, mg, -mg)
    mg = np.where(bat1 < 0, np.where(y == 1, 15.0, -15.0), mg)
    mg = np.where(mt["is_tie"].to_numpy(), 0.0, mg)
    mg = cap * np.tanh(mg / cap)
    return np.where(np.isnan(y), np.nan, mg)


# ── Solver ─────────────────────────────────────────────────────────────────


def ridge_cg(A, y, w, pen, x0=None, tol=1e-5, maxit=300):
    """min sum w (y - A x)^2 + sum pen x^2, preconditioned conjugate gradient."""
    At = A.T.tocsr()
    d = np.asarray(A.multiply(A).T @ w).ravel() + pen
    rhs = At @ (w * y)
    x = np.zeros(A.shape[1]) if x0 is None else x0.copy()
    r = rhs - (At @ (w * (A @ x)) + pen * x)
    z = r / d
    p = z.copy()
    rz = r @ z
    stop = tol * np.sqrt(rhs @ (rhs / d)) + 1e-12
    for _ in range(maxit):
        if np.sqrt(max(rz, 0.0)) < stop:
            break
        q = At @ (w * (A @ p)) + pen * p
        a = rz / (p @ q)
        x += a * p
        r -= a * q
        z = r / d
        rz2 = r @ z
        p = z + (rz2 / rz) * p
        rz = rz2
    return x


# ── Walk-forward fit ───────────────────────────────────────────────────────


class RatingFitter:
    """Fits a snapshot as of any day from matches strictly before it."""

    def __init__(self, P: Prepared, cfg: RatingConfig, learn: np.ndarray | None = None):
        """`learn`: optional mask over matches; False rows are never learnt from."""
        from scipy import sparse  # training only; the server never needs scipy here

        self.P, self.cfg = P, cfg
        self.learn = np.ones(len(P.matches), bool) if learn is None else learn
        B = P.ball
        self.day = ((P.matches["date"] - EPOCH).dt.days).to_numpy()
        self.nP, self.nT, self.nM = len(P.players), len(P.teams), len(P.matches)
        key = (B["m"].astype(np.int64) * self.nP + B["bat"]) * self.nP + B["bowl"]
        u, first, inv = np.unique(key, return_index=True, return_inverse=True)
        self.inv = inv
        self.g = {k: B[k][first] for k in ("m", "bat", "bowl", "bt", "ft")}
        self.gn = np.bincount(inv, B["legal"])
        nP, nT = self.nP, self.nT
        g = self.g
        k = len(u)
        rows = np.tile(np.arange(k), 5)
        cols = np.concatenate(
            [
                g["bat"],
                nP + g["bowl"],
                2 * nP + g["bt"],
                2 * nP + nT + g["ft"],
                2 * nP + 2 * nT + g["m"],
            ]
        )
        vals = np.concatenate([np.ones(k), -np.ones(k), np.ones(k), -np.ones(k), np.ones(k)])
        self.A = sparse.csr_matrix((vals, (rows, cols)), shape=(k, 2 * nP + 2 * nT + self.nM))
        self.pen = np.concatenate(
            [
                np.full(2 * nP, cfg.lam_player),
                np.full(2 * nT, cfg.lam_team),
                np.full(self.nM, cfg.lam_match),
            ]
        )
        # usage: balls faced / bowled per (match, player)
        self.home = _home(P.matches, self.learn)
        t1 = pd.Index(P.teams).get_indexer(P.matches["team1"])
        t2 = pd.Index(P.teams).get_indexer(P.matches["team2"])
        r, c, v = [], [], []
        for i, (a, b) in enumerate(P.xi):
            if not (len(a) and len(b)):
                continue
            r += [i] * (len(a) + len(b) + 3)
            c += [*a, *b, nP + t1[i], nP + t2[i], nP + nT]
            v += [1.0 / len(a)] * len(a) + [-1.0 / len(b)] * len(b) + [1.0, -1.0, self.home[i]]
        self.Am = sparse.csr_matrix((v, (r, c)), shape=(self.nM, nP + nT + 1))
        self.penm = np.concatenate(
            [
                np.full(nP, cfg.margin_lam_player / 11.0),
                np.full(nT, cfg.margin_lam_team),
                [cfg.margin_lam_home],
            ]
        )
        self.xi_m = np.concatenate([np.full(len(a) + len(b), i) for i, (a, b) in enumerate(P.xi)])
        self.xi_p = np.concatenate([np.concatenate([a, b]) for a, b in P.xi]).astype(int)
        self._re_year = None
        self.x: np.ndarray | None = None
        self.xm: np.ndarray | None = None

    def _values(self, asof: pd.Timestamp):
        """Run values with run expectancy from matches before 1 January of the
        as-of year (or, in the first seasons, before the as-of date itself)."""
        B = self.P.ball
        ref = pd.Timestamp(f"{asof.year}-01-01") if asof.year >= 2010 else asof
        if self._re_year == ref:
            return
        n = np.searchsorted(self.day, (ref - EPOCH).days)
        s = (B["inn"] == 1) & (B["m"] < n) & self.learn[B["m"]]
        RE = run_expectancy(B["b"][s], B["w"][s], B["runs"][s], B["out"][s], B["legal"][s])
        nb = B["b"] + B["legal"].astype(int)
        nw = np.minimum(B["w"] + B["out"].astype(int), 10)
        val = B["runs"] + RE[nb, nw] - RE[B["b"], B["w"]]
        self.gv = np.bincount(self.inv, val)
        self.margin = margins(self.P, RE, self.cfg.margin_cap)
        self._re_year = ref

    def fit(self, asof: pd.Timestamp) -> dict:
        cfg = self.cfg
        D = (asof - EPOCH).days
        nm = int(np.searchsorted(self.day, D))  # matches strictly before asof
        nP, nT = self.nP, self.nT
        self._values(asof)
        g = self.g
        # ball level (only matches up to nm; groups are sorted by match)
        age = D - self.day[:nm]
        learn = self.learn[:nm]
        wm = 0.5 ** (age / cfg.half_life_days)
        lo = int(np.argmax(wm >= cfg.min_weight)) if nm else 0
        i0, i1 = np.searchsorted(g["m"], [lo, nm])
        gn = self.gn[i0:i1]
        w = gn * (wm * learn)[g["m"][i0:i1]]
        ok = gn > 0
        y = np.zeros(i1 - i0)
        y[ok] = self.gv[i0:i1][ok] / gn[ok]
        x = self.x = ridge_cg(self.A[i0:i1], y, w, self.pen, self.x)
        # usage
        um = 0.5 ** (age / cfg.usage_half_life_days) * learn
        uw = um[g["m"][:i1]] * self.gn[:i1]
        ub = np.bincount(g["bat"][:i1], uw, nP)
        uo = np.bincount(g["bowl"][:i1], uw, nP)
        k = int(np.searchsorted(self.xi_m, nm))
        un = np.bincount(self.xi_p[:k], um[self.xi_m[:k]], nP)
        pr = cfg.usage_prior
        ub = (ub + pr * _DEF_BAT) / (un + pr)
        uo = (uo + pr * _DEF_BOWL) / (un + pr)
        # match level
        ym = self.margin[:nm]
        wmg = 0.5 ** (age / cfg.margin_half_life_days) * ~np.isnan(ym) * learn
        xm = self.xm = ridge_cg(self.Am[:nm], np.nan_to_num(ym), wmg, self.penm, self.xm)
        return {
            "bat": x[:nP],
            "bowl": x[nP : 2 * nP],
            "t_bat": x[2 * nP : 2 * nP + nT],
            "t_bowl": x[2 * nP + nT : 2 * nP + 2 * nT],
            "u_bat": ub,
            "u_bowl": uo,
            "mp": xm[:nP],
            "mt": xm[nP : nP + nT],
            "mh": float(xm[nP + nT]),
        }


def _norm(u: np.ndarray, total: float, cap: float) -> np.ndarray:
    """Scale expected workloads to `total` balls with nobody above `cap`."""
    u = np.minimum(u, cap)
    for _ in range(4):
        u = np.minimum(u * (total / max(u.sum(), 1e-9)), cap)
    return u


def _side(pl: np.ndarray, tb: float, tw: float, mt: float) -> tuple[float, float, float, float]:
    """`pl`: rows of (bat, bowl, u_bat, u_bowl, mp) for the eleven."""
    if not len(pl):
        return 120 * tb, 120 * tw, 0.0, mt
    bat = float(_norm(pl[:, 2], 120.0, 60.0) @ pl[:, 0]) + 120 * tb
    bowl = float(_norm(pl[:, 3], 120.0, 24.0) @ pl[:, 1]) + 120 * tw
    return bat, bowl, float(pl[:, 4].mean()), mt


def rating_features(pa, pb, ta, tb, home: float, mh: float) -> dict:
    """`pa`, `pb`: player arrays (see _side); `ta`, `tb`: (t_bat, t_bowl, mt)."""
    a, b = _side(pa, *ta), _side(pb, *tb)
    d = [i - j for i, j in zip(a, b, strict=True)]
    return {
        "d_rv_bat": d[0],
        "d_rv_bowl": d[1],
        "d_rv_net": d[0] + d[1],
        "d_mg_player": d[2],
        "d_mg_team": d[3],
        "d_mg_net": d[2] + d[3] + home * mh,
        "home": home,
    }


def build_rating_features(
    P: Prepared,
    cfg: RatingConfig,
    start: str = "2008-01-01",
    learn: np.ndarray | None = None,
    rows_for: np.ndarray | None = None,
):
    """Walk-forward table, one row per match from `start`; refit every cfg.refit.
    `rows_for`: optional mask of the matches to featurise."""
    F = RatingFitter(P, cfg, learn)
    mt = P.matches
    T = pd.Index(P.teams)
    t1, t2 = T.get_indexer(mt["team1"]), T.get_indexer(mt["team2"])
    rows = []
    month = mt["date"].dt.to_period(cfg.refit)
    keep = mt["date"] >= start
    if rows_for is not None:
        keep &= rows_for
    for per, d in mt[keep].groupby(month):
        s = F.fit(per.start_time)
        pl = np.column_stack([s["bat"], s["bowl"], s["u_bat"], s["u_bowl"], s["mp"]])
        tm = np.column_stack([s["t_bat"], s["t_bowl"], s["mt"]])
        for i in d.index:
            a, b = P.xi[i]
            f = rating_features(pl[a], pl[b], tm[t1[i]], tm[t2[i]], F.home[i], s["mh"])
            f["match_id"] = mt.at[i, "match_id"]
            rows.append(f)
    return pd.DataFrame(rows), F


# ── Serving ────────────────────────────────────────────────────────────────


def snapshot_to_dict(F: RatingFitter, asof: pd.Timestamp) -> dict:
    """JSON-serialisable ratings as of `asof` (matches strictly before it)."""
    s, P = F.fit(asof), F.P
    nm = int(np.searchsorted(F.day, (asof - EPOCH).days))
    seen = np.unique(F.xi_p[F.xi_m < nm])
    pl = np.column_stack([s["bat"], s["bowl"], s["u_bat"], s["u_bowl"], s["mp"]]).round(7)
    tm = np.column_stack([s["t_bat"], s["t_bowl"], s["mt"]]).round(7)
    m = P.matches.iloc[:nm]
    teams = sorted(set(m["team1"]) | set(m["team2"]))
    code = {t: i for i, t in enumerate(P.teams)}
    mi = m[m["team_type"] == "international"]
    return {
        "cfg": F.cfg.to_dict(),
        "asof": str(asof.date()),
        "home_adv": s["mh"],
        "players": {P.players[i]: pl[i].tolist() for i in seen},
        "teams": {t: tm[code[t]].tolist() for t in teams},
        "international": sorted(set(mi["team1"]) | set(mi["team2"])),
    }


class RatingStore:
    """Rating features for two elevens from a saved snapshot."""

    def __init__(self, d: dict):
        self.players = {p: tuple(v) for p, v in d["players"].items()}
        self.teams = {t: tuple(v) for t, v in d["teams"].items()}
        self.intl = frozenset(d["international"])
        self.mh = float(d["home_adv"])

    def _players(self, pids) -> np.ndarray:
        new = (0.0, 0.0, _DEF_BAT, _DEF_BOWL, 0.0)  # same as a debutant in training
        return np.array([self.players.get(p, new) for p in pids], float).reshape(-1, 5)

    def is_international(self, a: str, b: str) -> bool:
        """A national side against another, or against a team never seen."""
        known = [t for t in (a, b) if t in self.teams]
        return bool(known) and all(t in self.intl for t in known)

    def row(self, pids_a, pids_b, a: str, b: str, city: str | None, t_city: dict) -> dict:
        """`t_city`: team -> city -> matches played (the match model's own state)."""
        h = 0.0
        if city:
            cnt = {(t, city): t_city[t].get(city, 0) for t in (a, b) if t in t_city}
            total = sum(v.get(city, 0) for v in t_city.values()) // 2
            h = home_sign(cnt, {city: total}, a, b, city)
        z = (0.0, 0.0, 0.0)
        f = rating_features(
            self._players(pids_a),
            self._players(pids_b),
            self.teams.get(a, z),
            self.teams.get(b, z),
            h,
            self.mh,
        )
        f["intl"] = float(self.is_international(a, b))
        return f
