"""POST /predict — calibrated match-outcome probability for two XIs.

Unlike /simulate this needs no ball model, so it also serves the formats
where only the match model is trained (women's T20, ODI). It returns no score
distribution.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas.models import MatchModelPrediction, PredictRequest
from backend.app.services import match_model
from backend.app.services.match_sim import toss_to_team1_bats_first
from ml.models.match.predict import ModelUnavailableError

router = APIRouter()


@router.post("", response_model=MatchModelPrediction)
def predict(req: PredictRequest):
    try:
        return match_model.predict(
            req.team1,
            req.team2,
            fmt=req.format,
            gender=req.gender,
            venue=req.venue,
            team1_name=req.team1_name,
            team2_name=req.team2_name,
            team1_bats_first=toss_to_team1_bats_first(req.toss_decision),
        )
    except ModelUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"No calibrated match model for {req.format.upper()} {req.gender}.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
