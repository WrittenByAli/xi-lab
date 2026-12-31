"""Missing, corrupt and replaced artifacts: clean 503s, no paths leaked,
cache invalidated on file change. Paths are monkeypatched to temp files, so
the real artifacts are never touched."""

from __future__ import annotations

import json
import os
import time

import pytest

from backend.app.routers import live, results
from backend.app.services import artifacts
from tests.api.conftest import requires_model, synthetic_xi

XI, XI2 = synthetic_xi(), synthetic_xi("q")
SIM = {"team1": XI, "team2": XI2, "n_sims": 100}
CMP = {"team1_a": XI, "team1_b": XI, "opponent": XI2, "n_sims": 100}


def _no_internals(text: str):
    low = text.lower()
    for leak in ("traceback", "d:\\", "/app/", "data/processed", ".lgb", ".parquet", "lightgbm"):
        assert leak not in low, f"response leaks {leak!r}: {text[:300]}"


@pytest.fixture
def fresh_cache():
    artifacts.clear_cache()
    yield
    artifacts.clear_cache()


@pytest.mark.parametrize("fmt,gender", [("odi", "male"), ("test", "male"), ("t20", "female")])
def test_untrained_combinations_are_clear_503(lenient_client, fmt, gender, monkeypatch, tmp_path):
    # Point untrained combos at a temp dir so the test holds even if the ML
    # side later trains them for real.
    real = artifacts.ball_model_path
    monkeypatch.setattr(
        artifacts,
        "ball_model_path",
        lambda f, g: tmp_path / "none.lgb" if (f, g) == (fmt, gender) else real(f, g),
    )
    for url, body in (("/simulate", SIM), ("/compare", CMP)):
        r = lenient_client.post(url, json={**body, "format": fmt, "gender": gender})
        assert r.status_code == 503, r.text
        detail = r.json()["detail"]
        assert fmt.upper() in detail and gender in detail
        _no_internals(r.text)


def test_corrupt_model_is_503_without_paths(lenient_client, monkeypatch, tmp_path, fresh_cache):
    from ml.simulate import cards

    bad = tmp_path / "model_t20_male.lgb"
    bad.write_bytes(os.urandom(4096))
    meta = tmp_path / "ball_t20_male.json"
    meta.write_text("{}")
    # Both the API's view of the paths and the loader's (ml.simulate.cards).
    monkeypatch.setattr(artifacts, "ball_model_path", lambda f, g: tmp_path / f"model_{f}_{g}.lgb")
    monkeypatch.setattr(artifacts, "ball_meta_path", lambda f, g: tmp_path / f"ball_{f}_{g}.json")
    monkeypatch.setattr(cards, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(cards, "METRICS_DIR", tmp_path)
    r = lenient_client.post("/simulate", json=SIM)
    assert r.status_code == 503
    assert "unreadable" in r.json()["detail"]
    _no_internals(r.text)
    ready = lenient_client.get("/ready")
    assert ready.status_code == 503
    assert ready.json()["combinations"]["t20/male"]["ball_model"] == "unreadable"
    _no_internals(ready.text)


def test_corrupt_snapshots_is_503_not_silent(lenient_client, monkeypatch, tmp_path, fresh_cache):
    bad = tmp_path / "snapshots.parquet"
    bad.write_bytes(b"PAR1 this is not parquet")
    monkeypatch.setattr(artifacts, "snapshots_path", lambda f, g: bad)
    r = lenient_client.get("/player/V Kohli")
    assert r.status_code in (404, 503)  # 404 only if the player isn't in reference data
    if r.status_code == 503:
        _no_internals(r.text)


def test_missing_ratings_degrades_to_unrated(client, monkeypatch, tmp_path, fresh_cache):
    monkeypatch.setattr(artifacts, "ratings_path", lambda g, f="t20": tmp_path / "absent.parquet")
    teams = client.get("/teams").json()
    if not teams:
        pytest.skip("no line-up data")
    r = client.get(f"/teams/{teams[0]['team']}/squad")
    assert r.status_code == 200
    players = r.json()["players"]
    assert players and all(not p["rated"] for p in players)
    assert all(p["bat_rating"] == 0.5 and p["bowl_rating"] == -50.0 for p in players)


def test_missing_line_up_data_is_empty_or_404(client, monkeypatch, tmp_path, fresh_cache):
    monkeypatch.setattr(artifacts, "lineups_path", lambda f, g: tmp_path / "absent.parquet")
    assert client.get("/teams").json() == []
    assert client.get("/teams/India/squad").status_code == 404


def test_corrupt_predictions_file_is_503(lenient_client, monkeypatch, tmp_path, fresh_cache):
    monkeypatch.setattr(live, "PREDICTIONS_DIR", tmp_path)
    (tmp_path / "t20_predictions.json").write_text("{not json")
    r = lenient_client.get("/live")
    assert r.status_code == 503
    _no_internals(r.text)


def test_malformed_prediction_records_are_skipped(client, monkeypatch, tmp_path, fresh_cache):
    monkeypatch.setattr(live, "PREDICTIONS_DIR", tmp_path)
    good = {
        "match_id": "m1",
        "date": "2025-01-02",
        "team1": "A",
        "team2": "B",
        "predicted_wp": 0.6,
        "actual_winner": "A",
        "correct": True,
    }
    (tmp_path / "t20_predictions.json").write_text(json.dumps([good, {"match_id": "broken"}]))
    r = client.get("/live")
    assert r.status_code == 200
    assert [x["match_id"] for x in r.json()] == ["m1"]
    stats = client.get("/live/stats").json()
    assert stats == {"total": 1, "resolved": 1, "correct": 1, "accuracy": 1.0}


def test_replaced_file_is_reloaded_without_restart(client, monkeypatch, tmp_path, fresh_cache):
    monkeypatch.setattr(live, "PREDICTIONS_DIR", tmp_path)
    f = tmp_path / "t20_predictions.json"
    rec = {"match_id": "m1", "date": "2025-01-02", "team1": "A", "team2": "B", "predicted_wp": 0.6}
    f.write_text(json.dumps([rec]))
    assert len(client.get("/live").json()) == 1
    f.write_text(json.dumps([rec, {**rec, "match_id": "m2"}]))
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))  # coarse-mtime filesystems
    assert len(client.get("/live").json()) == 2


def test_results_do_not_mislabel_other_formats(client, monkeypatch, tmp_path, fresh_cache):
    """Regression: the unqualified {name}.json fallback served T20 men's
    metrics for /results/ball?format=odi and /results/all?gender=female."""
    monkeypatch.setattr(results, "METRICS_DIR", tmp_path)
    (tmp_path / "ball.json").write_text(json.dumps({"format": "t20", "gender": "male", "val": {}}))
    (tmp_path / "ability.json").write_text(json.dumps({"format": "t20", "gender": "male"}))
    assert "error" in client.get("/results/ball?format=odi").json()
    assert client.get("/results/all?gender=female").json() == {}
    assert client.get("/results/ball?format=t20&gender=male").json()["format"] == "t20"


def test_ready_reports_versions_without_paths(client):
    r = client.get("/ready")
    assert r.status_code in (200, 503)
    body = r.json()
    _no_internals(r.text)
    assert "combinations" in body and "simulation_available_for" in body
    for combo, entry in body["combinations"].items():
        if entry["ball_model"] == "ok":
            assert len(entry["model_version"]["sha256_12"]) == 12
            assert combo in body["simulation_available_for"]


@requires_model
def test_ready_is_200_with_real_model(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert "t20/male" in r.json()["simulation_available_for"]


def test_cache_returns_same_object_until_file_changes(tmp_path, fresh_cache):
    f = tmp_path / "x.json"
    f.write_text("[1]")
    calls = []

    def load(p):
        calls.append(1)
        return json.loads(p.read_text())

    a = artifacts.cached_file(("t",), f, load, "x")
    b = artifacts.cached_file(("t",), f, load, "x")
    assert a is b and len(calls) == 1
    time.sleep(0.01)
    f.write_text("[1, 2]")
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    assert artifacts.cached_file(("t",), f, load, "x") == [1, 2]
    assert len(calls) == 2


def test_results_say_when_forecasts_come_from_a_refit(client, monkeypatch, tmp_path, fresh_cache):
    """The scores keep naming the version they belong to; a newer refit is named beside it."""
    metrics = tmp_path / "metrics"
    model = tmp_path / "models" / "match" / "t20_male"
    metrics.mkdir()
    model.mkdir(parents=True)
    monkeypatch.setattr(results, "METRICS_DIR", metrics)
    scored = {"format": "t20", "gender": "male", "test_matches": 5, "model_version": "v2"}
    (metrics / "backtest_t20_male.json").write_text(json.dumps(scored))
    served = {"version": "v2r", "refreshed": True, "training_window": ["2008-01-18", "2026-12-21"]}
    (model / "metadata.json").write_text(json.dumps(served))
    body = client.get("/results?format=t20").json()
    assert body["model_version"] == "v2"
    assert body["serving_version"] == "v2r"
    assert body["serving_trained_through"] == "2026-12-21"

    artifacts.clear_cache()
    (model / "metadata.json").write_text(
        json.dumps({**served, "version": "v2", "refreshed": False})
    )
    assert client.get("/results?format=t20").json()["serving_version"] is None
