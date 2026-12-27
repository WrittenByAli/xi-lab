"""
Re-score the ORIGINAL logistic baseline (ml/evaluate/backtest.py) under the
audit protocol, and isolate the effect of each of its defects.

Variants
--------
ratings : "orig"    = the pre-audit ratings (frozen after 2023-12),
                      restored from data/processed/_backup_pre_audit
          "asof"    = refreshed ratings (every month, as-of priors)
lineup  : "batted"  = lineups.parquet (who batted/bowled: POST-MATCH info)
          "xi"      = official playing XI (pre-match)
fit     : "prev_year" = fit on the previous calendar year only (the
          original design: fit on 2023, test on 2024+); folds 2023/24/25.

Labels follow the audit rules (ties -> super-over winner, else excluded).
Evaluated in Cricsheet orientation (A = team1), as the original model was
(it has an intercept, so it is not antisymmetric).

    python ml/experiments/original_baseline.py
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ml.evaluate import backtest as bt
from ml.evaluate.metrics import full_report
from ml.experiments.common import CACHE, FOLDS, ROOT, dataset_hash, fold_metrics, record, summarise
from ml.models.match.features import build_match_table, load_inputs


def _features(mt, ratings, lineup_index):
    rbp = bt._index_ratings_by_player(ratings)
    rows = []
    for m in mt.itertuples(index=False):
        t1 = bt._get_team_ratings(rbp, lineup_index, m.match_id, m.team1, m.date)
        t2 = bt._get_team_ratings(rbp, lineup_index, m.match_id, m.team2, m.date)
        f = bt._compute_features(t1, t2)
        if f is None:
            continue
        rows.append({"match_id": m.match_id, **f})
    return pd.DataFrame(rows)


def main():
    inp = load_inputs("t20", "male")
    mt = build_match_table(inp)
    mt = mt[mt["y"].notna()]
    ratings = {
        "orig": pd.read_parquet(
            ROOT / "data/processed/_backup_pre_audit/models/ability/male/ratings.parquet"
        ),
        "asof": pd.read_parquet(ROOT / "data/processed/models/ability/male/ratings.parquet"),
    }
    lu = inp["xi"].rename(columns={"player_name": "player_id"})
    lineups = {
        "batted": bt._index_lineups_by_match_team(
            pd.read_parquet(ROOT / "data/interim/t20/male/lineups.parquet")
        ),
        "xi": bt._index_lineups_by_match_team(lu),
    }
    cols = ["bat_diff", "bat_top3_diff", "bowl_diff", "bowl_top3_diff"]
    dh = dataset_hash("t20", "male")
    out = {}
    for rk, R in ratings.items():
        for lk, L in lineups.items():
            X = mt.merge(_features(mt, R, L), on="match_id")
            X = X[X["date"] < "2026-01-01"]
            per_fold = {}
            for year in FOLDS:
                tr = X[X["date"].dt.year == year - 1]
                va = X[X["date"].dt.year == year]
                xt, xv = tr[cols].to_numpy(float), va[cols].to_numpy(float)
                mu, sd = xt.mean(0), xt.std(0)
                sd[sd < 1e-8] = 1
                w, b = bt._fit_logistic(
                    (xt - mu) / sd, tr["y"].to_numpy(), lr=0.1, epochs=2000, l2=0.001
                )
                p = np.clip(bt._predict_logistic((xv - mu) / sd, w, b), 0.01, 0.99)
                per_fold[str(year)] = fold_metrics(va["y"].to_numpy(), p)
                if year == 2024:
                    per_fold["2024_full"] = full_report(va["y"].to_numpy(), p, n_boot=1000)
            s = summarise({k: v for k, v in per_fold.items() if k in map(str, FOLDS)})
            exp_id = f"male/original_logistic/ratings={rk}/lineup={lk}"
            record(
                {
                    "id": exp_id,
                    "dataset_hash": dh,
                    "model": "original 4-feature logistic (backtest.py)",
                    "spec": {"fit": "previous calendar year", "features": cols, "l2": 0.001},
                    "per_fold": {k: v for k, v in per_fold.items() if k != "2024_full"},
                    **s,
                    "observations": "lineup=batted uses post-match lineups (leak)",
                }
            )
            out[exp_id] = {"summary": s, "per_fold": per_fold}
            print(exp_id, s, {k: v["accuracy"] for k, v in per_fold.items()})
    CACHE.mkdir(parents=True, exist_ok=True)
    (ROOT / "ml/experiments/results").mkdir(parents=True, exist_ok=True)
    (ROOT / "ml/experiments/results/original_baseline.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
