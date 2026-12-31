"""
Firm-call cut-offs for the v2 match model: the unchanged rule of
confident_picks.py, applied to v2's rolling-origin validation predictions.

    python ml/experiments/confident_picks_v2.py            # choose (validation only)
    python ml/experiments/confident_picks_v2.py --holdout  # score once on 2026

Writes results/confident_picks_v2.json. The served file is not touched.
"""

from __future__ import annotations

import argparse
import json
import time

from ml.experiments.common import EXP_DIR, FOLDS, HOLDOUT_START, ROOT, pre_holdout
from ml.experiments.confident_picks import at_cutoff, choose
from ml.experiments.evaluate_holdout import score
from ml.experiments.match_v2 import base_features, fold_preds, rating_table
from ml.experiments.train_final_v2 import default_out, full_table
from ml.models.match.features import load_inputs
from ml.models.match.predict import load_bundle
from ml.models.match.ratings import RatingConfig, load_balls

OUT = EXP_DIR / "results" / "confident_picks_v2.json"
GENDERS = ("male", "female")


def run_choose() -> None:
    if OUT.exists():
        raise SystemExit(f"refusing: {OUT} exists; the cut-offs are final")
    doc: dict = {"chosen_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "models": {}}
    for g in GENDERS:
        choice = json.loads((EXP_DIR / f"choice_t20_{g}_v2.json").read_text())
        F = pre_holdout(base_features(g)).merge(
            rating_table("v2", RatingConfig(**choice["rating_config"]), "t20", g), on="match_id"
        )
        F["intl"] = (F["team_type"] == "international").astype(float)
        doc["models"][f"t20_{g}"] = {
            m: choose(fold_preds(spec, F, FOLDS)) for m, spec in choice["models"].items()
        }
    OUT.write_text(json.dumps(doc, indent=2))
    print(json.dumps(doc["models"], indent=1))


def run_holdout() -> None:
    doc = json.loads(OUT.read_text())
    if "holdout_scored_at" in doc:
        raise SystemExit("refusing: holdout already scored; results are final")
    for g in GENDERS:
        bundle = load_bundle("t20", g, str(default_out("t20", g)))
        F, _, _ = full_table(
            load_inputs("t20", g),
            load_balls("t20", g, ROOT),
            bundle["meta"],
            start=str(HOLDOUT_START.date()),
        )
        H = F[(F["date"] >= HOLDOUT_START) & F["y"].notna()].reset_index(drop=True)
        for moment, res in doc["models"][f"t20_{g}"].items():
            if res["cutoff"] is None:
                continue
            p, y = score(H, bundle, moment), H["y"].to_numpy()
            ho = at_cutoff(y, p, res["cutoff"])
            ho["all_matches_accuracy"] = round(float(((p > 0.5) == (y == 1)).mean()), 4)
            ho["n_holdout"] = len(H)
            ho["period"] = [str(H["date"].min().date()), str(H["date"].max().date())]
            res["holdout_2026"] = ho
            print(g, moment, res["cutoff"], ho)
    doc["holdout_scored_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    OUT.write_text(json.dumps(doc, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout", action="store_true")
    run_holdout() if ap.parse_args().holdout else run_choose()
