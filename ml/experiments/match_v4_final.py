"""
v4 = the v2 recipe, unchanged, on the extended data set (ml/experiments/ext_data.py).

    python ml/experiments/match_v4_final.py train --choice ml/experiments/choice_t20_male_v4.json [--freeze]
    python ml/experiments/match_v4_final.py holdout --gender male [--dry-run]

`train` scores nothing and writes data/processed/_experimental/match/t20_<gender>_v4.
`holdout` is ONE-TIME and needs the frozen config. It scores two separate sets:
the original 2026 matches (a THIRD look at them, paired with v2) and the 2026
matches of the added competitions (a FIRST look). `--dry-run` drops everything
from 2026 on and runs the same code on 2025 without printing metrics.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ml.experiments.common import EXP_DIR, HOLDOUT_START, ROOT, git_head
from ml.experiments.evaluate_holdout import evaluate, score
from ml.experiments.ext_data import EXT
from ml.experiments.match_v2 import paired
from ml.experiments.train_final_v2 import default_out, full_table
from ml.models.match.artifact import latest_name_map, save_artifact
from ml.models.match.features import ANTISYMMETRIC, load_inputs
from ml.models.match.model import fit_spec
from ml.models.match.predict import load_bundle
from ml.models.match.ratings import RATING_FEATURES, load_balls, snapshot_to_dict

EXPECTED_N = {"male": 1043, "female": 535}
TABLES = {"matches": "matches", "info": "match_info", "xi": "playing_xi", "innings": "innings",
          "balls": "balls"}  # fmt: skip


def out_dir(gender: str) -> Path:
    return ROOT / "data" / "processed" / "_experimental" / "match" / f"t20_{gender}_v4"


def frozen_path(gender: str) -> Path:
    return EXP_DIR / f"FROZEN_CONFIG_t20_{gender}_v4.json"


def ext_inputs(gender: str, end: pd.Timestamp | None = None) -> tuple[dict, dict]:
    d = EXT / "interim" / "t20" / gender
    t = {k: pd.read_parquet(d / f"{f}.parquet") for k, f in TABLES.items()}
    t["matches"]["date"] = pd.to_datetime(t["matches"]["date"])
    if end is not None:
        t = before(t, end)
    return t, t["info"].set_index("match_id")["ext"].fillna("").to_dict()


def before(t: dict, end: pd.Timestamp) -> dict:
    keep = set(t["matches"].loc[t["matches"]["date"] < end, "match_id"])
    return {k: v[v["match_id"].isin(keep)].reset_index(drop=True) for k, v in t.items()}


def ext_hash(gender: str) -> str:
    import hashlib

    h = hashlib.sha256()
    for f in ("matches", "match_info", "playing_xi"):
        h.update((EXT / "interim" / "t20" / gender / f"{f}.parquet").read_bytes())
    return h.hexdigest()[:16]


def train(choice_file: str, freeze: bool) -> None:
    choice = json.loads((ROOT / choice_file).read_text())
    gender = choice["gender"]
    fp = frozen_path(gender)
    if freeze and fp.exists():
        raise SystemExit(f"refusing: {fp} already exists; a frozen config is final")
    t0 = time.time()
    inp, ext = ext_inputs(gender)
    F, state, fitter = full_table(inp, inp["balls"], choice)
    last = F["date"].max()
    lab = F[F["y"].notna() & (F["date"] < HOLDOUT_START)]
    anti = ANTISYMMETRIC | set(RATING_FEATURES)
    fitted = {m: fit_spec(s, lab, anti) for m, s in choice["models"].items()}
    frozen = {
        "format": "t20",
        "gender": gender,
        "chosen": choice,
        "training_window": [str(lab["date"].min().date()), str(lab["date"].max().date())],
        "n_training_matches": int(len(lab)),
        "n_training_matches_added": int(lab["match_id"].map(ext).ne("").sum()),
        "holdout": f"matches dated >= {HOLDOUT_START.date()}: third look at the original "
        "matches, first look at the added competitions",
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_head": git_head(),
        "dataset_hash": ext_hash(gender),
    }
    meta = {
        "version": f"match-t20-{gender}-v4-{time.strftime('%Y%m%d')}",
        "format": "t20",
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
        "notes": "Probabilities are for the two named XIs; antisymmetric by construction. Not betting advice.",
    }
    xi = (
        inp["xi"]
        .merge(inp["matches"][["match_id", "date"]], on="match_id")
        .sort_values(["date", "xi_slot"], kind="stable")
    )
    save_artifact(
        out_dir(gender),
        fitted,
        choice["models"],
        state,
        int((last - pd.Timestamp("2000-01-01")).days),
        latest_name_map(xi),
        anti,
        meta,
        ratings=snapshot_to_dict(fitter, last + pd.Timedelta(days=1)),
    )
    if freeze:
        fp.write_text(json.dumps(frozen, indent=2))
        print(f"wrote {fp}")
    print(
        f"{len(lab)} training matches ({frozen['n_training_matches_added']} added); "
        f"artifact -> {out_dir(gender)} ({time.time() - t0:.0f}s)"
    )


def holdout(gender: str, dry: bool) -> None:
    marker = EXP_DIR / "results" / f"HOLDOUT_EVALUATED_t20_{gender}_v4.json"
    bundle = load_bundle("t20", gender, str(out_dir(gender)))
    v2 = load_bundle("t20", gender, str(default_out("t20", gender)))
    meta = bundle["meta"]
    if dry:
        choice = json.loads((EXP_DIR / f"choice_t20_{gender}_v4.json").read_text())
        frozen: dict = {"frozen_at": None}
        start, end = pd.Timestamp("2025-01-01"), HOLDOUT_START
    else:
        if not frozen_path(gender).exists():
            raise SystemExit(f"refusing: {frozen_path(gender)} missing; freeze it first")
        if marker.exists():
            raise SystemExit(f"refusing: already evaluated ({marker}); results are final")
        frozen = json.loads(frozen_path(gender).read_text())
        choice = frozen["chosen"]
        if pd.Timestamp(frozen["training_window"][1]) >= HOLDOUT_START:
            raise SystemExit("refusing: training window overlaps the holdout")
        if not meta["dataset_hash"] == frozen["dataset_hash"] == ext_hash(gender):
            raise SystemExit("refusing: artifact, frozen config and data do not match")
        start, end = HOLDOUT_START, None
    for b in (bundle, v2):
        if any(b["meta"][k] != choice[k] for k in ("feature_config", "rating_config")):
            raise SystemExit("refusing: v4 must use the v2 configuration unchanged")

    day = str(start.date())
    inp, ext = ext_inputs(gender, end)
    X, _, _ = full_table(inp, inp["balls"], choice, start=day)
    X = X[(X["date"] >= start) & X["y"].notna()].copy()
    X["ext"] = X["match_id"].map(ext)
    del inp
    old = load_inputs("t20", gender)
    balls = load_balls("t20", gender, ROOT)
    if dry:
        old = before(old, end)
        balls = balls[balls["match_id"].isin(set(old["matches"]["match_id"]))]
    O, _, _ = full_table(old, balls, choice, start=day)  # noqa: N806, E741
    O = O[(O["date"] >= start) & O["y"].notna()].reset_index(drop=True)  # noqa: N806, E741
    same = X[X["ext"] == ""].set_index("match_id").loc[O["match_id"]].reset_index()
    if len(same) != (X["ext"] == "").sum() or not np.array_equal(same["y"], O["y"]):
        raise SystemExit("refusing: the original matches differ between the two data sets")
    if not dry and len(O) != EXPECTED_N[gender]:
        raise SystemExit(f"refusing: {len(O)} original matches, expected {EXPECTED_N[gender]}")
    new = X[X["ext"] != ""].reset_index(drop=True)

    pairs: dict = {}
    for m in bundle["models"]:
        base = O[["match_id", "y"]]
        pairs[m] = {
            "original_v2_vs_v4": paired(
                base.assign(p=score(O, v2, m)), base.assign(p=score(same, bundle, m))
            )
        }
        p4, p2 = score(new, bundle, m), score(new, v2, m)
        for name, k in [("all", np.ones(len(new), bool))] + [
            (c, (new["ext"] == c).to_numpy()) for c in sorted(new["ext"].unique())
        ]:
            if k.sum() < 5:
                continue
            nb = new.loc[k, ["match_id", "y"]]
            # v2 weights with ratings that include the added leagues, against v4
            pairs[m][f"added_{name}_v2weights_vs_v4"] = paired(
                nb.assign(p=p2[k]), nb.assign(p=p4[k])
            )
    if dry:
        print(f"dry run: {len(O)} original and {len(new)} added 2025 matches scored; no metrics")
        return
    out = {
        "gender": gender,
        "note": "third look at the original 2026 matches; first look at the added competitions",
        "frozen_at": frozen["frozen_at"],
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "model_version": meta["version"],
        "n_original": len(O),
        "n_added": len(new),
        "paired": pairs,
        "original_results": evaluate(same, bundle),
        "added_results": evaluate(new, bundle),
    }
    path = EXP_DIR / "results" / f"holdout_t20_{gender}_v4.json"
    path.write_text(json.dumps(out, indent=2))
    marker.write_text(json.dumps({"evaluated_at": out["evaluated_at"], "result_file": path.name}))
    print(json.dumps(pairs, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--choice", required=True)
    t.add_argument("--freeze", action="store_true")
    h = sub.add_parser("holdout")
    h.add_argument("--gender", choices=["male", "female"], default="male")
    h.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.cmd == "train":
        train(a.choice, a.freeze)
    else:
        holdout(a.gender, a.dry_run)


if __name__ == "__main__":
    main()
