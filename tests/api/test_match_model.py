"""The calibrated match-outcome model as served by the API (/predict and the
`model` blocks on /simulate and /compare). Properties only, no numbers from
the current artifacts."""

from __future__ import annotations

import math

import pytest

from ml.models.match.predict import artifact_dir
from tests.api.conftest import requires_model, synthetic_xi

requires_outcome_model = pytest.mark.skipif(
    not (artifact_dir("t20", "male") / "metadata.json").exists(),
    reason="T20 men's match-outcome model not available",
)


def _body(t1, t2, **kw):
    return {"team1": t1, "team2": t2, "format": "t20", "gender": "male", **kw}


def _check_probs(m):
    assert math.isfinite(m["team1_win_prob"]) and math.isfinite(m["team2_win_prob"])
    assert 0 < m["team1_win_prob"] < 1
    assert m["team1_win_prob"] + m["team2_win_prob"] == pytest.approx(1.0, abs=1e-4)
    assert m["model_version"]


@requires_outcome_model
def test_predict_real_squads_is_valid_and_antisymmetric(client, real_squads):
    (n1, s1), (n2, s2) = real_squads
    xi1, xi2 = s1[:11], s2[:11]
    a = client.post("/predict", json=_body(xi1, xi2, team1_name=n1, team2_name=n2))
    b = client.post("/predict", json=_body(xi2, xi1, team1_name=n2, team2_name=n1))
    assert a.status_code == 200 and b.status_code == 200
    _check_probs(a.json())
    assert a.json()["moment"] == "pre_toss"
    assert a.json()["team1_win_prob"] == pytest.approx(b.json()["team2_win_prob"], abs=2e-4)


@requires_outcome_model
def test_predict_is_deterministic(client, real_squads):
    (n1, s1), (n2, s2) = real_squads
    body = _body(s1[:11], s2[:11], team1_name=n1, team2_name=n2, toss_decision="bat")
    first = client.post("/predict", json=body).json()
    assert client.post("/predict", json=body).json() == first
    assert first["moment"] == "post_toss"


@requires_outcome_model
def test_predict_unknown_players_and_teams_warn_not_fail(client):
    r = client.post(
        "/predict",
        json=_body(synthetic_xi("zz"), synthetic_xi("yy"), team1_name="Nowhere XI", venue="nope"),
    )
    assert r.status_code == 200
    m = r.json()
    _check_probs(m)
    assert m["n_unknown_players"] == 22
    assert m["warnings"]


@requires_outcome_model
def test_predict_same_team_name_is_422(client):
    r = client.post(
        "/predict",
        json=_body(synthetic_xi("a"), synthetic_xi("b"), team1_name="India", team2_name="India"),
    )
    assert r.status_code == 422


def test_predict_untrained_combination_is_503_without_paths(client):
    r = client.post(
        "/predict", json={**_body(synthetic_xi("a"), synthetic_xi("b")), "format": "test"}
    )
    assert r.status_code == 503
    assert ":\\" not in r.text and "/data/" not in r.text


def test_predict_rejects_duplicates_and_bad_format(client):
    xi = synthetic_xi("a")
    assert client.post("/predict", json=_body(xi + [xi[0]], synthetic_xi("b"))).status_code == 422
    assert (
        client.post("/predict", json={**_body(xi, synthetic_xi("b")), "format": "t10"}).status_code
        == 422
    )


@requires_model
@requires_outcome_model
def test_simulate_carries_calibrated_model(client, real_squads):
    (n1, s1), (n2, s2) = real_squads
    r = client.post(
        "/simulate",
        json=_body(s1[:11], s2[:11], team1_name=n1, team2_name=n2, n_sims=500),
    )
    assert r.status_code == 200
    _check_probs(r.json()["model"])


@requires_model
@requires_outcome_model
def test_compare_model_delta_matches_its_probabilities(client, real_squads):
    (n1, s1), (n2, s2) = real_squads
    body = {
        "team1_a": s1[:11],
        "team1_b": s1[1:12],
        "opponent": s2[:11],
        "team1_name": n1,
        "opponent_name": n2,
        "n_sims": 500,
    }
    r = client.post("/compare", json=body)
    assert r.status_code == 200
    d = r.json()
    _check_probs(d["model_team_a"])
    _check_probs(d["model_team_b"])
    assert d["model_delta_wp"] == pytest.approx(
        d["model_team_a"]["team1_win_prob"] - d["model_team_b"]["team1_win_prob"], abs=1e-3
    )


def test_ready_reports_outcome_model(client):
    body = client.get("/ready").json()
    assert "prediction_available_for" in body
    for entry in body["combinations"].values():
        assert entry["outcome_model"] in ("ok", "missing", "unreadable")


@requires_outcome_model
def test_predict_carries_confident_pick_consistent_with_probability(client, real_squads):
    (n1, s1), (n2, s2) = real_squads
    m = client.post("/predict", json=_body(s1[:11], s2[:11], team1_name=n1, team2_name=n2)).json()
    cp = m["confident_pick"]
    assert cp is not None and cp["cutoff"] is not None
    fav = max(m["team1_win_prob"], m["team2_win_prob"])
    if fav >= cp["cutoff"] + 1e-4:
        assert cp["pick"] == ("team1" if m["team1_win_prob"] > 0.5 else "team2")
    elif fav < cp["cutoff"] - 1e-4:
        assert cp["pick"] is None
