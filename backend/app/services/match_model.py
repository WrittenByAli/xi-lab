"""Calibrated match-outcome model (ml/models/match) for the API.

The Monte Carlo simulator is kept for score distributions. Its win
probability scored 54.0% accuracy on 300 held-out 2024-25 matches, while this
model scored 61.9% on the frozen 2026 holdout (docs/MODEL_EVALUATION.md), so
the headline win probability comes from here whenever a model exists.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from backend.app.schemas.models import ConfidentPick, MatchModelPrediction
from ml.models.match.predict import ModelUnavailableError, predict_match

log = logging.getLogger("xilab.match_model")


def _ids(players: Sequence) -> list[str]:
    return [p.player_id for p in players]


def _toss_args(team1_bats_first: bool | None) -> dict:
    """The API's toss_decision says who bats first from team1's side. The
    model only uses the batting-first indicator (toss winner adds nothing:
    docs/MODEL_EVALUATION.md, ablation), so "team1 bats first" is passed
    as toss_winner=team1 + bat and "team2 bats first" as team1 + field."""
    if team1_bats_first is None:
        return {}
    return {"toss_winner": "team1", "toss_decision": "bat" if team1_bats_first else "field"}


def predict(
    team1: Sequence,
    team2: Sequence,
    *,
    fmt: str,
    gender: str,
    venue: str | None,
    team1_name: str | None,
    team2_name: str | None,
    team1_bats_first: bool | None,
) -> MatchModelPrediction:
    """Raises ModelUnavailableError when no model exists for fmt/gender and
    ValueError for input the model cannot score (for example two identical team names)."""
    out = predict_match(
        _ids(team1),
        _ids(team2),
        venue,
        fmt,
        gender,
        team1_name=team1_name,
        team2_name=team2_name,
        **_toss_args(team1_bats_first),
    )
    return MatchModelPrediction(
        team1_win_prob=round(out["team1_win_prob"], 4),
        team2_win_prob=round(1.0 - round(out["team1_win_prob"], 4), 4),
        moment=out["moment"],
        model_version=out["model_version"],
        data_through=out.get("data_through"),
        n_unknown_players=out["n_unknown_players"],
        warnings=out["warnings"],
        confident_pick=ConfidentPick(**out["confident_pick"])
        if out.get("confident_pick")
        else None,
    )


def try_predict(
    team1: Sequence, team2: Sequence, **kw
) -> tuple[MatchModelPrediction | None, str | None]:
    """Like predict(), but returns (None, reason) instead of raising, for
    endpoints where the calibrated model is an addition, not a requirement."""
    try:
        return predict(team1, team2, **kw), None
    except ModelUnavailableError as exc:
        log.warning("match model unavailable: %s", exc)
        return None, "No calibrated match model for this format; win probability is simulated only."
    except ValueError as exc:
        return None, f"Calibrated match model skipped: {exc}"
