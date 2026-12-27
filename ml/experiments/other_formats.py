"""
Apply the frozen T20-men recipe (feature config + model specs, NO re-tuning)
to the other format/gender combinations, then freeze, train and evaluate each
holdout once.

    python ml/experiments/other_formats.py
"""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np

from ml.experiments.common import (
    FOLDS,
    ROOT,
    dataset_hash,
    fold_metrics,
    fold_split,
    record,
    summarise,
)
from ml.models.match.features import ANTISYMMETRIC, FeatureConfig, build_features, load_inputs
from ml.models.match.model import fit_spec

COMBOS = [("t20", "female"), ("odi", "male"), ("odi", "female"), ("test", "male")]


def _expected(d):
    return 1.0 / (1.0 + 10.0 ** (-np.asarray(d, float) / 400.0))


def main():
    base = json.loads((ROOT / "ml/experiments/choice_t20_male.json").read_text())
    summary = {}
    for fmt, gender in COMBOS:
        inp = load_inputs(fmt, gender)
        F = build_features(inp, FeatureConfig(**base["feature_config"]))
        dh = dataset_hash(fmt, gender)
        mt = F[F["date"] < "2026-01-01"]
        info = {
            "n_matches_pre_holdout": int(len(mt)),
            "n_labelled_pre_holdout": int(mt["y"].notna().sum()),
        }
        if fmt == "test":
            info["draw_or_unlabelled_rate_pre_holdout"] = round(float(mt["y"].isna().mean()), 4)
        res = {}
        for name, spec in [("team_elo_raw", None), *base["models"].items()]:
            per_fold = {}
            for year in FOLDS:
                tr, va = fold_split(F, year)
                if len(va) < 10 or len(tr) < 50:
                    continue
                p = (
                    _expected(va["d_t_elo"])
                    if spec is None
                    else fit_spec(spec, tr, ANTISYMMETRIC).predict_proba(va)
                )
                per_fold[str(year)] = fold_metrics(va["y"].to_numpy(), p)
            if not per_fold:
                continue
            s = summarise(per_fold)
            record(
                {
                    "id": f"{gender}/{fmt}/transfer/{name}",
                    "dataset_hash": dh,
                    "model": name,
                    "spec": spec,
                    "per_fold": per_fold,
                    **s,
                    "observations": "frozen T20-men recipe applied without re-tuning",
                }
            )
            res[name] = {"per_fold": per_fold, **s}
            print(fmt, gender, name, s, flush=True)
        summary[f"{fmt}_{gender}"] = {**info, "validation": res}
        choice = {
            **base,
            "format": fmt,
            "gender": gender,
            "selection_basis": "transferred unchanged from the frozen T20-men choice",
            "validation_metrics": {m: res.get(m) for m in base["models"]},
        }
        cp = ROOT / f"ml/experiments/choice_{fmt}_{gender}.json"
        cp.write_text(json.dumps(choice, indent=2))
        py = sys.executable
        subprocess.run(
            [py, "ml/experiments/train_final.py", "--choice", str(cp.relative_to(ROOT))],
            cwd=ROOT,
            check=True,
        )
        subprocess.run(
            [py, "ml/experiments/evaluate_holdout.py", "--format", fmt, "--gender", gender],
            cwd=ROOT,
            check=True,
        )
    (ROOT / "ml/experiments/results/other_formats_validation.json").write_text(
        json.dumps(summary, indent=2)
    )


if __name__ == "__main__":
    main()
