"""
Fit the v2 match model (current features + opposition-adjusted ratings) on
every labelled match before 2026-01-01 and write an artifact. Scores nothing.

    python ml/experiments/train_final_v2.py --choice ml/experiments/choice_t20_male_v2.json
    python ml/experiments/train_final_v2.py --choice ... --freeze   # also writes the frozen config
    python ml/experiments/train_final_v2.py --choice ... --refresh  # the version to serve

The default output is data/processed/_experimental/match/<fmt>_<gender>_v2;
the served artifact is never touched. The saved player state covers all
available matches; the model weights use matches before 2026 only.

--refresh fits the same frozen choice on every labelled match, 2026 included. That is the
version to serve for matches still to come (refresh_check.py measures what a fresher fit
is worth, on 2023 to 2025). It cannot be scored on 2026, which it has seen: the published
2026 figures belong to the version fitted without --refresh.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ml.experiments.common import EXP_DIR, HOLDOUT_START, ROOT, dataset_hash, git_head
from ml.models.match.artifact import latest_name_map, save_artifact
from ml.models.match.features import (
    ANTISYMMETRIC,
    FeatureConfig,
    build_features,
    build_match_table,
    load_inputs,
)
from ml.models.match.model import fit_spec
from ml.models.match.ratings import (
    RATING_FEATURES,
    RatingConfig,
    build_rating_features,
    load_balls,
    prepare,
    snapshot_to_dict,
)


def frozen_path_v2(fmt: str, gender: str) -> Path:
    return EXP_DIR / f"FROZEN_CONFIG_{fmt}_{gender}_v2.json"


def default_out(fmt: str, gender: str) -> Path:
    return ROOT / "data" / "processed" / "_experimental" / "match" / f"{fmt}_{gender}_v2"


def full_table(inp: dict, balls: pd.DataFrame, choice: dict, start: str = "2008-01-01"):
    """All model features for every match from `start`, plus the online state and
    the rating fitter positioned after the last match."""
    F, state = build_features(inp, FeatureConfig(**choice["feature_config"]), return_state=True)
    P = prepare(inp, balls, build_match_table(inp))
    R, fitter = build_rating_features(P, RatingConfig(**choice["rating_config"]), start)
    F = F.merge(R, on="match_id", how="inner")
    F["intl"] = (F["team_type"] == "international").astype(float)
    return F, state, fitter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--choice", required=True)
    ap.add_argument("--out")
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    if a.refresh and a.freeze:
        raise SystemExit("--refresh reuses a frozen choice; it cannot freeze one")
    choice = json.loads((ROOT / a.choice).read_text())
    fmt, gender = choice["format"], choice["gender"]
    fp = frozen_path_v2(fmt, gender)
    if a.freeze and fp.exists():
        raise SystemExit(f"refusing: {fp} already exists; a frozen config is final")
    t0 = time.time()
    inp = load_inputs(fmt, gender)
    F, state, fitter = full_table(inp, load_balls(fmt, gender, ROOT), choice)
    last = F["date"].max()
    lab = F[F["y"].notna() & (a.refresh | (F["date"] < HOLDOUT_START))]
    anti = ANTISYMMETRIC | set(RATING_FEATURES)
    fitted = {m: fit_spec(s, lab, anti) for m, s in choice["models"].items()}
    frozen = {
        "format": fmt,
        "gender": gender,
        "chosen": choice,
        "training_window": [str(lab["date"].min().date()), str(lab["date"].max().date())],
        "n_training_matches": int(len(lab)),
        "holdout": f"matches dated >= {HOLDOUT_START.date()} (not used for any choice)",
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_head": git_head(),
        "dataset_hash": dataset_hash(fmt, gender),
    }
    meta = {
        "version": f"match-{fmt}-{gender}-v2{'r' if a.refresh else ''}-{time.strftime('%Y%m%d')}",
        "format": fmt,
        "gender": gender,
        "created_at": frozen["frozen_at"],
        "training_window": frozen["training_window"],
        "n_training_matches": frozen["n_training_matches"],
        "feature_config": choice["feature_config"],
        "rating_config": choice["rating_config"],
        "features": {m: s["club"]["features"] for m, s in choice["models"].items()},
        "validation_metrics": choice.get("validation_metrics"),
        "state_data_through": str(last.date()),
        "git_head": frozen["git_head"],
        "dataset_hash": frozen["dataset_hash"],
        "refreshed": a.refresh,
        "notes": "Probabilities are for the two named XIs; antisymmetric by construction. Not betting advice.",
    }
    xi = (
        inp["xi"]
        .merge(inp["matches"][["match_id", "date"]], on="match_id")
        .sort_values(["date", "xi_slot"])
    )
    default = default_out(fmt, gender)
    out = Path(a.out) if a.out else default.with_name(default.name + ("r" if a.refresh else ""))
    save_artifact(
        out,
        fitted,
        choice["models"],
        state,
        int((last - pd.Timestamp("2000-01-01")).days),
        latest_name_map(xi),
        anti,
        meta,
        ratings=snapshot_to_dict(fitter, last + pd.Timedelta(days=1)),
    )
    for m, fs in fitted.items():
        for seg, mem in zip(("international", "club"), fs.members, strict=True):
            assert np.all(np.isfinite(mem.model.coef_))
            print(f"{m}/{seg}: calibration slope {mem.platt:.3f}")
    if a.freeze:
        fp.write_text(json.dumps(frozen, indent=2))
        print(f"wrote {fp}")
    print(f"artifact -> {out} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
