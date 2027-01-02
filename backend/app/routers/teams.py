"""GET /teams — team listings, squad rosters, and venues from match data."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import pandas as pd
from fastapi import APIRouter, HTTPException, Path, Query

from backend.app.services import artifacts
from backend.app.services.selection import UNRATED_BAT, UNRATED_BOWL, load_ratings

router = APIRouter()

_GENDER_PATTERN = "^(male|female)$"
_FORMAT_PATTERN = "^(t20|odi|test)$"


def _load_lineups(fmt: str, gender: str) -> pd.DataFrame | None:
    return artifacts.optional(artifacts.lineups, fmt, gender)


def _load_matches(fmt: str, gender: str) -> pd.DataFrame | None:
    return artifacts.optional(artifacts.matches, fmt, gender)


def _load_venue_map() -> pd.DataFrame:
    return artifacts.venue_map()


def _venue_display_name(venue_id: str, venue_map: pd.DataFrame) -> str:
    row = venue_map[venue_map["venue_id"] == venue_id]
    if not row.empty:
        return str(row.iloc[0]["canonical_name"])
    return venue_id.replace("_", " ").title()


@router.get("")
def list_teams(
    format: str = Query("t20", pattern=_FORMAT_PATTERN),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
    limit: int = Query(50, ge=1, le=200),
    months: int = Query(12, ge=3, le=36),
):
    matches = _load_matches(format, gender)
    lineups = _load_lineups(format, gender)
    if matches is None or lineups is None:
        return []

    # Same window as /teams/{team}/squad's default: this used to be 18
    # months, so teams with matches only 12-18 months ago were listed but
    # their squad then 404'd.
    cutoff = matches["date"].max() - pd.DateOffset(months=months)
    recent_ids = matches[matches["date"] >= cutoff]["match_id"]
    recent = lineups[lineups["match_id"].isin(recent_ids)]

    team_stats = (
        recent.groupby("team")
        .agg(
            players=("player_id", "nunique"),
            matches=("match_id", "nunique"),
        )
        .sort_values("matches", ascending=False)
        .head(limit)
        .reset_index()
    )

    return [
        {
            "team": row["team"],
            "recent_matches": int(row["matches"]),
            "squad_size": int(row["players"]),
        }
        for _, row in team_stats.iterrows()
    ]


@router.get("/{team}/squad")
def get_squad_route(
    team: str = Path(..., min_length=1, max_length=100),
    format: str = Query("t20", pattern=_FORMAT_PATTERN),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
    months: int = Query(12, ge=3, le=36),
    all_time: bool = Query(
        False, description="Ignore the recency cutoff and use the team's full match history"
    ),
):
    return get_squad(team, format=format, gender=gender, months=months, all_time=all_time)


# Cricsheet, the data source, withholds these teams' matches, so they are missing here rather
# than unknown. See https://cricsheet.org/withheld-matches (men's Afghanistan national team
# and Afghanistan Premier League matches, withheld since November 2024).
WITHHELD_TEAMS = {"afghanistan"}
WITHHELD_NOTE = (
    "Cricsheet, the source of XI-Lab's match data, has withheld men's Afghanistan matches "
    "since November 2024 (https://cricsheet.org/withheld-matches), so XI-Lab has no "
    "Afghanistan squad."
)


def withheld_note(team: str) -> str | None:
    """The reason a team has no data, when the data source withholds it; else None."""
    return WITHHELD_NOTE if str(team).strip().casefold() in WITHHELD_TEAMS else None


def get_squad(
    team: str,
    format: str = "t20",
    gender: str = "male",
    months: int = 12,
    all_time: bool = False,
) -> dict:
    """A team's squad from its recent line-ups, most-capped first.

    Plain-Python defaults (not FastAPI Query objects): recommend.py and
    ml/optimize/publish.py call this directly, and a Query(False) default
    is a truthy object, which silently turned every direct call into an
    all-time squad (retired players included) instead of the recent one.
    """
    matches = _load_matches(format, gender)
    lineups = _load_lineups(format, gender)
    if matches is None or lineups is None:
        raise HTTPException(404, f"No {gender} data for format '{format}'")

    if all_time:
        recent_match_ids = matches["match_id"]
    else:
        cutoff = matches["date"].max() - pd.DateOffset(months=months)
        recent_match_ids = matches[matches["date"] >= cutoff]["match_id"]
    recent = lineups[(lineups["match_id"].isin(recent_match_ids)) & (lineups["team"] == team)]

    if recent.empty:
        note = withheld_note(team)
        if note:
            raise HTTPException(404, note)
        scope = "match history" if all_time else f"recent {gender} {format} data"
        raise HTTPException(404, f"Team '{team}' not found in {scope}")

    ratings = load_ratings(gender, format)
    appearances = recent.groupby("player_id")["match_id"].nunique()

    squad = []
    for pid, app_count in appearances.items():
        pid = str(pid)
        info = artifacts.player_info(pid, gender)
        player: dict[str, Any] = {
            "player_id": pid,
            "name": _clean_str(info.get("name"), pid),
            "bat_hand": _clean_str(info.get("bat_hand"), "unknown"),  # as in training
            "bowl_type": _clean_str(info.get("bowl_type"), "unknown"),
            "is_keeper": bool(info.get("is_keeper", False)),
            "role": "pure_bat",
            "bat_rating": UNRATED_BAT,
            "bowl_rating": UNRATED_BOWL,  # see PlayerIn.bowl_rating for why
            "rated": False,
        }
        latest = ratings.get(pid)
        if latest is not None:
            bat, bowl = _finite(latest.get("bat_rating")), _finite(latest.get("bowl_rating"))
            player["role"] = str(latest.get("role") or "pure_bat")
            if bat is not None and bowl is not None:
                player["bat_rating"] = round(bat, 4)
                player["bowl_rating"] = round(bowl, 4)
                player["rated"] = True
        player["role"] = _role_for(player)
        player["recent_matches"] = int(app_count)
        squad.append(player)

    _tell_namesakes_apart(squad)

    # Most recent appearances first; ties broken by id so the "top 11" used
    # as an opponent XI is deterministic across runs.
    squad.sort(key=lambda p: (-int(p["recent_matches"]), p["player_id"]))

    return {
        "team": team,
        "format": format,
        "gender": gender,
        "all_time": all_time,
        "squad_size": len(squad),
        "players": squad,
    }


def _role_for(player: dict[str, Any]) -> str:
    """The role, agreeing with the keeper flag.

    Roles were stored with the trained ratings. A keeper flag corrected since then in
    player_meta.csv would otherwise leave, say, a "keeper_bat" who does not keep.
    """
    role = str(player["role"])
    bowls = player["bowl_type"] not in ("none", "unknown")
    if player["is_keeper"] and (role == "pure_bat" or (role == "bat_allrounder" and not bowls)):
        return "keeper_bat"
    if role == "keeper_bat" and not player["is_keeper"]:
        return "bat_allrounder" if bowls else "pure_bat"
    return role


def _tell_namesakes_apart(squad: list[dict[str, Any]]) -> None:
    """Add the scorecard name to players who share a display name, since people and the
    Selection Room's agents pick players by name."""
    counts = Counter(p["name"] for p in squad)
    for p in squad:
        if counts[p["name"]] > 1:
            p["name"] = with_scorecard_name(p["name"], p["player_id"])


def with_scorecard_name(name: str, player_id: str) -> str:
    return name if name == player_id else f"{name} ({player_id})"


def _clean_str(val, default: str) -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return default
    return str(val)


def _finite(val) -> float | None:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


@router.get("/venues")
def list_venues(
    format: str = Query("t20", pattern=_FORMAT_PATTERN),
    gender: str = Query("male", pattern=_GENDER_PATTERN),
    limit: int = Query(200, ge=1, le=500),
):
    """Distinct grounds with at least one match on record, most-used first."""
    matches = _load_matches(format, gender)
    if matches is None:
        return []

    venue_map = _load_venue_map()
    counts = matches.groupby("venue_id").size().sort_values(ascending=False).head(limit)

    return [
        {
            "venue_id": venue_id,
            "name": _venue_display_name(venue_id, venue_map),
            "match_count": int(count),
        }
        for venue_id, count in counts.items()
    ]
