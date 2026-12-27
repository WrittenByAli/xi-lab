"""POST/GET /publish: strict input, real-player check, limits, atomic log.

Every test writes to a temp directory (LOG_DIR is monkeypatched), never to
data/published. Most tests use a synthetic roster so they run without the
line-up artifacts; one test checks a real squad when the data is present.
"""

from __future__ import annotations

import itertools
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.app import config
from backend.app.main import app
from backend.app.routers import publish

ALPHA = [f"Alpha Player {i}" for i in range(15)]
BETA = [f"Beta Player {i}" for i in range(15)]
ROSTER = {"Alpha": frozenset(ALPHA), "Beta": frozenset(BETA)}


def _settings(**kw) -> config.Settings:
    base = dict(
        cors_origins=[],
        max_body_bytes=256 * 1024,
        rate_limit_per_minute=0,
        log_level="INFO",
        enable_docs=True,
        publish_enabled=True,
        publish_rate_limit_per_minute=0,
        publish_max_per_hour=0,
        publish_max_entries=5000,
    )
    base.update(kw)
    return config.Settings(**base)


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "LOG_DIR", tmp_path)
    monkeypatch.setattr(publish, "_roster", lambda fmt, gender: ROSTER)
    publish._cache.update(stamp=None, entries=[])
    publish.configure(_settings())
    yield tmp_path
    publish.configure(config.load())
    publish._cache.update(stamp=None, entries=[])


def body(xi=None, **kw) -> dict:
    out = {
        "team": "Alpha",
        "opponent": "Beta",
        "format": "t20",
        "gender": "male",
        "pitch_condition": "auto",
        "toss_decision": None,
        "xi": list(ALPHA[:11]) if xi is None else xi,
    }
    out.update(kw)
    return out


def lines(log_dir) -> list[dict]:
    path = log_dir / publish.LOG_NAME
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_valid_publish_is_logged_and_listed(client, log_dir):
    r = client.post("/publish", json=body(toss_decision="bat", pitch_condition="spin_friendly"))
    assert r.status_code == 200, r.text
    entry = r.json()
    assert r.headers["x-publish-result"] == "new"
    assert entry["xi"] == ALPHA[:11]
    assert len(entry["sha256"]) == 64 and entry["published_at"].endswith("+00:00")
    assert lines(log_dir) == [entry]

    listed = client.get("/publish?limit=5")
    assert listed.status_code == 200
    assert listed.headers["content-type"].startswith("application/json")
    assert listed.headers["x-total-count"] == "1"
    assert listed.json() == [entry]


def test_record_has_no_client_data(client, log_dir):
    client.post(
        "/publish", json=body(), headers={"User-Agent": "spy-agent", "X-Forwarded-For": "9.9.9.9"}
    )
    raw = (log_dir / publish.LOG_NAME).read_text(encoding="utf-8")
    (record,) = lines(log_dir)
    assert set(record) == set(publish._RECORD_KEYS)
    for leak in ("testclient", "spy-agent", "9.9.9.9", "127.0.0.1", "user-agent"):
        assert leak not in raw.lower()


def test_republishing_the_same_xi_returns_the_existing_entry(client, log_dir):
    first = client.post("/publish", json=body()).json()
    again = client.post("/publish", json=body(xi=list(reversed(ALPHA[:11]))))
    same = client.post("/publish", json=body())
    assert same.json() == first and same.headers["x-publish-result"] == "existing"
    assert again.json() != first  # order is part of the announced XI
    assert len(lines(log_dir)) == 2


@pytest.mark.parametrize(
    "change,needle",
    [
        ({"xi": ALPHA[:10] + ["Made Up Player"]}, "Made Up Player"),
        ({"xi": ALPHA[:10] + [BETA[0]]}, BETA[0]),  # real player, wrong team
        ({"team": "Narnia"}, "Unknown team"),
        ({"opponent": "Atlantis"}, "Unknown opponent"),
    ],
)
def test_made_up_values_rejected(client, log_dir, change, needle):
    r = client.post("/publish", json=body(**change))
    assert r.status_code == 422
    assert needle in r.json()["detail"]
    assert lines(log_dir) == []


@pytest.mark.parametrize(
    "change",
    [
        {"xi": ALPHA[:10]},  # ten
        {"xi": ALPHA[:12]},  # twelve
        {"xi": ALPHA[:10] + [ALPHA[0]]},  # duplicate
        {"xi": []},
        {"team": "x" * 101},
        {"xi": ALPHA[:10] + ["y" * 101]},
        {"team": ""},
        {"team": "<img src=x onerror=alert(1)>"},
        {"team": "Alpha\x00"},
        {"team": "Al\u202epha"},  # bidi override
        {"team": " Alpha"},
        {"opponent": "Alpha"},  # plays itself
        {"format": "t10"},
        {"gender": "other"},
        {"pitch_condition": "lava"},
        {"toss_decision": "field"},
        {"admin": True},  # unknown field
        {"xi": "Alpha Player 1"},
        {"xi": [1] * 11},
    ],
)
def test_malformed_input_rejected(client, log_dir, change):
    r = client.post("/publish", json=body(**change))
    assert r.status_code == 422, (change, r.text)
    assert "<img" not in r.text  # the offending input is not echoed
    assert lines(log_dir) == []


def test_non_object_body_rejected(client, log_dir):
    assert (
        client.post(
            "/publish", content=b"not json", headers={"content-type": "application/json"}
        ).status_code
        == 422
    )
    assert client.post("/publish", json=[1, 2, 3]).status_code == 422


def test_per_ip_rate_limit_counts_junk_too(client, log_dir):
    publish.configure(_settings(publish_rate_limit_per_minute=3))
    codes = [
        client.post("/publish", json=body(team="Narnia")).status_code,
        client.post("/publish", json=body(xi=[])).status_code,
        client.post("/publish", json=body()).status_code,
        client.post("/publish", json=body()).status_code,
    ]
    assert codes == [422, 422, 200, 429]
    r = client.post("/publish", json=body())
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert client.get("/publish").status_code == 200  # reads are not limited by it


def test_global_hourly_cap(client, log_dir):
    publish.configure(_settings(publish_max_per_hour=2))
    xis = [list(c) for c in itertools.islice(itertools.combinations(ALPHA, 11), 3)]
    codes = [client.post("/publish", json=body(xi=xi)).status_code for xi in xis]
    assert codes == [200, 200, 503]
    assert len(lines(log_dir)) == 2


def test_log_cap_refuses_and_keeps_existing_entries(client, log_dir):
    publish.configure(_settings(publish_max_entries=2))
    xis = [list(c) for c in itertools.islice(itertools.combinations(ALPHA, 11), 3)]
    first, second, third = (client.post("/publish", json=body(xi=xi)) for xi in xis)
    assert (first.status_code, second.status_code) == (200, 200)
    assert third.status_code == 503 and "full" in third.json()["detail"]
    assert lines(log_dir) == [first.json(), second.json()]
    # an XI already on the record is still answered
    assert client.post("/publish", json=body(xi=xis[0])).status_code == 200


def test_publishing_can_be_disabled(client, log_dir):
    client.post("/publish", json=body())
    publish.configure(_settings(publish_enabled=False))
    r = client.post("/publish", json=body(xi=ALPHA[1:12]))
    assert r.status_code == 503 and "turned off" in r.json()["detail"]
    assert len(client.get("/publish").json()) == 1


def test_publish_enabled_env(monkeypatch):
    monkeypatch.setenv("PUBLISH_ENABLED", "false")
    monkeypatch.setenv("PUBLISH_MAX_ENTRIES", "0")
    s = config.load()
    assert s.publish_enabled is False
    assert s.publish_max_entries == 1  # floor
    assert s.publish_rate_limit_per_minute == 5


def test_list_pagination_and_bounds(client, log_dir):
    xis = [list(c) for c in itertools.islice(itertools.combinations(ALPHA, 11), 7)]
    published = [client.post("/publish", json=body(xi=xi)).json() for xi in xis]
    newest_first = published[::-1]
    assert client.get("/publish?limit=3").json() == newest_first[:3]
    assert client.get("/publish?limit=3&offset=3").json() == newest_first[3:6]
    assert client.get("/publish?offset=100").json() == []
    for bad in ("limit=0", "limit=101", "offset=-1", "limit=abc"):
        assert client.get(f"/publish?{bad}").status_code == 422


def test_list_skips_malformed_and_foreign_lines(client, log_dir):
    good = client.post("/publish", json=body()).json()
    path = log_dir / publish.LOG_NAME
    with path.open("a", encoding="utf-8") as f:
        f.write("{not json\n")
        f.write(json.dumps({"team": "<script>"}) + "\n")
        f.write(json.dumps({**good, "sha256": "x", "ip": "1.2.3.4"}) + "\n")
    listed = client.get("/publish").json()
    assert len(listed) == 2
    assert all("ip" not in e for e in listed)
    assert "<script>" not in json.dumps(listed)


def test_concurrent_publishes_all_land_intact(client, log_dir):
    xis = [list(c) for c in itertools.islice(itertools.combinations(ALPHA, 11), 24)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(
            pool.map(lambda xi: client.post("/publish", json=body(xi=xi)).status_code, xis)
        )
    assert codes == [200] * 24
    records = lines(log_dir)  # every line parses: no torn writes
    assert len(records) == 24
    assert {tuple(r["xi"]) for r in records} == {tuple(x) for x in xis}
    assert len({r["sha256"] for r in records}) == 24
    assert list(log_dir.iterdir()) == [log_dir / publish.LOG_NAME]  # no temp files left


def test_failed_write_leaves_log_untouched(log_dir, monkeypatch):
    lenient = TestClient(app, raise_server_exceptions=False)
    first = lenient.post("/publish", json=body()).json()
    before = (log_dir / publish.LOG_NAME).read_bytes()

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(publish.os, "replace", broken_replace)
    r = lenient.post("/publish", json=body(xi=ALPHA[1:12]))
    assert r.status_code == 500 and "disk" not in r.text
    assert (log_dir / publish.LOG_NAME).read_bytes() == before
    assert list(log_dir.iterdir()) == [log_dir / publish.LOG_NAME]
    assert lenient.get("/publish").json() == [first]


def test_log_path_is_fixed_inside_log_dir(log_dir):
    assert publish.log_path() == (log_dir / "xi_log.jsonl").resolve()


def test_without_lineup_data_publish_is_unavailable(client, tmp_path, monkeypatch):
    """No line-up data -> the XI can't be checked -> 503, nothing written."""
    monkeypatch.setattr(publish, "LOG_DIR", tmp_path)
    monkeypatch.setattr(publish.artifacts, "lineups_path", lambda fmt, g: tmp_path / "none.parquet")
    publish.configure(_settings())
    try:
        r = client.post("/publish", json=body())
    finally:
        publish.configure(config.load())
    assert r.status_code == 503
    assert not (tmp_path / publish.LOG_NAME).exists()


def test_real_squad_publish_round_trip(client, real_squads, tmp_path, monkeypatch):
    """With the real line-up data: the XI the site would send (names from
    /teams/{team}/squad) is accepted, and a made-up name is not."""
    monkeypatch.setattr(publish, "LOG_DIR", tmp_path)
    publish._cache.update(stamp=None, entries=[])
    publish.configure(_settings())
    try:
        (team, squad), (opponent, _) = real_squads
        xi = [p["name"] for p in squad[:11]]
        ok = client.post("/publish", json=body(team=team, opponent=opponent, xi=xi))
        assert ok.status_code == 200, ok.text
        bad = client.post(
            "/publish", json=body(team=team, opponent=opponent, xi=xi[:10] + ["Zzyzx Notaplayer"])
        )
        assert bad.status_code == 422
    finally:
        publish.configure(config.load())
        publish._cache.update(stamp=None, entries=[])
