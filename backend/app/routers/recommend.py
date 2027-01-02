"""POST /recommend — best XI from a squad.

The XI maximises a team objective in runs (ml/optimize/selector.py). Player values
and usage come from this server's own data, looked up by player_id; a player it has
no record of is judged on the role and ratings in the request.

When `opponent_team` is given, bench swaps are then tried by simulating them against
that opponent's current squad (venue/toss/pitch aware) — otherwise the objective
alone decides, so the endpoint still works with no match context.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app import config
from backend.app.routers.teams import get_squad
from backend.app.schemas.models import (
    NearMiss,
    PlayerIn,
    PlayerSummary,
    RecommendRequest,
    RecommendResponse,
)
from backend.app.services.artifacts import ArtifactUnavailableError
from backend.app.services.selection import (
    build_player_feature_row,
    enrich_with_snapshot,
    format_config,
    selection_fields,
    side_average,
)
from backend.app.services.sim_setup import (
    build_opponent_evaluate_fn,
    card_context,
    pick_attack,
    require_simulation,
    unrated_warning,
)
from ml.optimize.selector import (
    PARAMS,
    InfeasibleSelectionError,
    PlayerOption,
    select_xi,
    suggest_batting_order,
)
from ml.simulate.cards import build_cards

router = APIRouter()

# The winning XI's reported win_prob is re-estimated once with this many
# simulations (at most), instead of reporting the capped search estimate.
_FINAL_EVAL_SIMS = 5000


class _Search:
    """The RECOMMEND_* settings. Defaults are the full search."""

    candidates: int | None = None  # None: params.yaml's optimizer.n_trials
    swap_matrix = True


search = _Search()


def configure(settings: config.Settings) -> None:
    """Apply the RECOMMEND_* settings (called once from main.py)."""
    search.candidates = settings.recommend_candidates or None
    search.swap_matrix = settings.recommend_swap_matrix


def squad_options(players: list[PlayerIn], fields: dict[str, dict]) -> list[PlayerOption]:
    """The players as the optimiser sees them: what the request says, and this server's
    own record of them (selection_fields)."""
    return [
        PlayerOption(
            player_id=p.player_id,
            name=p.name,
            role=p.role,
            bat_rating=p.bat_rating,
            bowl_rating=p.bowl_rating,
            is_keeper=p.is_keeper,
            is_overseas=p.is_overseas,
            bat_hand=p.bat_hand,
            bowl_type=p.bowl_type,
            **fields.get(p.player_id, {}),
        )
        for p in players
    ]


def simulated_attack(
    *, fmt: str, gender: str, opponent_ids: list[str], squad_rows: list[dict], venue, toss, pitch
):
    """attack(xi) -> ids of the bowlers the simulator bowls with for that XI, so the
    bowling plan shown is the one that was simulated."""
    ctx = card_context(fmt, gender, venue, toss, pitch)
    opp_avg = side_average([enrich_with_snapshot({}, pid, fmt, gender) for pid in opponent_ids])
    rows = {row["player_id"]: row for row in squad_rows}

    def attack(xi: list[PlayerOption]) -> list[str]:
        cards = [build_cards(rows[p.player_id], opp_avg, ctx)[1] for p in xi]
        return [c.player_id for c in pick_attack(cards, xi)]

    return attack


def _build_opponent_evaluate_fn(req: RecommendRequest, opponent_team: str, squad_rows: list[dict]):
    """evaluate_fn for `opponent_team`'s current XI, or (None, reason) when
    the opponent can't be used — an optional feature degrades with a
    warning, it doesn't 500."""
    try:
        require_simulation(req.format, req.gender)
    except ArtifactUnavailableError as exc:
        return None, f"Opponent ignored: {exc.public_message}"
    try:
        opp_squad = get_squad(
            team=opponent_team,
            format=req.format,
            gender=req.gender,
            months=req.opponent_months,
        )
    except HTTPException:
        return None, (
            f"Opponent '{opponent_team}' has no recent {req.gender} {req.format.upper()} "
            "line-ups, so the XI was ranked on ratings alone."
        )

    opp_players = opp_squad["players"][:11]
    if len(opp_players) < 11:
        return None, (
            f"Opponent '{opponent_team}' has fewer than 11 recent players, so the XI was "
            "ranked on ratings alone."
        )

    fn = build_opponent_evaluate_fn(
        fmt=req.format,
        gender=req.gender,
        opponent_players=opp_players,
        squad_rows=squad_rows,
        venue=req.venue,
        toss_decision=req.toss_decision,
        pitch_condition=req.pitch_condition,
        sim_cap=PARAMS["optimizer"]["search_sims"],
    )
    fn.attack = simulated_attack(  # type: ignore[attr-defined]
        fmt=req.format,
        gender=req.gender,
        opponent_ids=[p["player_id"] for p in opp_players],
        squad_rows=squad_rows,
        venue=req.venue,
        toss=req.toss_decision,
        pitch=req.pitch_condition,
    )
    return fn, None


@router.post("", response_model=RecommendResponse)
def recommend(req: RecommendRequest):
    fields = selection_fields([p.player_id for p in req.squad], req.format, req.gender)
    squad = squad_options(req.squad, fields)
    warnings: list[str] = []

    evaluate_fn = None
    if req.opponent_team:
        squad_rows = [build_player_feature_row(p, req.format, req.gender) for p in req.squad]
        evaluate_fn, reason = _build_opponent_evaluate_fn(req, req.opponent_team, squad_rows)
        if reason:
            warnings.append(reason)

    cfg = format_config(req.format)
    try:
        result = select_xi(
            squad,
            evaluate_fn=evaluate_fn,
            max_overseas=req.max_overseas,
            total_overs=cfg["overs"],
            max_overs_per_bowler=cfg["max_bowler_overs"],
            n_candidates=search.candidates,
            swap_matrix=search.swap_matrix,
            pitch_condition=req.pitch_condition,
        )
    except InfeasibleSelectionError as exc:
        raise HTTPException(422, str(exc)) from exc

    win_prob = result.win_prob
    if evaluate_fn is not None:
        # One higher-fidelity, independent estimate for the number shown.
        win_prob = evaluate_fn.final(result.xi, min(req.n_sims, _FINAL_EVAL_SIMS))
    else:
        warnings.append(
            "No opponent was simulated, so win_prob is a normalised rating score (0-1) for the "
            "XI, not a win probability. Choose an opponent for a simulated win chance."
        )

    # select_xi drops the keeper constraint when the squad has no one flagged
    # is_keeper (it would be infeasible) — worth surfacing rather than hiding.
    if not any(p.is_keeper for p in squad):
        warnings.append(
            "No recognized wicketkeeper in this squad — the recommended XI has none. "
            "Add a specialist keeper to the squad for a fieldable team."
        )
    unrated = unrated_warning([p for p in result.xi if p.player_id not in fields])
    if unrated:
        warnings.append(unrated)
    if req.format != "t20" and fields:
        warnings.append(
            f"XI-Lab has no player ratings for {req.format.upper()}, so this XI rests on who has "
            "been playing and how much they bat and bowl."
        )
    # A small host turns the swap table off (RECOMMEND_SWAP_MATRIX=false). Say so, or the
    # XI Builder's "Swap impact" panel silently disappears.
    if not search.swap_matrix and evaluate_fn is not None and len(req.squad) > 11:
        warnings.append(
            "Swap suggestions are switched off on this server to keep it within its memory "
            f"limit. To test a swap, change a player on the field and run it against "
            f"{req.opponent_team}."
        )

    xi_out = [
        PlayerSummary(
            player_id=p.player_id,
            name=p.name,
            role=p.role,
            bat_rating=round(p.bat_rating, 4),
            bowl_rating=round(p.bowl_rating, 4),
            is_keeper=p.is_keeper,
            is_overseas=p.is_overseas,
        )
        for p in result.xi
    ]

    return RecommendResponse(
        xi=xi_out,
        win_prob=round(win_prob, 4),
        win_prob_kind="simulated" if evaluate_fn is not None else "rating_score",
        batting_order=result.batting_order,
        bowling_plan=result.bowling_plan,
        tie_set=result.tie_set,
        swap_matrix=result.swap_matrix,
        usual_order=suggest_batting_order(squad),
        near_misses=[NearMiss(player_in=i, player_out=o) for i, o in result.near_misses],
        warnings=warnings,
    )
