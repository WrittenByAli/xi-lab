"""
Score FROZEN baselines on the 2026 holdout for context (run after the main
holdout evaluation; nothing here feeds back into model choice).

  * original logistic exactly as shipped (weights/normalisation from the
    pre-audit backtest_t20_male.json, original stale ratings, post-match lineups)
  * original 4-feature logistic refit on 2025 with as-of ratings and official XIs
  * team-name Elo (K=32, the best raw team-Elo K on validation)
  * toss winner / bat-first side rules (rates from pre-2026 data)

    python ml/experiments/holdout_baselines.py
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ml.evaluate import backtest as bt
from ml.evaluate.metrics import full_report
from ml.experiments.common import HOLDOUT_START, ROOT
from ml.experiments.original_baseline import _features
from ml.experiments.run_experiments import get_features, predict_spec


def main():
    out = {}
    F = get_features("fc_default")
    lab = F[F["y"].notna()]
    H = lab[lab["date"] >= HOLDOUT_START]
    pre = lab[lab["date"] < HOLDOUT_START]
    y = H["y"].to_numpy()
    out["team_elo_K32"] = full_report(y, 1 / (1 + 10 ** (-H["d_t_elo"].to_numpy() / 400)))
    out["toss_winner_rule"] = full_report(
        y, predict_spec({"kind": "side_rule", "column": "toss_winner"}, pre, H)
    )
    out["bat_first_rule"] = full_report(
        y, predict_spec({"kind": "side_rule", "column": "bat_first_from_toss"}, pre, H)
    )

    cols = ["bat_diff", "bat_top3_diff", "bowl_diff", "bowl_top3_diff"]
    shipped = json.loads(
        (ROOT / "data/processed/_backup_pre_audit/metrics/backtest_t20_male.json").read_text()
    )
    w = np.array([shipped["feature_weights"][c] for c in cols])
    mu, sd = np.array(shipped["normalization"]["mean"]), np.array(shipped["normalization"]["std"])
    orig_r = pd.read_parquet(
        ROOT / "data/processed/_backup_pre_audit/models/ability/male/ratings.parquet"
    )
    lu = bt._index_lineups_by_match_team(
        pd.read_parquet(ROOT / "data/interim/t20/male/lineups.parquet")
    )
    X = H[["match_id", "date", "team1", "team2", "y"]].merge(
        _features(H, orig_r, lu), on="match_id"
    )
    p = np.clip(
        bt._predict_logistic((X[cols].to_numpy(float) - mu) / sd, w, shipped["bias"]), 0.01, 0.99
    )
    rep = full_report(X["y"].to_numpy(), p)
    rep["coverage_of_holdout"] = round(len(X) / len(H), 4)
    out["original_logistic_as_shipped"] = rep

    asof_r = pd.read_parquet(ROOT / "data/processed/models/ability/male/ratings.parquet")
    from ml.models.match.features import load_inputs

    xi = load_inputs("t20", "male")["xi"].rename(columns={"player_name": "player_id"})
    li = bt._index_lineups_by_match_team(xi)
    tr_m = lab[lab["date"].dt.year == 2025]
    Xt = tr_m[["match_id", "date", "team1", "team2", "y"]].merge(
        _features(tr_m, asof_r, li), on="match_id"
    )
    Xh = H[["match_id", "date", "team1", "team2", "y"]].merge(
        _features(H, asof_r, li), on="match_id"
    )
    xt = Xt[cols].to_numpy(float)
    m2, s2 = xt.mean(0), xt.std(0)
    s2[s2 < 1e-8] = 1
    w2, b2 = bt._fit_logistic((xt - m2) / s2, Xt["y"].to_numpy(), lr=0.1, epochs=2000, l2=0.001)
    p2 = np.clip(bt._predict_logistic((Xh[cols].to_numpy(float) - m2) / s2, w2, b2), 0.01, 0.99)
    rep = full_report(Xh["y"].to_numpy(), p2)
    rep["coverage_of_holdout"] = round(len(Xh) / len(H), 4)
    out["original_logistic_refit_2025_asof_xi"] = rep
    for k, v in out.items():
        print(
            k,
            {
                kk: v.get(kk)
                for kk in ("n", "accuracy", "accuracy_ci95", "log_loss", "brier", "ece")
            },
        )
    (ROOT / "ml/experiments/results/holdout_baselines_t20_male.json").write_text(
        json.dumps(out, indent=2)
    )


if __name__ == "__main__":
    main()
