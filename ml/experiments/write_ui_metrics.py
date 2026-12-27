"""
Write data/processed/metrics/backtest_{fmt}_{gender}.json (served by GET /results)
from the one-time holdout evaluation, keeping every pre-audit key so the
BacktestMetrics schema and the UI keep working. New keys are additive
(pydantic ignores them until the schema declares them).

    python ml/experiments/write_ui_metrics.py --format t20 --gender male
"""

from __future__ import annotations

import argparse
import json

import numpy as np

from ml.experiments.common import ROOT
from ml.experiments.evaluate_holdout import score
from ml.experiments.train_final import frozen_path
from ml.models.match.features import FeatureConfig, build_features, load_inputs
from ml.models.match.predict import load_bundle


def kelly_roi(p: np.ndarray, y: np.ndarray) -> float:
    """Same even-money Kelly definition as the pre-audit backtest.py (kept for
    schema continuity; it is NOT a betting-return estimate: no odds exist)."""
    r = [max(0.0, 2 * pi - 1) * (2 * yi - 1) for pi, yi in zip(p, y, strict=False) if pi > 0.5]
    return float(np.mean(r)) if r else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="t20")
    ap.add_argument("--gender", default="male")
    ap.add_argument("--moment", default="pre_toss")
    a = ap.parse_args()
    hold = json.loads(
        (ROOT / f"ml/experiments/results/holdout_{a.format}_{a.gender}.json").read_text()
    )
    frozen = json.loads(frozen_path(a.format, a.gender).read_text())
    r = hold["results"][a.moment]
    bundle = load_bundle(a.format, a.gender)
    meta = bundle["meta"]
    model = bundle["models"][a.moment]
    F = build_features(load_inputs(a.format, a.gender), FeatureConfig(**frozen["feature_config"]))
    H = F[(F["date"] >= "2026-01-01") & F["y"].notna()]
    p = score(H, bundle, a.moment)
    val = (frozen["chosen"].get("validation_metrics") or {}).get(a.moment) or {}
    cp_doc = json.loads((ROOT / "ml/models/match/confident_picks.json").read_text())
    cp = (cp_doc["models"].get(f"{a.format}_{a.gender}") or {}).get(a.moment)
    out = {
        "format": a.format,
        "gender": a.gender,
        "test_matches": r["n"],
        "val_matches": val.get("n"),
        "test_period": f"{hold['holdout_period'][0]} to {hold['holdout_period'][1]} (frozen holdout, evaluated once)",
        "brier_score": r["brier"],
        "log_loss": r["log_loss"],
        "accuracy": r["accuracy"],
        "kelly_roi": round(kelly_roi(p, H["y"].to_numpy()), 6),
        "calibration": r["reliability"],
        "baseline_brier": 0.25,
        "feature_weights": dict(
            zip(model["features"], [round(float(x), 4) for x in model["coef"]], strict=False)
        )
        if model["kind"] == "logit"
        else {},
        "bias": 0.0,
        "l2": 1.0 / float(frozen["chosen"]["models"][a.moment].get("C", 1.0)),
        "normalization": {
            "mean": [0.0] * len(model["features"]),
            "std": [round(float(s), 6) for s in model["scale"]],
        }
        if model["kind"] == "logit"
        else {},
        # ── additive keys (audit) ──
        "model_version": meta["version"],
        "model_type": "antisymmetric L2 logistic regression on walk-forward XI/team features (Platt-scaled)",
        "prediction_moment": a.moment,
        "accuracy_ci95": r.get("accuracy_ci95"),
        "brier_ci95": r.get("brier_ci95"),
        "log_loss_ci95": r.get("log_loss_ci95"),
        "ece": r.get("ece"),
        "balanced_accuracy": r.get("balanced_accuracy"),
        "macro_f1": r.get("macro_f1"),
        "confidence_table": r.get("confidence_table"),
        "subsets": r.get("subsets"),
        "confident_picks": {**cp, "rule": cp_doc["rule"]} if cp else None,
        "validation": val,
        "training_window": frozen["training_window"],
        "frozen_config": hold["frozen_config"],
        "evaluated_at": hold["evaluated_at"],
        "notes": "Not betting advice. kelly_roi uses even-money odds and is kept only for schema continuity.",
    }
    md = ROOT / "data/processed/metrics"
    (md / f"backtest_{a.format}_{a.gender}.json").write_text(json.dumps(out, indent=2))
    if a.gender == "male":
        (md / f"backtest_{a.format}.json").write_text(json.dumps(out, indent=2))
    print(
        json.dumps(
            {
                k: out[k]
                for k in ("format", "gender", "test_matches", "accuracy", "brier_score", "log_loss")
            }
        )
    )


if __name__ == "__main__":
    main()
