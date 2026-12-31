"""
Match model v2 experiments: opposition-adjusted ratings on top of the current
features. Choices use validation folds 2023-2025; folds 2020-2022 are a
confirmation set. Matches dated >= 2026-01-01 are dropped when the inputs are
loaded, so nothing here can see the holdout.

    python ml/experiments/match_v2.py --gender male
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

from ml.evaluate.metrics import reliability
from ml.experiments.common import (
    CACHE,
    EXP_DIR,
    HOLDOUT_START,
    ROOT,
    fold_metrics,
    fold_split,
    pre_holdout,
    record,
)
from ml.models.match.features import (
    ANTISYMMETRIC,
    FeatureConfig,
    build_features,
    build_match_table,
    load_inputs,
)
from ml.models.match.model import fit_spec
from ml.models.match.ratings import RatingConfig, build_rating_features, load_balls, prepare

VAL, CONF = (2023, 2024, 2025), (2020, 2021, 2022)


def load_pre_holdout(fmt="t20", gender="male"):
    inp = load_inputs(fmt, gender)
    keep = set(inp["matches"].loc[inp["matches"]["date"] < HOLDOUT_START, "match_id"])
    inp = {k: v[v["match_id"].isin(keep)].reset_index(drop=True) for k, v in inp.items()}
    balls = load_balls(fmt, gender, ROOT)
    return inp, balls[balls["match_id"].isin(keep)]


def rating_table(name: str, cfg: RatingConfig, fmt="t20", gender="male", P=None) -> pd.DataFrame:
    path = CACHE / f"ratings_{fmt}_{gender}_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    if P is None:
        inp, balls = load_pre_holdout(fmt, gender)
        P = prepare(inp, balls, build_match_table(inp))
    t0 = time.time()
    R, _ = build_rating_features(P, cfg)
    R.to_parquet(path, index=False)
    print(f"{name}: built in {time.time() - t0:.0f}s", flush=True)
    return R


def current_spec(gender="male", moment="pre_toss") -> dict:
    return json.loads((EXP_DIR / f"choice_t20_{gender}.json").read_text())["models"][moment]


def fold_preds(spec: dict, F: pd.DataFrame, years) -> pd.DataFrame:
    out = []
    for yr in years:
        tr, va = fold_split(F, yr, spec.get("train_start"))
        p = fit_spec(spec, tr, ANTISYMMETRIC).predict_proba(va)
        out.append(va[["match_id", "date", "team_type", "y"]].assign(p=p, fold=yr))
    return pd.concat(out, ignore_index=True)


def per_fold(preds: pd.DataFrame) -> dict:
    return {
        str(k): fold_metrics(g["y"].to_numpy(), g["p"].to_numpy()) for k, g in preds.groupby("fold")
    }


def paired(a: pd.DataFrame, b: pd.DataFrame, n_boot=4000, seed=20260101) -> dict:
    """b minus a (negative log loss = b better), paired bootstrap over matches."""
    m = a.merge(b[["match_id", "p"]], on="match_id", suffixes=("_a", "_b"))
    assert len(m) == len(a) == len(b)
    y = m["y"].to_numpy()

    def ll(p):
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return -(y * np.log(p) + (1 - y) * np.log(1 - p))

    pa, pb = m["p_a"].to_numpy(), m["p_b"].to_numpy()
    dl = ll(pb) - ll(pa)
    da = ((pb > 0.5) == y).astype(float) - ((pa > 0.5) == y).astype(float)
    ix = np.random.default_rng(seed).integers(0, len(y), (n_boot, len(y)))
    q = lambda v: [round(float(x), 5) for x in np.percentile(v[ix].mean(1), [2.5, 97.5])]  # noqa: E731
    return {
        "n": len(y),
        "ll_a": round(float(ll(pa).mean()), 5),
        "ll_b": round(float(ll(pb).mean()), 5),
        "d_ll": round(float(dl.mean()), 5),
        "d_ll_ci": q(dl),
        "acc_a": round(float(((pa > 0.5) == y).mean()), 4),
        "acc_b": round(float(((pb > 0.5) == y).mean()), 4),
        "d_acc": round(float(da.mean()), 4),
        "d_acc_ci": q(da),
    }


def report(gender: str) -> dict:
    """Current v candidate, both moments, on validation and confirmation folds."""
    choice = json.loads((EXP_DIR / f"choice_t20_{gender}_v2.json").read_text())
    B = pre_holdout(base_features(gender))
    R = rating_table("v2", RatingConfig(**choice["rating_config"]), "t20", gender)
    F = B.merge(R, on="match_id", how="inner")
    F["intl"] = (F["team_type"] == "international").astype(float)
    res: dict = {}
    for moment, spec in choice["models"].items():
        for label, years in (("validation_2023_2025", VAL), ("confirmation_2020_2022", CONF)):
            a = fold_preds(current_spec(gender, moment), B, years)
            b = fold_preds(spec, F, years)
            seg = {
                t: paired(a[a["team_type"] == t], b[b["team_type"] == t])
                for t in ("international", "club")
                if (a["team_type"] == t).any()
            }
            r: dict = {
                "current": per_fold(a),
                "candidate": per_fold(b),
                "paired": paired(a, b),
                "by_type": seg,
                "ece_current": round(reliability(a["y"].to_numpy(), a["p"].to_numpy())[0], 4),
                "ece_candidate": round(reliability(b["y"].to_numpy(), b["p"].to_numpy())[0], 4),
            }
            res.setdefault(moment, {})[label] = r
            record(
                {
                    "id": f"{gender}/v2/final/{moment}/{label}",
                    "dataset_hash": "rows before 2026-01-01 only",
                    "model": "segmented logit",
                    "spec": spec,
                    "rating_config": choice["rating_config"],
                    "per_fold": r["candidate"],
                    "mean_accuracy": r["paired"]["acc_b"],
                    "mean_log_loss": r["paired"]["ll_b"],
                    "paired_vs_current": r["paired"],
                    "observations": "mean_* are pooled over folds",
                }
            )
    out = EXP_DIR / "results" / f"match_v2_t20_{gender}.json"
    out.write_text(json.dumps(res, indent=2))
    return res


def base_features(gender: str) -> pd.DataFrame:
    """The current model's own feature table (its frozen feature config)."""
    path = CACHE / f"features_t20_{gender}_v2base.parquet"
    if not path.exists():
        cfg = json.loads((EXP_DIR / f"choice_t20_{gender}.json").read_text())["feature_config"]
        inp, _ = load_pre_holdout("t20", gender)
        build_features(inp, FeatureConfig(**cfg)).to_parquet(path, index=False)
    return pd.read_parquet(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gender", default="male")
    print(json.dumps(report(ap.parse_args().gender), indent=1))
