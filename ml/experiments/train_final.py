"""
Freeze the chosen configuration, refit on every labelled match before
2026-01-01 and write the production artifact. Does NOT evaluate the holdout
(see evaluate_holdout.py, which refuses to run without FROZEN_CONFIG).

    python ml/experiments/train_final.py --choice ml/experiments/choice_t20_male.json
"""

from __future__ import annotations

import argparse
import json
import time

import pandas as pd

from ml.experiments.common import EXP_DIR, HOLDOUT_START, ROOT, dataset_hash, git_head
from ml.models.match.artifact import latest_name_map, save_artifact
from ml.models.match.features import ANTISYMMETRIC, FeatureConfig, build_features, load_inputs
from ml.models.match.model import fit_spec


def frozen_path(fmt: str, gender: str):
    return EXP_DIR / (
        "FROZEN_CONFIG.json"
        if (fmt, gender) == ("t20", "male")
        else f"FROZEN_CONFIG_{fmt}_{gender}.json"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--choice", required=True)
    a = ap.parse_args()
    choice = json.loads((ROOT / a.choice).read_text())
    fmt, gender = choice["format"], choice["gender"]
    cfg = FeatureConfig(**choice["feature_config"])
    inp = load_inputs(fmt, gender)
    F, state = build_features(inp, cfg, return_state=True)
    last_date = F["date"].max()
    last_day = int((last_date - pd.Timestamp("2000-01-01")).days)
    lab = F[F["y"].notna() & (F["date"] < HOLDOUT_START)]
    if choice.get("train_start"):
        lab = lab[lab["date"] >= pd.Timestamp(f"{choice['train_start']}-01-01")]
    t0 = time.time()
    fitted = {m: fit_spec(s, lab, ANTISYMMETRIC) for m, s in choice["models"].items()}

    frozen = {
        "format": fmt,
        "gender": gender,
        "chosen": choice,
        "feature_config": cfg.to_dict(),
        "training_window": [str(lab["date"].min().date()), str(lab["date"].max().date())],
        "n_training_matches": int(len(lab)),
        "holdout": f"matches dated >= {HOLDOUT_START.date()} (not used for any choice)",
        "seed": 42,
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_head": git_head(),
        "dataset_hash": dataset_hash(fmt, gender),
    }
    fp = frozen_path(fmt, gender)
    fp.write_text(json.dumps(frozen, indent=2))
    print(f"wrote {fp}")

    xi = (
        inp["xi"]
        .merge(inp["matches"][["match_id", "date"]], on="match_id")
        .sort_values(["date", "xi_slot"])
    )
    version = f"match-{fmt}-{gender}-{time.strftime('%Y%m%d')}"
    meta = {
        "version": version,
        "format": fmt,
        "gender": gender,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "training_window": frozen["training_window"],
        "n_training_matches": frozen["n_training_matches"],
        "feature_config": cfg.to_dict(),
        "features": {m: s.get("features") for m, s in choice["models"].items()},
        "validation_metrics": choice.get("validation_metrics"),
        "state_data_through": str(last_date.date()),
        "git_head": frozen["git_head"],
        "dataset_hash": frozen["dataset_hash"],
        "notes": "Probabilities are for the two named XIs; antisymmetric by construction. Not betting advice.",
    }
    out = ROOT / "data" / "processed" / "models" / "match" / f"{fmt}_{gender}"
    save_artifact(
        out, fitted, choice["models"], state, last_day, latest_name_map(xi), ANTISYMMETRIC, meta
    )
    print(f"artifact -> {out} ({time.time() - t0:.1f}s fit)")


if __name__ == "__main__":
    main()
