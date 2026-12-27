"""The one-origin Space app (backend/app/space.py): agentic site at /, API at
/api, React build at /app. Runs without trained artifacts and without a
frontend build (a small fake build stands in for frontend/dist)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from backend.app import middleware
from backend.app.space import ROOT, create_app

AGENTIC = ROOT / "agentic"
REAL_DIST = ROOT / "frontend" / "dist"


@pytest.fixture(scope="module")
def fake_dist(tmp_path_factory) -> Path:
    dist = tmp_path_factory.mktemp("dist")
    (dist / "index.html").write_text("<!doctype html><title>spa</title>", encoding="utf-8")
    (dist / "assets").mkdir()
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    return dist


@pytest.fixture(scope="module")
def space(fake_dist) -> TestClient:
    return TestClient(create_app(agentic_dir=AGENTIC, frontend_dir=fake_dist))


def test_root_serves_agentic_index(space):
    r = space.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.content == (AGENTIC / "index.html").read_bytes()
    # The Space page shows the app in an iframe: pages must not forbid framing.
    assert "x-frame-options" not in r.headers


@pytest.mark.parametrize(
    "path",
    [
        "/agent-manifest.json",
        "/links.json",
        "/selection_room.network.json",
        "/.well-known/nsdeploy.json",
        "/.well-known/nsdeploy-agent.json",
    ],
)
def test_public_agent_files_are_cors_readable_json(space, path):
    r = space.get(path, headers={"Origin": "https://other-agent.example"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["access-control-allow-origin"] == "*"
    r.json()


def test_cors_header_only_on_public_files(space):
    for path in ("/", "/app.js", "/config.js", "/runtime/index.js"):
        assert "access-control-allow-origin" not in space.get(path).headers, path


def test_content_types_and_worker_csp(space):
    assert space.get("/app.js").headers["content-type"].startswith("text/javascript")
    assert (
        space.get("/runtime/langchain-runner.mjs")
        .headers["content-type"]
        .startswith("text/javascript")
    )
    assert space.get("/selection_room.hocon").headers["content-type"].startswith("text/plain")
    worker = space.get("/runtime/sandbox-worker.js")
    assert "default-src 'none'" in worker.headers["content-security-policy"]


def test_no_directory_listing_or_hidden_files(space):
    assert space.get("/.well-known/").status_code == 404
    assert space.get("/runtime/").status_code == 404
    assert space.get("/.git/config").status_code == 404
    assert space.get("/.env").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/../README.md",
        "/../backend/app/main.py",
        "/..%2f..%2fparams.yaml",
        "/%2e%2e/%2e%2e/params.yaml",
        "/runtime/..%5c..%5cbackend%5capp%5cmain.py",
        "/app/../../backend/app/main.py",
        "/app/..%2f..%2fparams.yaml",
        "/api/../params.yaml",
    ],
)
def test_no_path_traversal(space, path):
    r = space.get(path)
    # Either nothing, or a file from inside the served folders, never repo code.
    assert r.status_code in (200, 404)
    assert "from backend" not in r.text and "simulate:" not in r.text
    if r.status_code == 200:
        assert r.content in (
            (AGENTIC / "index.html").read_bytes(),
            (AGENTIC / "README.md").read_bytes(),
            b"<!doctype html><title>spa</title>",
        )


def test_api_is_mounted_unchanged(space):
    r = space.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    # The API's own JSON hardening still applies under the mount.
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert space.get("/api/ready").status_code in (200, 503)
    assert space.post("/api/simulate", json={}).status_code == 422


def test_spa_fallback_and_assets(space):
    assert space.get("/app", follow_redirects=False).headers["location"] == "/app/"
    for path in ("/app/", "/app/results", "/app/squad/deep/link"):
        r = space.get(path)
        assert r.status_code == 200, path
        assert "<title>spa</title>" in r.text
    asset = space.get("/app/assets/index-abc123.js")
    assert asset.status_code == 200
    assert "immutable" in asset.headers["cache-control"]
    # A missing file is a 404, not index.html served as JavaScript.
    assert space.get("/app/assets/missing.js").status_code == 404


def test_app_without_frontend_build(tmp_path):
    client = TestClient(create_app(agentic_dir=AGENTIC, frontend_dir=tmp_path))
    assert client.get("/app/").status_code == 404
    assert client.get("/agent-manifest.json").status_code == 200


@pytest.mark.skipif(not (REAL_DIST / "index.html").is_file(), reason="frontend/dist not built")
def test_real_frontend_build_is_served():
    client = TestClient(create_app(agentic_dir=AGENTIC, frontend_dir=REAL_DIST))
    r = client.get("/app/results")
    assert r.status_code == 200
    assert '<div id="root">' in r.text


def test_mount_aware_rate_limit_and_headers():
    """Under a Mount, scope["path"] keeps the /api prefix; the rate limiter
    and the docs CSP exemption must match the path inside the API."""

    async def ok(request):
        return JSONResponse({"ok": True})

    inner = Starlette(routes=[Route("/simulate", ok, methods=["POST"]), Route("/health", ok)])
    limited = middleware.SecurityHeadersMiddleware(
        middleware.RateLimitMiddleware(inner, per_minute=2)
    )
    client = TestClient(Starlette(routes=[Mount("/api", app=limited)]))
    codes = [client.post("/api/simulate").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert client.get("/api/health").status_code == 200  # not a compute path


def test_route_path_helper():
    assert middleware.route_path({"path": "/api/simulate", "root_path": "/api"}) == "/simulate"
    assert middleware.route_path({"path": "/api", "root_path": "/api"}) == "/"
    assert middleware.route_path({"path": "/apix/simulate", "root_path": "/api"}) == (
        "/apix/simulate"
    )
    assert middleware.route_path({"path": "/simulate"}) == "/simulate"


def test_standalone_api_allows_local_agentic_site(client):
    """Local dev: serve_site.mjs on :8080 calls the standalone API on :8000
    (agentic/config.js picks http://127.0.0.1:8000 there)."""
    r = client.options(
        "/simulate",
        headers={"Origin": "http://127.0.0.1:8080", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:8080"
