"""Match-level evaluation of the simulator: win probability, totals, batting positions.

Cards for every evaluation match are built once per ratings source and cached; variants of
the engine or the bowling selection then re-score in about a minute.

    python ml/experiments/sim_eval.py --build ratings          # as-of outcome ratings
"""

# ruff: noqa: N812

from __future__ import annotations

import argparse
import pickle
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from ml.evaluate.metrics import log_loss
from ml.experiments import sim_ratings
from ml.experiments.sim_data import CACHE, load, month_start
from ml.models.ball import ratings as R
from ml.simulate import engine as E

PHASES = [(0, 5), (6, 15), (16, 19)]
NAMES = ["powerplay", "middle", "death"]


def build_ratings(
    fit_end: str = "2023-01-01",
    cfg: R.RatingConfig | None = None,
    start: str = "2021-01-01",
    end: str = "2026-01-01",
    name: str = "ratings",
) -> None:
    """Player and venue ratings as of each match's month, league rates fitted before 2023."""
    cfg = cfg or R.RatingConfig()
    b = sim_ratings.data(end)
    matches = load(start, end)
    code = {p: i for i, p in enumerate(b.players)}
    vcode = {v: i for i, v in enumerate(b.venues)}
    months = {int(np.searchsorted(b.months, month_start(m.date))) for m in matches}
    sit, pri, asof, off = R.fit(b, cfg, fit_end, want=months)
    lo, hi = "2023-01-01", "2024-01-01"
    print(name, "2023 ball log loss", round(sim_ratings.ball_loss(b, sit, off, lo, hi).mean(), 5))
    out = {}
    for m in matches:
        a = asof[int(np.searchsorted(b.months, month_start(m.date)))]
        sides = {}
        for team, xi in m.xi.items():
            ix = np.array([code[p] for p in xi])
            sides[team] = {
                "bat": a.batting(ix), "bowl": a.bowling(ix), "slot": a.slot[ix],
                "per_match": a.bowl_per_match[ix], "phase": a.bowl_phase[ix],
            }  # fmt: skip
        v = vcode.get(m.venue)
        out[m.match_id] = {"venue": np.zeros(9) if v is None else a.venue[v], "sides": sides}
    with open(CACHE / f"eval_{name}.pkl", "wb") as f:
        pickle.dump({"situation": sit, "priors": pri, "matches": out, "config": cfg.to_dict()}, f)


# ── scoring ──────────────────────────────────────────────────────────────────

_DATA: dict = {}


def _init(settings: dict, name: str = "ratings") -> None:
    """Per process: load the cards and apply engine settings (module constants)."""
    with open(CACHE / f"eval_{name}.pkl", "rb") as f:
        _DATA.update(pickle.load(f))
    sit = E.Situation(**R.situation_for_engine(_DATA["situation"], E.LEAGUE_PROBS))
    E.load_situation = lambda: sit  # type: ignore[assignment]
    for k, v in settings.items():
        setattr(E, k, v)


def cards(effects: np.ndarray, venue: np.ndarray | None = None) -> list[dict]:
    """(players, 3, 9) log effects -> phase probability dicts."""
    league = np.stack([E.LEAGUE_PROBS[k] for k in NAMES])
    p = league * np.exp(effects + (0 if venue is None else venue))
    p /= p.sum(-1, keepdims=True)
    return [dict(zip(NAMES, x, strict=True)) for x in p]


def attack_of(side: dict, probs: list[dict], work_weight: float, size: int) -> list:
    """The bowlers a captain would use: runs saved per ball, plus a credit for how much the
    player usually bowls (`work_weight` runs per ball for a full four overs a match)."""
    bowl = [E.BowlingCard(str(i), p, 4) for i, p in enumerate(probs)]
    work = np.nan_to_num(side["per_match"], nan=0.0)
    value = [
        np.dot([0.3, 0.5, 0.2], [E.bowling_value(c, k) for k in NAMES]) for c in bowl
    ] + work_weight * np.minimum(work, 20) / 20
    return [bowl[i] for i in np.argsort(-np.asarray(value), kind="stable")[:size]]


def one(m, n_sims: int, scale: float, work_weight: float, size: int, seed: int = 0) -> dict:
    rec = _DATA["matches"][m.match_id]
    a, b = rec["sides"][m.first], rec["sides"][m.second]
    v = rec["venue"]

    def bat(s):
        return [E.BattingCard(str(i), p) for i, p in enumerate(cards(scale * s["bat"][:11], v))]

    def bowl(s):
        return attack_of(s, cards(scale * s["bowl"]), work_weight, size)

    kw: dict = {"phases": PHASES, "phase_names": NAMES}
    ctx = E.MatchContext(bat(a), bowl(b), 20, **kw)
    r = E.simulate_match(ctx, bat(b), bowl(a), n_sims=n_sims, crn_seed=seed)
    s1 = r["team1_scores"]
    return {
        "match_id": m.match_id, "year": m.date.year, "y": m.y_first,
        "p": r["team1_win_prob"] + 0.5 * r["tie_prob"],
        "mean1": s1.mean(), "var1": s1.var(), "wkts1": r["team1_wickets_mean"],
        "mean2": r["team2_mean_score"],
        "cov": float(np.cov(s1, r["team2_scores"])[0, 1]),
    }  # fmt: skip


def _chunk(args) -> list[dict]:
    ms, kw = args
    return [one(m, **kw) for m in ms]


def run(
    matches, settings=None, n_sims=400, scale=1.0, work_weight=0.25, size=5, jobs=4, name="ratings"
):
    kw = {"n_sims": n_sims, "scale": scale, "work_weight": work_weight, "size": size}
    parts = [matches[i::16] for i in range(16)]
    with ProcessPoolExecutor(jobs, initializer=_init, initargs=(settings or {}, name)) as ex:
        rows = [r for part in ex.map(_chunk, [(p, kw) for p in parts]) for r in part]
    return pd.DataFrame(rows).set_index("match_id").loc[[m.match_id for m in matches]]


def summarise(name: str, y: np.ndarray, p: np.ndarray) -> dict:
    """Accuracy, log loss and calibration slope (logit(p) scaled to fit y best)."""
    z = np.log(np.clip(p, 1e-3, 1 - 1e-3) / np.clip(1 - p, 1e-3, 1 - 1e-3))
    grid = np.linspace(0, 3, 301)
    lls = [log_loss(y, 1 / (1 + np.exp(-g * z))) for g in grid]
    r: dict = {
        "name": name, "n": len(y), "acc": float(np.mean((p > 0.5) == (y > 0.5))),
        "ll": log_loss(y, p), "slope": float(grid[int(np.argmin(lls))]), "sd_p": float(p.std()),
    }  # fmt: skip
    print(
        "{name:28s} n={n} acc={acc:.4f} ll={ll:.4f} slope={slope:.2f} sd(p)={sd_p:.3f}".format(**r)
    )
    return r


def paired(y: np.ndarray, a: np.ndarray, b: np.ndarray, n: int = 2000) -> dict:
    """Bootstrap of (b - a) over matches: accuracy and log loss."""
    rng = np.random.default_rng(20260101)

    def ll(p):
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return -(y * np.log(p) + (1 - y) * np.log(1 - p))

    da = ((b > 0.5) == (y > 0.5)).astype(float) - ((a > 0.5) == (y > 0.5))
    dl = ll(b) - ll(a)
    ix = rng.integers(0, len(y), (n, len(y)))
    q = lambda d: [round(float(v), 4) for v in np.percentile(d[ix].mean(1), [2.5, 97.5])]  # noqa: E731
    return {"acc": round(float(da.mean()), 4), "acc_ci": q(da),
            "ll": round(float(dl.mean()), 4), "ll_ci": q(dl)}  # fmt: skip


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", choices=["ratings"])
    a = ap.parse_args()
    t = time.time()
    if a.build == "ratings":
        build_ratings()
    print("s", round(time.time() - t))
