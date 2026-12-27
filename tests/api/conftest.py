"""Shared fixtures for API tests.

Tests that need the real trained artifacts (T20 men's ball model, snapshots,
line-ups) skip cleanly when they're absent (e.g. a CI runner without a DVC
pull). Tests assert properties, never numbers from the current artifacts.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services import artifacts

PLAYER_KEYS = (
    "player_id",
    "name",
    "role",
    "bat_rating",
    "bowl_rating",
    "is_keeper",
    "bat_hand",
    "bowl_type",
)


@pytest.fixture(scope="session")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="session")
def lenient_client() -> TestClient:
    """Returns 500 responses instead of re-raising server exceptions."""
    return TestClient(app, raise_server_exceptions=False)


def player(pid: str, role: str = "pure_bat", **kw) -> dict:
    out = {"player_id": pid, "name": pid, "role": role, "bat_rating": 0.5, "bowl_rating": -50.0}
    out.update(kw)
    return out


def synthetic_xi(prefix: str = "p") -> list[dict]:
    roles = ["keeper_bat"] + ["pure_bat"] * 5 + ["pure_bowl"] * 5
    return [player(f"{prefix}{i}", r, is_keeper=(i == 0)) for i, r in enumerate(roles)]


def _model_available() -> bool:
    try:
        artifacts.ball_model("t20", "male")
        return True
    except artifacts.ArtifactUnavailableError:
        return False


requires_model = pytest.mark.skipif(
    not _model_available(), reason="T20 men's ball model not available"
)


@pytest.fixture(scope="session")
def real_squads(client):
    """Two real T20 men's squads (top players by recent appearances)."""
    teams = client.get("/teams?format=t20&gender=male&limit=30").json()
    if len(teams) < 2:
        pytest.skip("no T20 men's line-up data available")
    squads = []
    for t in teams:
        r = client.get(f"/teams/{t['team']}/squad")
        if r.status_code == 200 and len(r.json()["players"]) >= 16:
            squads.append(
                (t["team"], [{k: p[k] for k in PLAYER_KEYS} for p in r.json()["players"]])
            )
        if len(squads) == 2:
            break
    if len(squads) < 2:
        pytest.skip("not enough real squads with 16+ players")
    return squads
