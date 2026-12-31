"""GET /results — evaluation artifacts and backtest metrics."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Query

from backend.app.schemas.models import BacktestMetrics
from backend.app.services import artifacts

router = APIRouter()

ROOT = Path(__file__).resolve().parents[3]
METRICS_DIR = ROOT / "data" / "processed" / "metrics"


_GENDER_PATTERN = "^(male|female)$"


def _read_json(path: Path) -> dict | None:
    def load(p: Path) -> dict:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("metrics file is not an object")
        return data

    if not path.exists():
        return None
    return artifacts.cached_file(("metrics", str(path)), path, load, "Model metrics")


def _read_scoped(name: str, fmt: str, gender: str) -> dict | None:
    """Read data/processed/metrics/{name}_{fmt}_{gender}.json.

    The unqualified {name}.json ("last run" copy every training script also
    writes) is only used when it declares the same format and gender.
    Previously it was used unconditionally as a fallback, so e.g.
    /results/ball?format=odi and /results/all?gender=female served the
    T20 men's metrics labelled as ODI / women's.
    """
    data = _read_json(METRICS_DIR / f"{name}_{fmt}_{gender}.json")
    if data is not None:
        return data
    data = _read_json(METRICS_DIR / f"{name}.json")
    if data is not None and data.get("format") == fmt and data.get("gender") == gender:
        return data
    return None


def _serving(fmt: str, gender: str, scored_version: str | None) -> dict:
    """The served match model's version and last training match, when it is a refit of the
    scored one on newer matches (ml/experiments/train_final_v2.py --refresh)."""
    meta = _read_json(METRICS_DIR.parent / "models" / "match" / f"{fmt}_{gender}" / "metadata.json")
    if not meta or not meta.get("refreshed") or meta.get("version") == scored_version:
        return {}
    return {
        "serving_version": meta.get("version"),
        "serving_trained_through": (meta.get("training_window") or [None, None])[1],
    }


@router.get("", response_model=BacktestMetrics)
def get_backtest_results(
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
):
    data = _read_scoped("backtest", format, gender)
    if data is None:
        return BacktestMetrics(format=format, test_matches=0)
    known = {k: v for k, v in data.items() if k in BacktestMetrics.model_fields}
    known.setdefault("format", format)
    known.setdefault("test_matches", 0)
    known.update(_serving(format, gender, known.get("model_version")))
    return BacktestMetrics(**known)


@router.get("/ability")
def get_ability_metrics(
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
):
    data = _read_scoped("ability", format, gender)
    if data is None:
        return {"error": "No ability metrics available. Run the training pipeline first."}
    return data


@router.get("/ball")
def get_ball_metrics(
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
):
    data = _read_scoped("ball", format, gender)
    if data is None:
        return {"error": "No ball model metrics available. Run the training pipeline first."}
    return data


@router.get("/policies")
def get_policy_metrics(
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
):
    data = _read_scoped("policies", format, gender)
    if data is None:
        return {"error": "No policy metrics available. Run the training pipeline first."}
    return data


@router.get("/all")
def get_all_metrics(
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
):
    results = {}
    for name in ("ability", "ball", "backtest", "policies"):
        data = _read_scoped(name, format, gender)
        if data is not None:
            results[name] = data
    return results
