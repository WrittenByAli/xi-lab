"""
Evidence for the 75-80% question, using validation data only (2023-2025):

* subset accuracy of the chosen pre-toss model's out-of-sample validation predictions;
* an optimistic in-sample ceiling: the same logistic fitted AND scored on 2023-2025
  (no generalisation gap at all) for this feature set;
* the share of matches that are close to 50/50 under the model.

    python ml/experiments/ceiling_analysis.py
"""

from __future__ import annotations

import json

import numpy as np

from ml.evaluate.metrics import full_report
from ml.experiments.common import CACHE, ROOT
from ml.experiments.evaluate_holdout import subset_masks
from ml.experiments.run_experiments import get_features
from ml.models.match.features import ANTISYMMETRIC
from ml.models.match.model import fit_spec


def main():
    choice = json.loads((ROOT / "ml/experiments/choice_t20_male.json").read_text())
    F = get_features(choice["feature_config_name"])
    V = F[F["y"].notna() & (F["date"] >= "2023-01-01") & (F["date"] < "2026-01-01")].reset_index(
        drop=True
    )
    vp = __import__("pandas").read_parquet(
        CACHE / "valpreds_male__fc_hl180_k4__final_cand_pre_noform_platt.parquet"
    )
    V = V.merge(vp[["match_id", "p"]], on="match_id")
    y, p = V["y"].to_numpy(), V["p"].to_numpy()
    out = {"validation_oos_overall": full_report(y, p, bootstrap=False)}
    out["validation_oos_subsets"] = {}
    for k, mk in subset_masks(V).items():
        if mk.sum() >= 20:
            r = full_report(y[mk], p[mk], bootstrap=True)
            out["validation_oos_subsets"][k] = {
                kk: r[kk] for kk in ("n", "accuracy", "accuracy_ci95", "log_loss")
            }
    spec = {**choice["models"]["pre_toss"], "platt": False}
    ins = fit_spec(spec, V, ANTISYMMETRIC).predict_proba(V)
    out["in_sample_ceiling_logit_2023_2025"] = {
        k: v
        for k, v in full_report(y, ins, bootstrap=False).items()
        if k in ("n", "accuracy", "log_loss", "brier")
    }
    lg = {
        "kind": "lgbm",
        "features": choice["models"]["pre_toss"]["features"],
        "params": {"num_leaves": 63, "min_data_in_leaf": 10, "lambda_l2": 0.0},
    }
    out["in_sample_lgbm_63_leaves_2023_2025_(memorisation,_not_a_ceiling)"] = {
        k: v
        for k, v in full_report(
            y, fit_spec(lg, V, ANTISYMMETRIC).predict_proba(V), bootstrap=False
        ).items()
        if k in ("n", "accuracy", "log_loss")
    }
    conf = np.maximum(p, 1 - p)
    out["share_conf_below_0.55"] = round(float((conf < 0.55).mean()), 4)
    out["share_conf_below_0.60"] = round(float((conf < 0.60).mean()), 4)
    out["expected_accuracy_if_calibrated"] = round(float(conf.mean()), 4)
    (ROOT / "ml/experiments/results/ceiling_analysis_t20_male.json").write_text(
        json.dumps(out, indent=2)
    )
    print(json.dumps({k: v for k, v in out.items() if k != "validation_oos_overall"}, indent=1))


if __name__ == "__main__":
    main()
