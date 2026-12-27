"""POST /simulate — win probability + score distributions for two XIs."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.schemas.models import (
    ScoreDistribution,
    SimulateRequest,
    SimulateResponse,
)
from backend.app.services import match_model
from backend.app.services.match_sim import (
    batting_first_label,
    simulate_fixture,
    toss_to_team1_bats_first,
)
from backend.app.services.selection import (
    build_player_feature_row,
    build_score_distribution,
    side_average,
)
from backend.app.services.sim_setup import (
    build_side,
    card_context,
    require_simulation,
    sim_kwargs,
    unrated_warning,
)

router = APIRouter()


@router.post("", response_model=SimulateResponse)
def simulate(req: SimulateRequest):
    require_simulation(req.format, req.gender)
    ctx = card_context(req.format, req.gender, req.venue, req.toss_decision, req.pitch_condition)

    t1_rows = [build_player_feature_row(p, req.format, req.gender) for p in req.team1]
    t2_rows = [build_player_feature_row(p, req.format, req.gender) for p in req.team2]
    # Each side's cards are built against the other side's average profile
    # (the attack/batting line-up it actually faces).
    side1 = build_side(req.team1, t1_rows, side_average(t2_rows), ctx)
    side2 = build_side(req.team2, t2_rows, side_average(t1_rows), ctx)

    bats_first = toss_to_team1_bats_first(req.toss_decision)
    result = simulate_fixture(
        side1,
        side2,
        n_sims=req.n_sims,
        seed=req.seed,
        team1_bats_first=bats_first,
        **sim_kwargs(req.format),
    )

    model, model_note = match_model.try_predict(
        req.team1,
        req.team2,
        fmt=req.format,
        gender=req.gender,
        venue=req.venue,
        team1_name=req.team1_name,
        team2_name=req.team2_name,
        team1_bats_first=bats_first,
    )
    warnings = [w for w in (unrated_warning(req.team1 + req.team2), model_note) if w]
    return SimulateResponse(
        team1_win_prob=round(result["team1_win_prob"], 4),
        team2_win_prob=round(result["team2_win_prob"], 4),
        tie_prob=round(result["tie_prob"], 4),
        team1_scores=ScoreDistribution(**build_score_distribution(result["team1_scores"])),
        team2_scores=ScoreDistribution(**build_score_distribution(result["team2_scores"])),
        batting_first=batting_first_label(bats_first),
        n_sims=req.n_sims,
        warnings=warnings,
        model=model,
    )
