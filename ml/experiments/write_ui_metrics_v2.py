"""
Serve the v2 match model's figures: GET /results metrics and firm-call cut-offs.

Reads the one-time 2026 results (holdout_t20_*_v2.json, confident_picks_v2.json)
and rewrites data/processed/metrics/backtest_t20*.json and the T20 entries of
ml/models/match/confident_picks.json. It scores nothing.

    python ml/experiments/write_ui_metrics_v2.py
"""

from __future__ import annotations

import json

from ml.experiments.common import EXP_DIR, ROOT
from ml.experiments.train_final_v2 import frozen_path_v2

RESULTS = EXP_DIR / "results"
PICKS = ROOT / "ml" / "models" / "match" / "confident_picks.json"
METRICS = ROOT / "data" / "processed" / "metrics"
MOMENT = "pre_toss"


def exact(acc: float, n: int) -> float:
    """The result files round to four places, which can show 72.1495% as 72.2%.
    Recover the share from its count."""
    return round(round(acc * n) / n, 6)


def main() -> None:
    v2 = json.loads((RESULTS / "confident_picks_v2.json").read_text())
    served = json.loads(PICKS.read_text())
    for key, entry in v2["models"].items():
        for moment in entry.values():
            h = moment["holdout_2026"]
            h["accuracy"] = exact(h["accuracy"], h["n"])
            h["coverage"] = round(h["n"] / h["n_holdout"], 6)
            h["all_matches_accuracy"] = exact(h["all_matches_accuracy"], h["n_holdout"])
        served["models"][key] = entry
    served["t20_model"] = "v2"
    served["t20_chosen_at"] = v2["chosen_at"]
    served["t20_holdout_scored_at"] = v2["holdout_scored_at"]
    PICKS.write_text(json.dumps(served, indent=2) + "\n")

    for g in ("male", "female"):
        hold = json.loads((RESULTS / f"holdout_t20_{g}_v2.json").read_text())
        val = json.loads((RESULTS / f"match_v2_t20_{g}.json").read_text())
        frozen = json.loads(frozen_path_v2("t20", g).read_text())
        r = hold["results"][MOMENT]
        for part in (r, *r["confidence_table"], *r["subsets"].values()):
            part["accuracy"] = exact(part["accuracy"], part["n"])
        pooled = val[MOMENT]["validation_2023_2025"]["paired"]
        a, b = hold["holdout_period"]
        out = {
            "format": "t20",
            "gender": g,
            "test_matches": r["n"],
            "val_matches": pooled["n"],
            "test_period": f"{a} to {b} (never used for training or choices; second model scored on it)",
            "brier_score": r["brier"],
            "log_loss": r["log_loss"],
            "accuracy": r["accuracy"],
            "kelly_roi": None,  # schema key only; no odds exist and none are used
            "calibration": r["reliability"],
            "baseline_brier": 0.25,
            "feature_weights": {},  # two regressions (international, club): no single list
            "bias": 0.0,
            "l2": 1.0,
            "normalization": {},
            "model_version": hold["model_version"],
            "model_type": (
                "antisymmetric L2 logistic regressions for internationals and club games, on "
                "walk-forward XI/team features and opposition-adjusted ratings (Platt-scaled)"
            ),
            "prediction_moment": MOMENT,
            **{
                k: r.get(k)
                for k in (
                    "accuracy_ci95",
                    "brier_ci95",
                    "log_loss_ci95",
                    "ece",
                    "balanced_accuracy",
                    "macro_f1",
                    "confidence_table",
                    "subsets",
                )
            },
            "confident_picks": {**served["models"][f"t20_{g}"][MOMENT], "rule": served["rule"]},
            "validation": {
                "n": pooled["n"],
                "accuracy": pooled["acc_b"],
                "log_loss": pooled["ll_b"],
            },
            "training_window": frozen["training_window"],
            "evaluated_at": hold["evaluated_at"],
            "notes": "Not betting advice.",
        }
        names = [f"backtest_t20_{g}"] + (["backtest_t20"] if g == "male" else [])
        for name in names:
            (METRICS / f"{name}.json").write_text(json.dumps(out, indent=2))
        print(g, out["accuracy"], out["accuracy_ci95"], out["brier_score"], out["ece"])


if __name__ == "__main__":
    main()
