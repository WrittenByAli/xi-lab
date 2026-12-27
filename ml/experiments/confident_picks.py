"""
Choose the "confident pick" cut-off for each served match model, on
validation data only, then score it once on the 2026 holdout.

A confident pick is a match where the calibrated model's larger win
probability, max(p, 1 - p), is at least the cut-off. Below it the app says
"too close to call" instead of naming a winner.

Selection rule, fixed before any holdout scoring and applied to every
format/gender and prediction moment alike:

    the lowest cut-off on a 0.01 grid (0.55 - 0.95) at which the most recent
    validation year (2025) has at least MIN_N confident picks and the lower
    end of the 95% Wilson interval of their accuracy is at least TARGET.

The most recent year is used because accuracy at a given cut-off fell in
each validation year (2023 > 2024 > 2025), so the oldest years flatter the
rule. Requiring the lower bound, not the point estimate, to reach TARGET is
the margin for that drift. If no cut-off qualifies, the format gets none
and the app never names a confident winner for it.

    python ml/experiments/confident_picks.py              # choose (validation)
    python ml/experiments/confident_picks.py --holdout    # score once on 2026

Writes ml/models/match/confident_picks.json, which the API reads.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from typing import Any

import numpy as np
import pandas as pd

from ml.experiments.common import EXP_DIR, FOLDS, HOLDOUT_START, ROOT, fold_split, git_head
from ml.models.match.features import ANTISYMMETRIC, FeatureConfig, build_features, load_inputs
from ml.models.match.model import fit_spec

TARGET = 0.80
MIN_N = 30
GRID = [float(round(x, 2)) for x in np.arange(0.55, 0.951, 0.01)]
COMBOS = [("t20", "male"), ("t20", "female"), ("odi", "male"), ("odi", "female")]
OUT = ROOT / "ml" / "models" / "match" / "confident_picks.json"
MARKER = EXP_DIR / "results" / "CONFIDENT_PICKS_HOLDOUT_EVALUATED.json"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def at_cutoff(y: np.ndarray, p: np.ndarray, t: float) -> dict:
    conf = np.maximum(p, 1 - p)
    m = conf >= t
    n = int(m.sum())
    k = int(((p[m] > 0.5) == (y[m] == 1)).sum())
    lo, hi = wilson(k, n)
    return {
        "n": n,
        "coverage": round(float(m.mean()), 4) if len(m) else 0.0,
        "accuracy": round(k / n, 4) if n else None,
        "accuracy_ci95": [round(lo, 4), round(hi, 4)],
    }


def validation_preds(fmt: str, gender: str) -> tuple[dict, dict[str, pd.DataFrame]]:
    choice = json.loads((EXP_DIR / f"choice_{fmt}_{gender}.json").read_text())
    F = build_features(load_inputs(fmt, gender), FeatureConfig(**choice["feature_config"]))
    out = {}
    for moment, spec in choice["models"].items():
        parts = []
        for year in FOLDS:
            tr, va = fold_split(F, year)
            if len(va) < 10 or len(tr) < 50:
                continue
            p = fit_spec(spec, tr, ANTISYMMETRIC).predict_proba(va)
            parts.append(pd.DataFrame({"y": va["y"].to_numpy(), "p": p, "fold": year}))
        out[moment] = pd.concat(parts, ignore_index=True)
    return choice, out


def choose(V: pd.DataFrame) -> dict:
    latest = max(FOLDS)
    L = V[V["fold"] == latest]
    chosen = None
    for t in GRID:
        r = at_cutoff(L["y"].to_numpy(), L["p"].to_numpy(), t)
        if r["n"] >= MIN_N and r["accuracy_ci95"][0] >= TARGET:
            chosen = t
            break
    res: dict = {"cutoff": chosen}
    if chosen is not None:
        res["validation"] = {
            "pooled": at_cutoff(V["y"].to_numpy(), V["p"].to_numpy(), chosen),
            "by_year": {
                str(f): at_cutoff(
                    V.loc[V["fold"] == f, "y"].to_numpy(),
                    V.loc[V["fold"] == f, "p"].to_numpy(),
                    chosen,
                )
                for f in FOLDS
                if (V["fold"] == f).any()
            },
        }
    else:
        res["validation"] = {
            "note": f"no cut-off reached a {TARGET:.0%} lower bound in {latest}",
            "n_latest_year": int(len(L)),
        }
    return res


def run_choose() -> None:
    if MARKER.exists():
        raise SystemExit(f"refusing: holdout already scored ({MARKER}); cut-offs are final")
    doc: dict[str, Any] = {
        "rule": (
            f"lowest cut-off on a 0.01 grid where the {max(FOLDS)} validation year has "
            f">= {MIN_N} confident picks and the 95% Wilson lower bound of their "
            f"accuracy is >= {TARGET:.2f}"
        ),
        "confidence": "max(p, 1 - p) of the calibrated match model",
        "chosen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_head_at_choice": git_head(),
        "models": {},
    }
    for fmt, gender in COMBOS:
        _, preds = validation_preds(fmt, gender)
        entry = {}
        for moment, V in preds.items():
            entry[moment] = choose(V)
            acc = ((V["p"] > 0.5) == (V["y"] == 1)).mean()
            print(fmt, gender, moment, f"val acc {acc:.4f}", entry[moment], flush=True)
        doc["models"][f"{fmt}_{gender}"] = entry
    OUT.write_text(json.dumps(doc, indent=2))
    print("wrote", OUT.relative_to(ROOT))


def run_holdout() -> None:
    from ml.experiments.evaluate_holdout import score
    from ml.models.match.predict import load_bundle

    if MARKER.exists():
        raise SystemExit(f"refusing: holdout already scored ({MARKER}); results are final")
    doc = json.loads(OUT.read_text())
    summary = {}
    for key, entry in doc["models"].items():
        fmt, gender = key.split("_")
        load_bundle.cache_clear()
        bundle = load_bundle(fmt, gender)
        meta = bundle["meta"]
        if pd.Timestamp(meta["training_window"][1]) >= HOLDOUT_START:
            raise SystemExit(f"refusing: {key} weights were trained on holdout matches")
        F = build_features(load_inputs(fmt, gender), FeatureConfig(**meta["feature_config"]))
        H = F[(F["date"] >= HOLDOUT_START) & F["y"].notna()].reset_index(drop=True)
        for moment, res in entry.items():
            if res["cutoff"] is None or moment not in bundle["models"]:
                continue
            p = score(H, bundle, moment)
            y = H["y"].to_numpy()
            ho = at_cutoff(y, p, res["cutoff"])
            ho["all_matches_accuracy"] = round(float(((p > 0.5) == (y == 1)).mean()), 4)
            ho["n_holdout"] = int(len(H))
            ho["period"] = [str(H["date"].min().date()), str(H["date"].max().date())]
            res["holdout_2026"] = ho
            summary[f"{key}/{moment}"] = ho
            print(key, moment, res["cutoff"], ho, flush=True)
    doc["holdout_scored_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    OUT.write_text(json.dumps(doc, indent=2))
    MARKER.write_text(
        json.dumps(
            {"scored_at": doc["holdout_scored_at"], "git_head": git_head(), "summary": summary},
            indent=2,
        )
    )
    print("wrote", OUT.relative_to(ROOT), "and", MARKER.relative_to(ROOT))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout", action="store_true", help="score the chosen cut-offs once")
    a = ap.parse_args()
    run_holdout() if a.holdout else run_choose()


if __name__ == "__main__":
    main()
