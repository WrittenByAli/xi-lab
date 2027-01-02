"""GET /match/* — the read-only versions of /recommend, /predict and /compare.

The parity tests build the POST body exactly as agentic/xi-api.js does (squad
entries cut to playerIn's fields) and check the GET answers the same JSON.
They need the line-up data (and the models for the routes that use them) and
skip when it is absent, as the other API tests do.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import Mount

from backend.app import middleware
from backend.app.routers.recommend import squad_options
from backend.app.schemas.models import PlayerIn
from backend.app.services.selection import selection_fields
from ml.models.match.predict import artifact_dir
from ml.optimize.selector import suggest_batting_order
from tests.api.conftest import requires_model

requires_outcome_model = pytest.mark.skipif(
    not (artifact_dir("t20", "male") / "metadata.json").exists(),
    reason="T20 men's match-outcome model not available",
)

MONTHS = 18
# playerIn() in agentic/xi-api.js.
JS_FIELDS = (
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


def _js_player(p: dict) -> dict:
    return {k: p[k] for k in JS_FIELDS if k in p}


@pytest.fixture(scope="module")
def match(client):
    """Two teams with 16+ players in the last 18 months, and their squads
    as loadSquad() in xi-api.js gets them."""
    teams = client.get("/teams?format=t20&gender=male&limit=200").json()
    found = []
    for t in teams:
        r = client.get(f"/teams/{t['team']}/squad", params={"months": MONTHS})
        if r.status_code == 200 and len(r.json()["players"]) >= 16:
            found.append((t["team"], r.json()["players"]))
        if len(found) == 2:
            break
    if len(found) < 2:
        pytest.skip("not enough T20 men's line-up data")
    return found


def _ids(players):
    return [p["player_id"] for p in players]


# ── parity with the POST routes ─────────────────────────────────────────────


@requires_outcome_model
@pytest.mark.parametrize("toss", [None, "bat"])
def test_predict_get_matches_post(client, match, toss):
    (team, squad), (opp, opp_squad) = match
    xi = squad[3:14]  # not the default top 11, so the xi parameter matters
    params = {"format": "t20", "gender": "male", "team": team, "opponent": opp}
    params |= {"months": MONTHS, "xi": _ids(xi)}
    if toss:
        params["toss_decision"] = toss
    body = {
        "format": "t20",
        "gender": "male",
        "team1": [_js_player(p) for p in xi],
        "team2": [_js_player(p) for p in opp_squad[:11]],
        "team1_name": team,
        "team2_name": opp,
        "toss_decision": toss,
    }
    got = client.get("/match/predict", params=params)
    want = client.post("/predict", json=body)
    assert got.status_code == want.status_code == 200, got.text
    assert got.json() == want.json()
    assert got.headers["cache-control"] == "no-store"


@requires_outcome_model
def test_predict_get_without_xi_uses_the_11_most_capped(client, match):
    (team, squad), (opp, _) = match
    base = {"team": team, "opponent": opp, "months": MONTHS}
    default = client.get("/match/predict", params=base)
    explicit = client.get("/match/predict", params={**base, "xi": _ids(squad[:11])})
    assert default.status_code == 200, default.text
    assert default.json() == explicit.json()


@requires_model
@requires_outcome_model
def test_compare_get_matches_post(client, match):
    (team, squad), (opp, opp_squad) = match
    fields = selection_fields(_ids(squad), "t20", "male")
    options = squad_options([PlayerIn.model_validate(_js_player(p)) for p in squad], fields)
    by_id = {p["player_id"]: p for p in squad}
    order = suggest_batting_order(options[:11])
    xi = [by_id[i] for i in order]
    bench = squad[11]
    slot = 4
    # The newcomer bats where he usually does, not where the other player did.
    others = [p for p in options[:12] if p.player_id != order[slot]]
    swapped = [by_id[i] for i in suggest_batting_order(others)]
    params = {
        "format": "t20",
        "gender": "male",
        "team": team,
        "opponent": opp,
        "months": MONTHS,
        "pitch_condition": "spin_friendly",
        "toss_decision": "bowl",
        "xi": _ids(xi),
        "out": xi[slot]["player_id"],
        "in": bench["player_id"],
        "n_sims": 500,
    }
    body = {
        "format": "t20",
        "gender": "male",
        "pitch_condition": "spin_friendly",
        "toss_decision": "bowl",
        "team1_a": [_js_player(p) for p in swapped],
        "team1_b": [_js_player(p) for p in xi],
        "opponent": [_js_player(p) for p in opp_squad[:11]],
        "team1_name": team,
        "opponent_name": opp,
        "n_sims": 500,
    }
    got = client.get("/match/compare", params=params)
    want = client.post("/compare", json=body)
    assert got.status_code == want.status_code == 200, got.text
    answer, posted = got.json(), want.json()
    value = answer.pop("swap_value")
    assert posted.pop("swap_value") is None  # it does not know the squad
    assert answer == posted
    assert answer["n_sims"] == 500
    # The optimiser's own account of the swap: small parts of a win chance.
    assert set(value) == {"record", "selection", "short_of"}
    assert -0.2 < value["record"] < 0.2
    assert -0.1 < value["selection"] < 0.1


@requires_model
@requires_outcome_model
def test_recommend_get_matches_post(client, match):
    """The slow one (the opponent-aware optimiser runs twice, ~15 s each)."""
    (team, squad), (opp, _) = match
    params = {
        "format": "t20",
        "gender": "male",
        "team": team,
        "opponent": opp,
        "months": MONTHS,
        "pitch_condition": "auto",
        "max_overseas": 11,
    }
    body = {
        "format": "t20",
        "gender": "male",
        "pitch_condition": "auto",
        "squad": [_js_player(p) for p in squad[:30]],
        "opponent_team": opp,
        "opponent_months": MONTHS,
        "toss_decision": None,
        "max_overseas": 11,
    }
    got = client.get("/match/recommend", params=params)
    want = client.post("/recommend", json=body)
    assert got.status_code == want.status_code == 200, got.text
    assert got.json() == want.json()
    assert got.json()["win_prob_kind"] == "simulated"
    assert sorted(got.json()["usual_order"]) == sorted(p["player_id"] for p in body["squad"])
    # Who came closest: a bench player for an XI player, closest first.
    picked = {p["player_id"] for p in got.json()["xi"]}
    squad = {p["player_id"] for p in body["squad"]}
    for miss in got.json()["near_misses"]:
        assert miss["player_in"] in squad - picked
        assert miss["player_out"] in picked


# ── errors: always a specific detail, never the bare "Not Found" ────────────


@pytest.mark.parametrize("route", ["recommend", "predict"])
def test_unknown_team_is_404_with_detail(client, match, route):
    (team, _), (opp, _) = match
    r = client.get(f"/match/{route}", params={"team": "Not A Team XYZ", "opponent": opp})
    assert r.status_code == 404
    assert r.json()["detail"] == (
        "Unknown team 'Not A Team XYZ': no male t20 line-ups in the last 18 months"
    )
    r = client.get(f"/match/{route}", params={"team": team, "opponent": "Nowhere XI"})
    assert r.status_code == 404
    assert r.json()["detail"].startswith("Unknown opponent 'Nowhere XI'")


def test_compare_unknown_opponent_is_404_with_detail(client, match):
    (team, squad), _ = match
    xi = _ids(squad[:11])
    params = {"team": team, "opponent": "Nowhere XI", "xi": xi, "out": xi[0]}
    r = client.get("/match/compare", params={**params, "in": squad[11]["player_id"]})
    assert r.status_code == 404
    assert r.json()["detail"].startswith("Unknown opponent 'Nowhere XI'")


def test_unknown_player_is_422_with_detail(client, match):
    (team, squad), (opp, _) = match
    xi = _ids(squad[:10]) + ["no-such-player"]
    r = client.get("/match/predict", params={"team": team, "opponent": opp, "xi": xi})
    assert r.status_code == 422
    assert r.json()["detail"] == (
        f"Not {team} players in its line-ups from the last 18 months: no-such-player"
    )
    good = _ids(squad[:11])
    params = {"team": team, "opponent": opp, "xi": good, "out": good[0], "in": "ghost"}
    r = client.get("/match/compare", params=params)
    assert r.status_code == 422
    assert "ghost" in r.json()["detail"]


@pytest.mark.parametrize(
    "extra,needle",
    [
        ({"xi": ["a"] * 5}, "xi must list 0 or 11 player_ids, not 5"),
        ({"xi": ["a"] * 11}, "xi lists the same player more than once: a"),
    ],
)
def test_predict_xi_count_and_duplicates(client, match, extra, needle):
    (team, _), (opp, _) = match
    r = client.get("/match/predict", params={"team": team, "opponent": opp, **extra})
    assert r.status_code == 422
    assert r.json()["detail"] == needle


def test_compare_swap_must_be_real(client, match):
    (team, squad), (opp, _) = match
    xi = _ids(squad[:11])
    base = {"team": team, "opponent": opp, "xi": xi}
    cases = [
        ({"xi": xi[:10], "out": xi[0], "in": squad[11]["player_id"]}, "xi must list 11"),
        ({"out": squad[12]["player_id"], "in": squad[11]["player_id"]}, "is not in xi"),
        ({"out": xi[0], "in": xi[1]}, "is already in xi"),
    ]
    for extra, needle in cases:
        r = client.get("/match/compare", params={**base, **extra})
        assert r.status_code == 422, extra
        assert needle in r.json()["detail"]


def test_team_cannot_play_itself(client, match):
    (team, _), _ = match
    r = client.get("/match/predict", params={"team": team, "opponent": team})
    assert r.status_code == 422
    assert r.json()["detail"] == "team and opponent must be different teams"


@pytest.mark.parametrize(
    "route,params,field",
    [
        ("compare", {"n_sims": 99}, "n_sims"),
        ("compare", {"n_sims": 20001}, "n_sims"),
        ("recommend", {"max_overseas": 12}, "max_overseas"),
        ("recommend", {"pitch_condition": "wet"}, "pitch_condition"),
        ("predict", {"toss_decision": "undecided"}, "toss_decision"),
        ("predict", {"format": "t10"}, "format"),
        ("predict", {"gender": "mixed"}, "gender"),
        ("predict", {"months": 2}, "months"),
        ("predict", {"months": 37}, "months"),
        ("predict", {"team": ""}, "team"),
        ("predict", {"opponent": "x" * 101}, "opponent"),
        ("compare", {"in": ""}, "in"),
    ],
)
def test_query_bounds_match_the_post_bodies(client, route, params, field):
    base = {"team": "A", "opponent": "B", "xi": [f"p{i}" for i in range(11)]}
    if route == "compare":
        base |= {"out": "p0", "in": "q"}
    r = client.get(f"/match/{route}", params={**base, **params})
    assert r.status_code == 422
    assert field in [e["loc"][-1] for e in r.json()["detail"]]


def test_missing_required_params_are_422_not_404(client):
    for route in ("recommend", "predict", "compare"):
        r = client.get(f"/match/{route}")
        assert r.status_code == 422
        assert r.json()["detail"] != "Not Found"


def test_routes_are_get_only(client):
    assert client.post("/match/predict", json={}).status_code == 405


# ── rate limit ──────────────────────────────────────────────────────────────


def test_rate_limit_covers_match_routes_like_the_posts():
    assert any("/match/predict".startswith(p) for p in middleware.COMPUTE_PATHS)
    api = FastAPI()

    @api.get("/match/predict")
    def get_predict():
        return {"ok": True}

    @api.post("/predict")
    def post_predict():
        return {"ok": True}

    @api.get("/matches")
    def other():
        return {"ok": True}

    api.add_middleware(middleware.RateLimitMiddleware, per_minute=3)
    # Mounted under /api as backend/app/space.py does, so route_path() must strip it.
    c = TestClient(Starlette(routes=[Mount("/api", app=api)]))
    codes = [c.get("/api/match/predict").status_code for _ in range(2)]
    codes.append(c.post("/api/predict").status_code)  # the GETs and POSTs share one budget
    codes.append(c.get("/api/match/predict").status_code)
    assert codes == [200, 200, 200, 429]
    assert all(c.get("/api/matches").status_code == 200 for _ in range(5))
