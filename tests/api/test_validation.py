"""Input validation: bad input is a clear 4xx, never a 500 or a silent
fallback. Each test is a regression for behaviour observed before the fix
(noted per test)."""

from __future__ import annotations

import json

import pytest

from tests.api.conftest import player, synthetic_xi

XI = synthetic_xi()
XI2 = synthetic_xi("q")


def _sim(client, **overrides):
    body = {"team1": XI, "team2": XI2, "n_sims": 100}
    body.update(overrides)
    return client.post("/simulate", json=body)


@pytest.mark.parametrize(
    "field,value",
    [
        ("format", "t10"),  # was silently simulated as T20
        ("gender", "x"),  # was silently simulated as male
        ("pitch_condition", "lava"),  # was silently ignored
        ("toss_decision", "dance"),  # was silently treated as "bowl"
        ("n_sims", 0),  # was a 500 (division by zero)
        ("n_sims", -5),  # was a 500
        ("n_sims", 10_000_000),  # was silently clamped
        ("venue", "v" * 101),  # unbounded strings were accepted
    ],
)
def test_simulate_rejects_bad_fields(lenient_client, field, value):
    r = _sim(lenient_client, **{field: value})
    assert r.status_code == 422, r.text
    assert any(field in map(str, e["loc"]) for e in r.json()["detail"])


def test_simulate_rejects_duplicate_players(lenient_client):
    # The same player 11 times used to simulate happily.
    r = _sim(lenient_client, team1=[player("p0")] * 11)
    assert r.status_code == 422
    assert "more than once" in r.text


@pytest.mark.parametrize("n", [0, 10, 12])
def test_simulate_requires_exactly_eleven(lenient_client, n):
    r = _sim(
        lenient_client, team1=synthetic_xi()[:n] if n <= 11 else synthetic_xi() + [player("x")]
    )
    assert r.status_code == 422


def test_simulate_rejects_wrong_types(lenient_client):
    assert _sim(lenient_client, team1="abc").status_code == 422
    assert _sim(lenient_client, n_sims="many").status_code == 422
    bad = [dict(p, bat_rating="high") for p in XI]
    assert _sim(lenient_client, team1=bad).status_code == 422


def test_simulate_rejects_non_finite_ratings(lenient_client):
    # Python's json accepts NaN/Infinity literals; they were accepted as ratings.
    body = {"team1": [dict(p, bat_rating=float("nan")) for p in XI], "team2": XI2, "n_sims": 100}
    r = lenient_client.post(
        "/simulate", content=json.dumps(body), headers={"content-type": "application/json"}
    )
    assert r.status_code == 422


def test_unknown_role_rejected(lenient_client):
    r = _sim(lenient_client, team1=[dict(p, role="wizard") for p in XI])
    assert r.status_code == 422


def test_validation_error_does_not_echo_huge_input(lenient_client):
    big = "x" * 5_000
    r = _sim(lenient_client, team1=[dict(p, name=big) for p in XI])
    assert r.status_code == 422
    assert big not in r.text
    assert len(r.content) < 5_000


def test_oversized_body_is_413(lenient_client):
    body = {"team1": [dict(p, name="x" * 100) for p in XI], "team2": XI2, "pad": "y" * 400_000}
    r = lenient_client.post("/simulate", json=body)
    assert r.status_code == 413


@pytest.mark.parametrize(
    "body",
    [
        {"squad": [player(f"p{i}") for i in range(5)]},  # too few
        {"squad": [player(f"p{i}") for i in range(31)]},  # too many
        {"squad": [player("p0", is_keeper=True)] * 15},  # was a 200 with a 1-player "XI"
        {"squad": [player(f"p{i}") for i in range(12)], "max_overseas": -1},  # was a 1-player XI
        {"squad": [player(f"p{i}") for i in range(12)], "format": "t10"},
        {"squad": [player(f"p{i}") for i in range(12)], "opponent_team": "x" * 101},
    ],
)
def test_recommend_rejects_bad_input(lenient_client, body):
    assert lenient_client.post("/recommend", json=body).status_code == 422


def test_recommend_infeasible_overseas_is_422_not_short_xi(lenient_client):
    # 12 overseas players, max 4 overseas: no legal XI exists. Previously the
    # greedy fallback returned a 4-player "XI" with status 200.
    squad = [player(f"p{i}", is_overseas=True, is_keeper=(i == 0)) for i in range(12)]
    r = lenient_client.post("/recommend", json={"squad": squad, "max_overseas": 4})
    assert r.status_code == 422
    assert "impossible" in r.json()["detail"]


def test_compare_bounds(lenient_client):
    body = {"team1_a": XI, "team1_b": XI, "opponent": XI2, "n_sims": 1}
    assert lenient_client.post("/compare", json=body).status_code == 422
    body["n_sims"] = 1_000_000
    assert lenient_client.post("/compare", json=body).status_code == 422


def test_player_search_is_literal_not_regex(lenient_client):
    # "((" used to raise re.error inside pandas -> 500.
    r = lenient_client.get("/player/search", params={"q": "(("})
    assert r.status_code == 200
    assert r.json() == []
    r = lenient_client.get("/player/search", params={"q": ".*"})
    assert r.status_code == 200
    assert r.json() == []  # no player name contains a literal ".*"


@pytest.mark.parametrize(
    "url",
    [
        "/player/search?q=ab&limit=0",
        "/player/search?q=ab&limit=-1",  # negative limit was accepted
        "/player/search?q=" + "a" * 101,
        "/teams?limit=-5",  # was accepted
        "/teams/venues?limit=0",
        "/live?limit=-1",  # was accepted
        "/player/x?format=t10",
        "/teams/India/squad?months=1",
        "/results?gender=x",
    ],
)
def test_query_param_bounds(lenient_client, url):
    assert lenient_client.get(url).status_code == 422


def test_unknown_entities_are_404(client):
    assert client.get("/player/NOPE_NOT_A_PLAYER").status_code == 404
    assert client.get("/teams/Narnia/squad").status_code == 404
    assert client.get("/no/such/route").status_code == 404
