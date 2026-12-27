"""HTTP hardening: CORS allowlist, security headers, error bodies, rate limit."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app import config, middleware
from backend.app.routers import player as player_router


def test_cors_defaults_to_local_dev_allowlist(client):
    ok = client.options(
        "/simulate",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-credentials" not in ok.headers

    evil = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil.headers


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, list(config.DEFAULT_CORS_ORIGINS)),
        ("", []),
        ("https://a.example, https://b.example/", ["https://a.example", "https://b.example"]),
        ("https://a.example,*", ["*"]),
    ],
)
def test_parse_origins(raw, expected):
    assert config.parse_origins(raw) == expected


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("MAX_BODY_BYTES", "not-a-number")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "-3")
    monkeypatch.setenv("ENABLE_DOCS", "false")
    s = config.load()
    assert s.max_body_bytes == 256 * 1024
    assert s.rate_limit_per_minute == 0
    assert s.enable_docs is False


def test_security_headers_present(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "no-referrer"
    assert len(r.headers["x-request-id"]) == 16


def test_unhandled_error_is_generic_json(lenient_client, monkeypatch):
    def boom():
        raise RuntimeError("secret internal detail at D:\\app\\data")

    monkeypatch.setattr(player_router, "load_player_meta", boom)
    r = lenient_client.get("/player/search?q=ab")
    assert r.status_code == 500
    body = r.json()
    assert body["detail"] == "Internal server error"
    assert "request_id" in body
    assert "secret" not in r.text and "Traceback" not in r.text and "D:\\" not in r.text


def _limited_app(per_minute: int) -> TestClient:
    app = FastAPI()

    @app.post("/simulate")
    def sim():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"ok": True}

    app.add_middleware(middleware.RateLimitMiddleware, per_minute=per_minute)
    return TestClient(app)


def test_rate_limit_applies_to_compute_paths_only():
    c = _limited_app(3)
    codes = [c.post("/simulate").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    assert int(c.post("/simulate").headers["retry-after"]) >= 1
    assert all(c.get("/health").status_code == 200 for _ in range(10))


def test_rate_limit_disabled_by_default():
    c = _limited_app(0)
    assert all(c.post("/simulate").status_code == 200 for _ in range(20))


def test_body_limit_counts_streamed_bodies():
    app = FastAPI()

    @app.post("/echo")
    async def echo(body: dict):
        return {"n": len(body)}

    app.add_middleware(middleware.BodySizeLimitMiddleware, max_bytes=1024)
    c = TestClient(app)

    def chunks():
        for _ in range(10):
            yield b"x" * 512

    r = c.post("/echo", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert c.post("/echo", json={"a": 1}).status_code == 200


def test_error_responses_also_carry_security_headers(lenient_client):
    r = lenient_client.post(
        "/simulate", content=b"x" * 400_000, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    assert r.headers["x-content-type-options"] == "nosniff"
    pre = lenient_client.options(
        "/simulate",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert pre.headers["x-frame-options"] == "DENY"
