"""GET /live — prediction log with results."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, Query
from pydantic import ValidationError

from backend.app.schemas.models import PredictionRecord
from backend.app.services import artifacts

router = APIRouter()
log = logging.getLogger("xilab.live")

ROOT = Path(__file__).resolve().parents[3]
PREDICTIONS_DIR = ROOT / "data" / "processed" / "predictions"


def _load_records(fmt: str) -> list[dict]:
    """Valid prediction records for `fmt`, newest first.

    A missing file means "no predictions yet" ([]). A corrupt file raises
    ArtifactUnavailableError (503); individual malformed records are skipped and
    logged rather than failing response validation with a 500.
    """
    pred_file = PREDICTIONS_DIR / f"{fmt}_predictions.json"
    if not pred_file.exists():
        return []

    def load(p: Path) -> list[dict]:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("predictions file is not a list")
        good = []
        for rec in raw:
            try:
                good.append(PredictionRecord(**rec).model_dump())
            except (TypeError, ValidationError):
                log.warning("skipping malformed prediction record", extra={"format": fmt})
        good.sort(key=lambda r: r.get("date", ""), reverse=True)
        return good

    return artifacts.cached_file(("predictions", fmt), pred_file, load, "Prediction log")


@router.get("", response_model=list[PredictionRecord])
def list_predictions(
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    limit: int = Query(50, ge=1, le=500),
):
    return _load_records(format)[:limit]


@router.get("/stats")
def prediction_stats(format: str = Query("t20", pattern="^(t20|odi|test)$")):
    records = _load_records(format)
    if not records:
        return {"total": 0, "resolved": 0, "correct": 0, "accuracy": None}

    resolved = [r for r in records if r.get("correct") is not None]
    correct = sum(1 for r in resolved if r["correct"])

    return {
        "total": len(records),
        "resolved": len(resolved),
        "correct": correct,
        "accuracy": round(correct / len(resolved), 4) if resolved else None,
    }
