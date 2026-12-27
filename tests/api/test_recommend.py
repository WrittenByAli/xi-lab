"""/recommend and the squad lookup it depends on."""

from __future__ import annotations

import pytest

from backend.app.routers.teams import get_squad
from tests.api.conftest import player, requires_model


def _squad(n=15):
    roles = ["keeper_bat"] + ["pure_bat"] * 5 + ["pure_bowl"] * 5 + ["bat_allrounder"] * (n - 11)
    return [
        player(f"p{i}", r, is_keeper=(i == 0), bat_rating=40 + i, bowl_rating=-60 + 2 * i)
        for i, r in enumerate(roles)
    ]


def test_get_squad_direct_call_uses_recent_window(client):
    """Regression: get_squad's all_time default was a FastAPI Query(False)
    object, which is truthy, so recommend.py / publish.py (which call it as
    a function) always got the all-time squad — retired players included —
    as the 'current' opponent XI."""
    teams = client.get("/teams").json()
    if not teams:
        pytest.skip("no line-up data")
    team = teams[0]["team"]
    direct = get_squad(team=team, format="t20", gender="male", months=12)
    route = client.get(f"/teams/{team}/squad?months=12").json()
    assert direct["all_time"] is False
    assert [p["player_id"] for p in direct["players"]] == [p["player_id"] for p in route["players"]]
    all_time = client.get(f"/teams/{team}/squad?all_time=true").json()
    assert all_time["squad_size"] >= direct["squad_size"]


def test_squad_players_are_json_clean_and_flag_unrated(client):
    teams = client.get("/teams?limit=5").json()
    for t in teams:
        r = client.get(f"/teams/{t['team']}/squad")
        assert r.status_code == 200
        for p in r.json()["players"]:
            assert isinstance(p["rated"], bool)
            if not p["rated"]:
                assert (p["bat_rating"], p["bowl_rating"]) == (0.5, -50.0)
            assert isinstance(p["bat_hand"], str) and isinstance(p["bowl_type"], str)


def test_recommend_returns_valid_unique_xi(client):
    r = client.post("/recommend", json={"squad": _squad(16)})
    assert r.status_code == 200, r.text
    d = r.json()
    ids = [p["player_id"] for p in d["xi"]]
    assert len(ids) == 11 and len(set(ids)) == 11
    assert sorted(d["batting_order"]) == sorted(ids)
    assert sum(d["bowling_plan"].values()) == 20
    assert all(v <= 4 for v in d["bowling_plan"].values())
    assert set(d["bowling_plan"]) <= set(ids)
    assert d["win_prob_kind"] == "rating_score"
    assert 0 <= d["win_prob"] <= 1
    assert any(p["is_keeper"] for p in d["xi"])


def test_recommend_odi_bowling_plan_uses_fifty_overs(client):
    """Regression: the bowling plan was always built for 20 overs."""
    d = client.post("/recommend", json={"squad": _squad(15), "format": "odi"}).json()
    assert sum(d["bowling_plan"].values()) == 50
    assert all(v <= 10 for v in d["bowling_plan"].values())


def test_recommend_is_deterministic(client):
    body = {"squad": _squad(16)}
    a = client.post("/recommend", json=body).json()
    b = client.post("/recommend", json=body).json()
    assert a == b


@requires_model  # without a ball model the opponent is ignored for a different reason
def test_recommend_unknown_opponent_warns(client):
    r = client.post("/recommend", json={"squad": _squad(), "opponent_team": "Not A Real Team XYZ"})
    assert r.status_code == 200
    d = r.json()
    assert len(d["xi"]) == 11
    assert d["win_prob_kind"] == "rating_score"
    assert any("Not A Real Team XYZ" in w for w in d["warnings"])


def test_recommend_flags_unrated_players(client):
    squad = _squad(15)
    squad[3] = player("unrated_guy", "pure_bat")  # default 0.5 / -50 placeholder
    d = client.post("/recommend", json={"squad": squad}).json()
    if "unrated_guy" in [p["player_id"] for p in d["xi"]]:
        assert any("no model rating" in w for w in d["warnings"])


@requires_model
def test_recommend_against_real_opponent(client, real_squads):
    (name1, s1), (name2, _) = real_squads
    r = client.post(
        "/recommend",
        json={"squad": s1[:14], "opponent_team": name2, "toss_decision": "bowl"},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["win_prob_kind"] == "simulated"
    assert 0 < d["win_prob"] < 1
    assert len({p["player_id"] for p in d["xi"]}) == 11
    # swap matrix: every bench player x every XI player, finite deltas
    bench = {p["player_id"] for p in s1[:14]} - {p["player_id"] for p in d["xi"]}
    assert set(d["swap_matrix"]) == bench
    for row in d["swap_matrix"].values():
        assert len(row) == 11
        assert all(-1 <= v <= 1 for v in row.values())


def test_every_listed_team_has_a_loadable_squad(client):
    """Regression: /teams used an 18-month window and the squad route a
    12-month one, so some listed teams 404'd when loaded."""
    for gender in ("male", "female"):
        for t in client.get(f"/teams?gender={gender}&limit=200").json():
            r = client.get(f"/teams/{t['team']}/squad?gender={gender}")
            assert r.status_code == 200, (gender, t["team"], r.text)
