"""
ONE-TIME evaluation of the frozen model on the untouched holdout
(matches dated >= 2026-01-01).

Refuses to run unless FROZEN_CONFIG exists and the artifact's training
window ends before the holdout; refuses a second run (marker file) unless
--allow-repeat is given, in which case the repeat is logged in the output.

    python ml/experiments/evaluate_holdout.py --format t20 --gender male
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

from ml.evaluate.metrics import confidence_table, full_report
from ml.experiments.common import EXP_DIR, HOLDOUT_START, ROOT, git_head
from ml.experiments.train_final import frozen_path
from ml.models.match.features import FeatureConfig, build_features, load_inputs
from ml.models.match.predict import _model_prob, artifact_dir, load_bundle

FULL_MEMBERS = {
    "Afghanistan",
    "Australia",
    "Bangladesh",
    "England",
    "India",
    "Ireland",
    "New Zealand",
    "Pakistan",
    "South Africa",
    "Sri Lanka",
    "West Indies",
    "Zimbabwe",
}
COMPETITIONS = {
    "IPL": ["ipl"],
    "BBL": ["bbl"],
    "Blast": ["t20_blast", "natwest_t20_blast", "vitality_blast_men"],
    "PSL": ["psl"],
    "CPL": ["cpl"],
}


def subset_masks(H: pd.DataFrame) -> dict[str, np.ndarray]:
    intl = (H["team_type"] == "international").to_numpy()
    fm1, fm2 = H["team1"].isin(FULL_MEMBERS).to_numpy(), H["team2"].isin(FULL_MEMBERS).to_numpy()
    out = {
        "international": intl,
        "club_franchise_domestic": ~intl,
        "intl_full_vs_full": intl & fm1 & fm2,
        "intl_full_vs_associate": intl & (fm1 ^ fm2),
        "intl_associate_vs_associate": intl & ~fm1 & ~fm2,
    }
    for k, ids in COMPETITIONS.items():
        out[k] = H["league_id"].isin(ids).to_numpy()
    comp = H["competition"].fillna("")
    out["T20_World_Cup"] = (
        comp.str.contains("World Cup|World Twenty20|World T20", case=False)
        & ~comp.str.contains("Qualif|Region", case=False)
    ).to_numpy()
    for y in sorted(H["date"].dt.year.unique()):
        out[f"season_{y}"] = (H["date"].dt.year == y).to_numpy()
    return out


def score(F: pd.DataFrame, bundle: dict, moment: str) -> np.ndarray:
    model = bundle["models"][moment]
    cols = sorted(set(F.columns))
    recs = F[cols].to_dict("records")
    return np.array([_model_prob(model, r) for r in recs])


def evaluate(F: pd.DataFrame, bundle: dict, n_boot: int = 1000) -> dict:
    res = {}
    for moment in bundle["models"]:
        p = score(F, bundle, moment)
        y = F["y"].to_numpy()
        rep = full_report(y, p, n_boot=n_boot)
        rep["confidence_table"] = confidence_table(y, p)
        subs = {}
        for name, mk in subset_masks(F).items():
            if mk.sum() >= 20:
                r = full_report(y[mk], p[mk], n_boot=n_boot)
                subs[name] = {
                    k: r[k]
                    for k in ("n", "accuracy", "brier", "log_loss", "ece", "accuracy_ci95")
                    if k in r
                }
            elif mk.sum() > 0:
                subs[name] = {"n": int(mk.sum()), "note": "fewer than 20 matches; not reported"}
        rep["subsets"] = subs
        res[moment] = rep
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="t20")
    ap.add_argument("--gender", default="male")
    ap.add_argument("--allow-repeat", action="store_true")
    a = ap.parse_args()
    fp = frozen_path(a.format, a.gender)
    if not fp.exists():
        raise SystemExit(f"refusing: {fp} missing; freeze the configuration first")
    frozen = json.loads(fp.read_text())
    if pd.Timestamp(frozen["training_window"][1]) >= HOLDOUT_START:
        raise SystemExit("refusing: training window overlaps the holdout")
    marker = EXP_DIR / "results" / f"HOLDOUT_EVALUATED_{a.format}_{a.gender}.json"
    if marker.exists() and not a.allow_repeat:
        raise SystemExit(f"refusing: holdout already evaluated ({marker}); results are final")
    load_bundle.cache_clear()
    bundle = load_bundle(a.format, a.gender)
    meta = bundle["meta"]
    assert meta["feature_config"] == frozen["feature_config"], (
        "artifact does not match FROZEN_CONFIG"
    )

    inp = load_inputs(a.format, a.gender)
    F = build_features(inp, FeatureConfig(**frozen["feature_config"]))
    H = F[(F["date"] >= HOLDOUT_START) & F["y"].notna()].reset_index(drop=True)
    excluded = F[(F["date"] >= HOLDOUT_START) & F["y"].isna()]
    out = {
        "format": a.format,
        "gender": a.gender,
        "frozen_config": str(fp.relative_to(ROOT)),
        "frozen_at": frozen["frozen_at"],
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_head_at_eval": git_head(),
        "artifact": str(artifact_dir(a.format, a.gender).relative_to(ROOT)),
        "model_version": meta["version"],
        "holdout_period": [str(H["date"].min().date()), str(H["date"].max().date())],
        "n_holdout_labelled": int(len(H)),
        "n_holdout_excluded_no_label": int(len(excluded)),
        "repeat_evaluation": bool(marker.exists()),
        "results": evaluate(H, bundle),
    }
    (EXP_DIR / "results").mkdir(parents=True, exist_ok=True)
    path = EXP_DIR / "results" / f"holdout_{a.format}_{a.gender}.json"
    path.write_text(json.dumps(out, indent=2))
    marker.write_text(
        json.dumps({"evaluated_at": out["evaluated_at"], "result_file": str(path.name)})
    )
    for m, r in out["results"].items():
        print(
            m,
            {
                k: r.get(k)
                for k in (
                    "n",
                    "accuracy",
                    "accuracy_ci95",
                    "log_loss",
                    "log_loss_ci95",
                    "brier",
                    "brier_ci95",
                    "ece",
                )
            },
        )
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
