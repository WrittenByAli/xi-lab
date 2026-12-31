"""
ONE-TIME evaluation of the frozen v2 match model on matches dated >= 2026-01-01,
paired with the current model on the same matches.

Refuses to run without FROZEN_CONFIG_<fmt>_<gender>_v2.json and a matching
artifact, and refuses a second run.

    python ml/experiments/evaluate_holdout_v2.py --format t20 --gender male

`--dry-run` drops every match from 2026 on, then runs the same code on 2025.
It checks the plumbing only (2025 is in the training data) and writes nothing.
"""

from __future__ import annotations

import argparse
import json
import time

import pandas as pd

from ml.experiments.common import EXP_DIR, HOLDOUT_START, ROOT, git_head
from ml.experiments.evaluate_holdout import evaluate, score
from ml.experiments.match_v2 import paired
from ml.experiments.train_final_v2 import default_out, frozen_path_v2, full_table
from ml.models.match.features import load_inputs
from ml.models.match.predict import load_bundle
from ml.models.match.ratings import load_balls


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="t20")
    ap.add_argument("--gender", default="male")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    bundle = load_bundle(a.format, a.gender, str(default_out(a.format, a.gender)))
    meta = bundle["meta"]
    marker = EXP_DIR / "results" / f"HOLDOUT_EVALUATED_{a.format}_{a.gender}_v2.json"
    if a.dry_run:
        choice = json.loads((EXP_DIR / f"choice_{a.format}_{a.gender}_v2.json").read_text())
        frozen = {"frozen_at": None}
        start = pd.Timestamp("2025-01-01")
    else:
        fp = frozen_path_v2(a.format, a.gender)
        if not fp.exists():
            raise SystemExit(f"refusing: {fp} missing; freeze the configuration first")
        if marker.exists():
            raise SystemExit(f"refusing: holdout already evaluated ({marker}); results are final")
        frozen = json.loads(fp.read_text())
        choice = frozen["chosen"]
        if pd.Timestamp(frozen["training_window"][1]) >= HOLDOUT_START:
            raise SystemExit("refusing: training window overlaps the holdout")
        if meta["dataset_hash"] != frozen["dataset_hash"]:
            raise SystemExit("refusing: artifact and frozen config come from different data")
        start = HOLDOUT_START
    if any(meta[k] != choice[k] for k in ("feature_config", "rating_config")):
        raise SystemExit("refusing: artifact does not match the chosen configuration")

    inp, balls = load_inputs(a.format, a.gender), load_balls(a.format, a.gender, ROOT)
    if a.dry_run:
        keep = set(inp["matches"].loc[inp["matches"]["date"] < HOLDOUT_START, "match_id"])
        inp = {k: v[v["match_id"].isin(keep)].reset_index(drop=True) for k, v in inp.items()}
        balls = balls[balls["match_id"].isin(keep)]
    F, _, _ = full_table(inp, balls, choice, start=str(start.date()))
    H = F[(F["date"] >= start) & F["y"].notna()].reset_index(drop=True)
    current = load_bundle(a.format, a.gender)
    pairs = {}
    for moment in bundle["models"]:
        cur = H[["match_id", "y"]].assign(p=score(H, current, moment))
        new = H[["match_id", "y"]].assign(p=score(H, bundle, moment))
        pairs[moment] = paired(cur, new)
    if a.dry_run:
        print(f"dry run on {len(H)} matches of 2025: scoring path works; no metrics shown")
        return
    out = {
        "format": a.format,
        "gender": a.gender,
        "frozen_at": frozen["frozen_at"],
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_head_at_eval": git_head(),
        "model_version": meta["version"],
        "holdout_period": [str(H["date"].min().date()), str(H["date"].max().date())],
        "n_holdout_labelled": int(len(H)),
        "paired_current_vs_v2": pairs,
        "results": evaluate(H, bundle),
    }
    path = EXP_DIR / "results" / f"holdout_{a.format}_{a.gender}_v2.json"
    path.write_text(json.dumps(out, indent=2))
    marker.write_text(json.dumps({"evaluated_at": out["evaluated_at"], "result_file": path.name}))
    print(json.dumps(pairs, indent=1))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
