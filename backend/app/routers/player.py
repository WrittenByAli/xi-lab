"""GET /player/{player_id} — player profile with phase ratings."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, HTTPException, Path, Query

from backend.app.schemas.models import PlayerProfile
from backend.app.services.selection import (
    _safe_str,
    get_player_profile,
    load_player_meta,
    load_ratings,
)

router = APIRouter()


@router.get("/search")
def search_players(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(20, ge=1, le=100),
):
    meta = load_player_meta()
    # regex=False: `q` is user input. As a regex, "((" raised re.error (500)
    # and a crafted pattern could backtrack catastrophically.
    found = meta[meta["name"].str.contains(q, case=False, na=False, regex=False)]
    # Players with ratings first. The table has some ids that no match uses, and one of them
    # must not stand in for the rated player of the same name.
    rated = found["player_id"].isin({*load_ratings("male"), *load_ratings("female")})
    others = found[~rated & ~found["name"].isin(found.loc[rated, "name"])]
    results = pd.concat([found[rated], others]).head(limit)
    return [
        {
            "player_id": row["player_id"],
            "name": row["name"],
            "bat_hand": _safe_str(row.get("bat_hand")),
            "bowl_type": _safe_str(row.get("bowl_type")),
            "is_keeper": bool(row.get("is_keeper", False)),
        }
        for _, row in results.iterrows()
    ]


@router.get("/{player_id}", response_model=PlayerProfile)
def get_player(
    player_id: str = Path(..., min_length=1, max_length=100),
    format: str = Query("t20", pattern="^(t20|odi|test)$"),
    gender: str = Query("male", pattern="^(male|female)$"),
):
    profile = get_player_profile(player_id, format, gender)
    if profile is None:
        raise HTTPException(404, f"Player '{player_id}' not found")
    return profile
