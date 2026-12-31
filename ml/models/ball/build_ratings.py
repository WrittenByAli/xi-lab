"""Build the simulator's artifact: every player's current outcome ratings.

    python ml/models/ball/build_ratings.py                       # state up to 2026-01-01
    python ml/models/ball/build_ratings.py --through 2027-01-01  # include later matches

League rates and priors are always fitted on matches before 2026-01-01 (the holdout starts
there). `--through` only decides how recent the players' own records are, like the monthly
snapshots the app already serves; nothing is tuned or checked on those matches.

Writes outcome_ratings_t20_male.npz to data/processed/_experimental/ball/ (copy it to
data/processed/models/ball/ to serve it) and ml/simulate/situation_t20.json.
"""

# ruff: noqa: N812

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ml.models.ball import ratings as R
from ml.simulate import engine

ROOT = Path(__file__).resolve().parents[3]
FIT_END = "2026-01-01"
OUT = ROOT / "data/processed/_experimental/ball"


def build(through: str = FIT_END, out: Path = OUT, write_situation: bool = True) -> Path:
    base = ROOT / "data/interim/t20/male"
    b = R.load_balls(
        pd.read_parquet(base / "balls.parquet"),
        pd.read_parquet(base / "matches.parquet"),
        pd.read_parquet(base / "playing_xi.parquet"),
        pd.read_parquet(base / "innings.parquet"),
        through,
    )
    cfg = R.RatingConfig()
    last = len(b.months) - 1  # the month after the last one with data in it
    sit, priors, asof, _ = R.fit(b, cfg, FIT_END, want=[last])
    a = asof[last]
    out.mkdir(parents=True, exist_ok=True)
    path = out / "outcome_ratings_t20_male.npz"
    everyone = np.arange(len(b.players))
    # The last row is what a player with no record gets.
    unknown = [np.repeat(p[-R.N_PLAYED][None, None], 3, axis=1) for p in (priors.bat, priors.bowl)]
    np.savez_compressed(
        path,
        players=np.array(b.players),
        bat=np.concatenate([a.batting(everyone), unknown[0]]).astype(np.float32),
        bowl=np.concatenate([a.bowling(everyone), unknown[1]]).astype(np.float32),
        per_match=np.nan_to_num(np.append(a.bowl_per_match, 0.0)).astype(np.float32),
        venues=np.array(b.venues),
        venue=a.venue.astype(np.float32),
        meta=json.dumps({"through": through, "fit_end": FIT_END, "config": cfg.to_dict()}),
    )
    if write_situation:
        s = R.situation_for_engine(sit, engine.LEAGUE_PROBS)
        engine.SITUATION_PATH.write_text(
            json.dumps({k: np.round(v, 4).tolist() for k, v in s.items()}) + "\n"
        )
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--through", default=FIT_END)
    print(build(ap.parse_args().through))
