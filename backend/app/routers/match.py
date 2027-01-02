"""GET /match/* — read-only match look-ups by team name.

The same computations as POST /recommend, /predict and /compare, but the
server builds the player lists from the line-up data, so a client sends only
team names and player ids in the query string. A GET is what HTTP (and the
agentic-web conformance check) treats as a read: these routes change nothing.

Each route builds the POST route's request model from the same squad
`GET /teams/{team}/squad` returns (same format, gender and months) and calls
the POST route's function, so for the inputs agentic/xi-api.js sends, the
response is the same JSON as the POST it falls back to. /match/compare adds
swap_value, which needs the squad.

Errors always carry a specific `detail`: the page treats a bare 404
"Not Found" as "this route does not exist" and falls back to the POST route.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import ValidationError

from backend.app.routers import compare as compare_router
from backend.app.routers import predict as predict_router
from backend.app.routers import recommend as recommend_router
from backend.app.routers.recommend import search, squad_options
from backend.app.routers.teams import get_squad, withheld_note
from backend.app.schemas.models import (
    MAX_SIMS_COMPARE,
    MAX_SQUAD,
    MIN_SIMS,
    CompareRequest,
    CompareResponse,
    Format,
    Gender,
    MatchModelPrediction,
    PitchCondition,
    PlayerIn,
    PredictRequest,
    RecommendRequest,
    RecommendResponse,
    SwapValue,
    TossDecision,
)
from backend.app.services.pick_cache import (
    WARM_NEEDS,
    PickCache,
    artifacts_stamp,
    memory_limit,
    warm,
)
from backend.app.services.selection import format_config, selection_fields
from ml.optimize.selector import swap_in, swap_value

router = APIRouter()
picks = PickCache()

# The matches the Selection Room opens on and suggests, picked in the background after
# startup when RECOMMEND_WARM is on: (team, opponent, pitch, toss).
SUGGESTED: tuple[tuple[str, str, PitchCondition, TossDecision | None], ...] = (
    ("India", "Pakistan", "auto", None),
    ("India", "Pakistan", "spin_friendly", "bat"),
    ("England", "South Africa", "auto", None),
)

# The PlayerIn fields a squad entry is cut down to: the same list as
# playerIn() in agentic/xi-api.js. Squad entries have no is_overseas, so it
# takes PlayerIn's default (false) on both paths.
_PLAYER_FIELDS = (
    "player_id",
    "name",
    "role",
    "bat_rating",
    "bowl_rating",
    "is_keeper",
    "is_overseas",
    "bat_hand",
    "bowl_type",
)

# Query parameters shared by all three routes, with the POST bodies' bounds.
_TEAM = Query(..., min_length=1, max_length=100, description="Team name as in GET /teams")
_OPPONENT = Query(..., min_length=1, max_length=100, description="Opponent name as in GET /teams")
_MONTHS = Query(18, ge=3, le=36, description="Squad window, as in GET /teams/{team}/squad")
_TOSS = Query(None, description="From team's side: bat, bowl, or omitted when undecided")
_ID = Query(min_length=1, max_length=100)
_XI_OPTIONAL = Query(
    [], description="0 or 11 player_ids (repeat the parameter); none = the 11 most-capped"
)
_XI = Query(..., description="11 player_ids in batting order (repeat the parameter)")
_IN = Query(..., alias="in", min_length=1, max_length=100, description="The player_id coming in")


def _squad(name: str, label: str, fmt: str, gender: str, months: int) -> list[dict[str, Any]]:
    """The team's squad as /teams/{team}/squad gives it, most-capped first.

    :raises HTTPException: 404 with a detail naming the team, never the bare
        "Not Found" of a missing route.
    """
    try:
        return get_squad(name, format=fmt, gender=gender, months=months)["players"]
    except HTTPException as exc:
        note = withheld_note(name)
        if exc.status_code == 404 and note:
            raise HTTPException(404, note) from exc
        if exc.status_code == 404 and str(exc.detail).startswith("Team "):
            raise HTTPException(
                404,
                f"Unknown {label} '{name}': no {gender} {fmt} line-ups in the last {months} months",
            ) from exc
        raise


def _invalid(exc: ValidationError) -> HTTPException:
    msgs = "; ".join(e["msg"] for e in exc.errors()[:3])
    return HTTPException(422, f"Invalid match request: {msgs}")


def _players(rows: list[dict[str, Any]]) -> list[PlayerIn]:
    """Squad entries as the POST bodies' PlayerIn (the fields xi-api.js sends)."""
    try:
        return [PlayerIn.model_validate({k: p[k] for k in _PLAYER_FIELDS if k in p}) for p in rows]
    except ValidationError as exc:
        raise _invalid(exc) from exc


def _build(model, **fields):
    """Build a POST request model; its validation errors become a 422."""
    try:
        return model(**fields)
    except ValidationError as exc:
        raise _invalid(exc) from exc


def _check_pair(team: str, opponent: str) -> None:
    if team == opponent:
        raise HTTPException(422, "team and opponent must be different teams")


def _pick(squad: list[dict[str, Any]], ids: list[str], team: str, months: int) -> list[dict]:
    """The squad entries for `ids`, in the order given."""
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise HTTPException(422, f"xi lists the same player more than once: {', '.join(dupes[:5])}")
    by_id = {p["player_id"]: p for p in squad}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise HTTPException(
            422,
            f"Not {team} players in its line-ups from the last {months} months: "
            + ", ".join(missing[:5]),
        )
    return [by_id[i] for i in ids]


def _top11(squad: list[dict[str, Any]], team: str, months: int) -> list[dict[str, Any]]:
    if len(squad) < 11:
        raise HTTPException(
            422,
            f"{team} has {len(squad)} players in its line-ups from the last {months} months; "
            "11 are needed",
        )
    return squad[:11]


@router.get("/recommend", response_model=RecommendResponse)
def recommend(
    team: str = _TEAM,
    opponent: str = _OPPONENT,
    format: Format = "t20",
    gender: Gender = "male",
    months: int = _MONTHS,
    pitch_condition: PitchCondition = "auto",
    toss_decision: TossDecision | None = _TOSS,
    max_overseas: int = Query(4, ge=0, le=11),
):
    """POST /recommend with squad = the team's squad cut to 30, opponent_team = opponent
    and opponent_months = months, so the opponent is the one /match/predict forecasts."""
    _check_pair(team, opponent)
    squad = _squad(team, "team", format, gender, months)
    _squad(opponent, "opponent", format, gender, months)
    _top11(squad, team, months)  # /recommend needs at least 11
    req = _build(
        RecommendRequest,
        squad=_players(squad[:MAX_SQUAD]),
        format=format,
        gender=gender,
        opponent_team=opponent,
        opponent_months=months,
        pitch_condition=pitch_condition,
        toss_decision=toss_decision,
        max_overseas=max_overseas,
    )
    key = (req.model_dump_json(), search.candidates, search.swap_matrix, artifacts_stamp())
    return picks.get(key, lambda: recommend_router.recommend(req))


def warm_suggested() -> None:
    """Pick the suggested matches in the background, as the Selection Room asks for them.
    Does nothing in a container too small for it."""
    limit = memory_limit()
    if limit is not None and limit < WARM_NEEDS:
        return

    def job(team: str, opponent: str, pitch: PitchCondition, toss: TossDecision | None):
        return lambda: recommend(
            team=team,
            opponent=opponent,
            format="t20",
            gender="male",
            months=18,
            pitch_condition=pitch,
            toss_decision=toss,
            max_overseas=11,
        )

    warm([job(*match) for match in SUGGESTED])


@router.get("/predict", response_model=MatchModelPrediction)
def predict(
    team: str = _TEAM,
    opponent: str = _OPPONENT,
    format: Format = "t20",
    gender: Gender = "male",
    months: int = _MONTHS,
    toss_decision: TossDecision | None = _TOSS,
    xi: list[str] = _XI_OPTIONAL,
):
    """POST /predict with team1 = xi (or the 11 most-capped), team2 = the opponent's 11
    most-capped, both team names set."""
    _check_pair(team, opponent)
    if len(xi) not in (0, 11):
        raise HTTPException(422, f"xi must list 0 or 11 player_ids, not {len(xi)}")
    squad = _squad(team, "team", format, gender, months)
    opp = _squad(opponent, "opponent", format, gender, months)
    team1 = _pick(squad, xi, team, months) if xi else squad[:11]
    req = _build(
        PredictRequest,
        team1=_players(team1),
        team2=_players(opp[:11]),
        format=format,
        gender=gender,
        team1_name=team,
        team2_name=opponent,
        toss_decision=toss_decision,
    )
    return predict_router.predict(req)


@router.get("/compare", response_model=CompareResponse)
def compare(
    team: str = _TEAM,
    opponent: str = _OPPONENT,
    xi: list[str] = _XI,
    out: str = _ID,
    in_: str = _IN,
    format: Format = "t20",
    gender: Gender = "male",
    months: int = _MONTHS,
    pitch_condition: PitchCondition = "auto",
    toss_decision: TossDecision | None = _TOSS,
    n_sims: int = Query(10000, ge=MIN_SIMS, le=MAX_SIMS_COMPARE),
):
    """POST /compare with team1_b = xi, team1_a = xi with `in` for `out`, batting where
    `in` usually does, opponent = the opponent's 11 most-capped, both names set. Adds
    swap_value: what the optimiser weighs beside the simulation."""
    _check_pair(team, opponent)
    if len(xi) != 11:
        raise HTTPException(422, f"xi must list 11 player_ids, not {len(xi)}")
    if out not in xi:
        raise HTTPException(422, f"out '{out}' is not in xi")
    if in_ in xi:
        raise HTTPException(422, f"in '{in_}' is already in xi")
    squad = _squad(team, "team", format, gender, months)
    opp = _top11(_squad(opponent, "opponent", format, gender, months), opponent, months)
    _pick(squad, [*xi, in_], team, months)
    players = {p.player_id: p for p in _players(squad)}
    fields = selection_fields(list(players), format, gender)
    options = {p.player_id: p for p in squad_options(list(players.values()), fields)}
    swapped = swap_in([options[i] for i in xi], out, options[in_])
    req = _build(
        CompareRequest,
        team1_a=[players[p.player_id] for p in swapped],
        team1_b=[players[i] for i in xi],
        opponent=_players(opp),
        format=format,
        gender=gender,
        pitch_condition=pitch_condition,
        toss_decision=toss_decision,
        n_sims=n_sims,
        team1_name=team,
        opponent_name=opponent,
    )
    answer = compare_router.compare(req)
    cfg = format_config(format)
    value = swap_value(list(options.values()), xi, out, in_, cfg["overs"], cfg["max_bowler_overs"])
    answer.swap_value = SwapValue(
        record=round(value.record, 4),
        selection=round(value.selection, 4),
        short_of=value.short_of,
    )
    return answer
