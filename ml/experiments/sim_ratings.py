"""Tune the outcome ratings (ml/models/ball/ratings.py) on 2023 ball log loss.

League rates and priors are fitted on data before 2023; ratings are as-of each month.
    python ml/experiments/sim_ratings.py
"""

# ruff: noqa: N812

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pandas as pd

from ml.experiments.common import ROOT
from ml.models.ball import ratings as R

# Second round; the first (from half-life 730, k_bat 150/300, k_bowl 300/600, k_phase 300,
# no team prior: 1.57377) moved every value to the current RatingConfig defaults.
GRID: list = [
    ("k_phase_bat", [3000.0]),
    ("k_phase_bowl", [3000.0]),
    ("k_bat", [(150.0, 1200.0, 3000.0), (250.0, 600.0, 3000.0)]),
    ("k_bowl", [(600.0, 2400.0, 600.0), (1200.0, 1200.0, 600.0)]),
    ("half_life_days", [500.0, 1095.0]),
    ("team_prior", [0.3, 0.75]),
]


def data(end: str = "2024-01-01") -> R.Balls:
    if pd.Timestamp(end) > pd.Timestamp("2026-01-01"):
        raise ValueError("matches from 2026 on are the holdout")
    base = ROOT / "data/interim/t20/male"
    return R.load_balls(
        pd.read_parquet(base / "balls.parquet"),
        pd.read_parquet(base / "matches.parquet"),
        pd.read_parquet(base / "playing_xi.parquet"),
        pd.read_parquet(base / "innings.parquet"),
        end,
    )


def ball_loss(
    b: R.Balls, sit: R.Situation, offsets: np.ndarray, start: str, end: str
) -> np.ndarray:
    lo, hi = np.searchsorted(b.months, [pd.Timestamp(start), pd.Timestamp(end)])
    k = (b.month >= lo) & (b.month < hi)
    p = R.softmax(sit.logits(b.inn[k], b.over[k], b.wkt[k], b.rrr[k]) + offsets[k])
    return -np.log(p[np.arange(k.sum()), b.y[k]])


def tune() -> None:
    """One-at-a-time search on 2023, league rates and priors held fixed."""
    b = data()
    cur = R.RatingConfig()
    sit, pri, _, _ = R.fit(b, cur, "2023-01-01", n_outer=2)

    def score(cfg: R.RatingConfig) -> np.ndarray:
        _, off, _ = R.Walk(b, cfg).run(sit, pri)
        return ball_loss(b, sit, off, "2023-01-01", "2024-01-01")

    best = score(cur)
    print(f"start {best.mean():.5f}", flush=True)
    for name, options in GRID:
        for v in options:
            cfg = replace(cur, **{name: v})
            if cfg == cur:
                continue
            ll = score(cfg)
            d = ll - best
            se = d.std() / np.sqrt(len(d))
            print(f"{name}={v}: {ll.mean():.5f} ({d.mean():+.5f} se {se:.5f})", flush=True)
            if d.mean() < 0:
                cur, best = cfg, ll
    print("chosen", json.dumps(cur.to_dict()), f"{best.mean():.5f}")


if __name__ == "__main__":
    tune()
