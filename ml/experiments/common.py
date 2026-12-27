"""Shared helpers for the match-outcome experiments (protocol + registry)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ml.evaluate.metrics import accuracy, brier, log_loss

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = ROOT / "ml" / "experiments"
REGISTRY = EXP_DIR / "registry.jsonl"
CACHE = EXP_DIR / "cache"

HOLDOUT_START = pd.Timestamp("2026-01-01")
FOLDS = (2023, 2024, 2025)


def git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def dataset_hash(fmt: str, gender: str) -> str:
    base = ROOT / "data" / "interim" / fmt / gender
    h = hashlib.sha256()
    for name in ("matches", "match_info", "playing_xi"):
        df = pd.read_parquet(base / f"{name}.parquet")
        h.update(pd.util.hash_pandas_object(df, index=False).values.tobytes())
    return h.hexdigest()[:16]


def pre_holdout(F: pd.DataFrame) -> pd.DataFrame:
    """The ONLY view of the data experiments may evaluate on."""
    out = F[F["date"] < HOLDOUT_START]
    assert out["date"].max() < HOLDOUT_START
    return out


def fold_split(F: pd.DataFrame, year: int, train_start: int | None = None):
    F = pre_holdout(F)
    lab = F[F["y"].notna()]
    tr = lab[lab["date"] < pd.Timestamp(f"{year}-01-01")]
    if train_start:
        tr = tr[tr["date"] >= pd.Timestamp(f"{train_start}-01-01")]
    va = lab[lab["date"].dt.year == year]
    return tr, va


def fold_metrics(y, p) -> dict:
    return {
        "n": int(len(y)),
        "accuracy": round(accuracy(y, p), 4),
        "log_loss": round(log_loss(y, p), 5),
        "brier": round(brier(y, p), 5),
    }


def summarise(per_fold: dict) -> dict:
    keys = ("accuracy", "log_loss", "brier")
    return {f"mean_{k}": round(float(np.mean([v[k] for v in per_fold.values()])), 5) for k in keys}


def record(entry: dict) -> None:
    entry = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}
    with REGISTRY.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")
