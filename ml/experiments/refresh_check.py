"""
Should the match model's weights be refitted on 2026 before it forecasts 2027?

    python ml/experiments/refresh_check.py --choice ml/experiments/choice_t20_male_v2.json

Player and team ratings already move with every match. The weights that turn them into a
win chance were fitted on matches before 2026. This asks, on the validation years only
(2023 to 2025), what one more year of labelled matches is worth: each year Y is scored
once with weights fitted before Y ("fresh") and once with weights fitted before Y-1
("a year old"). The frozen features and settings are used unchanged, and no match from
2026 is read for scoring.
"""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from ml.experiments.common import EXP_DIR, HOLDOUT_START, ROOT
from ml.experiments.train_final_v2 import full_table
from ml.models.match.features import ANTISYMMETRIC, load_inputs
from ml.models.match.model import fit_spec
from ml.models.match.ratings import RATING_FEATURES, load_balls

YEARS = (2023, 2024, 2025)


def score(p: np.ndarray, y: np.ndarray) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return {
        "n": int(len(y)),
        "accuracy": round(float(((p > 0.5) == (y > 0.5)).mean()), 4),
        "log_loss": round(float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()), 5),
        "brier": round(float(((p - y) ** 2).mean()), 5),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--choice", required=True)
    choice = json.loads((ROOT / ap.parse_args().choice).read_text())
    fmt, gender = choice["format"], choice["gender"]
    F, _, _ = full_table(load_inputs(fmt, gender), load_balls(fmt, gender, ROOT), choice)
    F = F[F["y"].notna() & (F["date"] < HOLDOUT_START)].reset_index(drop=True)
    anti = ANTISYMMETRIC | set(RATING_FEATURES)
    spec = choice["models"]["pre_toss"]
    out: dict = {"format": fmt, "gender": gender, "moment": "pre_toss", "years": {}}
    pooled: dict[str, list[np.ndarray]] = {"fresh": [], "year_old": [], "y": []}
    for year in YEARS:
        test = F[F["date"].dt.year == year]
        y = test["y"].to_numpy(float)
        row = {}
        for name, before in (("fresh", year), ("year_old", year - 1)):
            train = F[F["date"] < pd.Timestamp(f"{before}-01-01")]
            p = np.asarray(fit_spec(spec, train, anti).predict_proba(test), float)
            pooled[name].append(p)
            row[name] = score(p, y)
        pooled["y"].append(y)
        out["years"][str(year)] = row
    y = np.concatenate(pooled["y"])
    fresh, old = (np.concatenate(pooled[k]) for k in ("fresh", "year_old"))
    out["pooled"] = {"fresh": score(fresh, y), "year_old": score(old, y)}

    def loss(p: np.ndarray) -> np.ndarray:
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return -(y * np.log(p) + (1 - y) * np.log(1 - p))

    d = loss(fresh) - loss(old)
    rng = np.random.default_rng(0)
    boot = d[rng.integers(0, len(d), (4000, len(d)))].mean(axis=1)
    out["log_loss_change_fresh_minus_year_old"] = {
        "mean": round(float(d.mean()), 5),
        "ci95": [round(float(q), 5) for q in np.quantile(boot, [0.025, 0.975])],
    }
    path = EXP_DIR / "results" / f"refresh_check_{fmt}_{gender}.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
