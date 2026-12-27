"""POST /compare — paired delta-WP between two XI variants vs same opponent."""

from __future__ import annotations

import numpy as np
from fastapi import APIRouter

from backend.app.schemas.models import CompareRequest, CompareResponse
from backend.app.services import match_model
from backend.app.services.match_sim import (
    batting_first_label,
    simulate_fixture,
    toss_to_team1_bats_first,
)
from backend.app.services.selection import build_player_feature_row, side_average
from backend.app.services.sim_setup import (
    build_side,
    card_context,
    require_simulation,
    sim_kwargs,
    unrated_warning,
)

router = APIRouter()

_SEED = 42


@router.post("", response_model=CompareResponse)
def compare(req: CompareRequest):
    require_simulation(req.format, req.gender)
    n = req.n_sims
    ctx = card_context(req.format, req.gender, req.venue, req.toss_decision, req.pitch_condition)
    kw = sim_kwargs(req.format)
    bats_first = toss_to_team1_bats_first(req.toss_decision)

    opp_rows = [build_player_feature_row(p, req.format, req.gender) for p in req.opponent]
    a_rows = [build_player_feature_row(p, req.format, req.gender) for p in req.team1_a]
    b_rows = [build_player_feature_row(p, req.format, req.gender) for p in req.team1_b]
    opp_avg = side_average(opp_rows)

    side_a = build_side(req.team1_a, a_rows, opp_avg, ctx)
    side_b = build_side(req.team1_b, b_rows, opp_avg, ctx)
    opp_vs_a = build_side(req.opponent, opp_rows, side_average(a_rows), ctx)
    opp_vs_b = build_side(req.opponent, opp_rows, side_average(b_rows), ctx)

    # Both variants play full matches against the same opponent on the same
    # seed (common random numbers), so the per-simulation difference is a
    # paired estimate. Each variant now bowls with its own attack (the
    # engine's simulate_match used to make the opponent chase against its
    # own bowlers, so the variants' bowling never mattered), and with the
    # toss undecided both batting orders are simulated.
    res_a = simulate_fixture(
        side_a, opp_vs_a, n_sims=n, seed=_SEED, team1_bats_first=bats_first, **kw
    )
    res_b = simulate_fixture(
        side_b, opp_vs_b, n_sims=n, seed=_SEED, team1_bats_first=bats_first, **kw
    )

    # Points per simulation: win 1, tie 0.5, loss 0 — the same scale as
    # team_a_wp/team_b_wp, so delta_wp == team_a_wp - team_b_wp exactly
    # (previously ties counted as losses in the delta but 0.5 in the WPs).
    diff = res_a["team1_points"] - res_b["team1_points"]
    delta = float(diff.mean())
    se = float(diff.std(ddof=1) / np.sqrt(len(diff))) if len(diff) > 1 else 0.0

    model_kw = dict(
        fmt=req.format,
        gender=req.gender,
        venue=req.venue,
        team1_name=req.team1_name,
        team2_name=req.opponent_name,
        team1_bats_first=bats_first,
    )
    model_a, note_a = match_model.try_predict(req.team1_a, req.opponent, **model_kw)
    model_b, note_b = match_model.try_predict(req.team1_b, req.opponent, **model_kw)
    model_delta = (
        round(model_a.team1_win_prob - model_b.team1_win_prob, 4) if model_a and model_b else None
    )
    warnings = [
        w
        for w in (unrated_warning(req.team1_a + req.team1_b + req.opponent), note_a or note_b)
        if w
    ]
    return CompareResponse(
        delta_wp=round(delta, 4),
        ci_lower=round(delta - 1.96 * se, 4),
        ci_upper=round(delta + 1.96 * se, 4),
        team_a_wp=round(float(res_a["team1_points"].mean()), 4),
        team_b_wp=round(float(res_b["team1_points"].mean()), 4),
        batting_first=batting_first_label(bats_first),
        n_sims=n,
        warnings=warnings,
        model_team_a=model_a,
        model_team_b=model_b,
        model_delta_wp=model_delta,
    )
