"""One-origin app for the Hugging Face Space (and any single-container host).

    /        the agentic site (static files from agentic/)
    /api/*   the XI-Lab API (backend.app.main:app), routes unchanged
    /app/*   the built React frontend (frontend/dist), with SPA fallback

Run: uvicorn backend.app.space:app --port 7860

backend.app.main:app stays the standalone API (CI, tests, docker compose).
The agentic site must be the root: agent-site checkers look for
/agent-manifest.json and /.well-known/* at the origin. Its public files get
Access-Control-Allow-Origin: * so other agent sites can read them, as the
agentify-website skill's "Static hosting" section asks. No route here sends
X-Frame-Options for the pages: their CSP frame-ancestors allows this origin
and a Hugging Face Space page, and bridge/action-bridge.html, which partner
sites load in a hidden frame, gets no framing limit at all.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.types import Scope

from backend.app.main import app as api_app
from backend.app.routers import demo_llm

ROOT = Path(__file__).resolve().parents[2]

# Explicit types: mimetypes depends on the OS (the Windows registry can map
# .js to text/plain, and python:slim has no /etc/mime.types), and browsers
# refuse module scripts that are not served as JavaScript.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".hocon": "text/plain; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".map": "application/json; charset=utf-8",
}

# The coded-tool worker's policy, from the skill's "Static hosting" section.
WORKER_CSP = "default-src 'none'; script-src blob:; connect-src 'none'; worker-src 'none'"

# Pages may be framed only by this origin (and a Hugging Face Space page, which shows its app
# in an iframe), so another site cannot frame the Selection Room and trick a click on
# "Publish the XI". It leaves scripts and connections alone: visitors' browsers talk to the
# AI provider they choose. bridge/ is exempt: partner sites load it in a hidden frame.
PAGE_CSP = "frame-ancestors 'self' https://huggingface.co; object-src 'none'; base-uri 'self'"
# Browsers ignore this over plain http, so local runs are unaffected.
HSTS = "max-age=15552000"

# Files other sites and checkers read cross-origin. Never business endpoints.
_PUBLIC_FILES = re.compile(
    r"^/(agent-manifest\.json|links\.json|agent-mcp\.json|[\w-]+\.network\.json"
    r"|\.well-known/[\w.-]+\.json)$"
)


def _hidden(route_path: str) -> bool:
    """True for a path with a dot-segment other than .well-known (.git, .env...)."""
    parts = [p for p in route_path.split("/") if p and p != "."]
    return any(p.startswith(".") and p != ".well-known" for p in parts)


class _Static(StaticFiles):
    """StaticFiles with explicit content types, extra headers and no
    dot-files (except /.well-known/). Directory URLs without an index.html
    are 404: there is no directory listing."""

    cache_control = "no-cache"

    def __init__(self, directory: Path) -> None:
        super().__init__(directory=directory, html=True)

    def extra_headers(self, route_path: str, full_path: str) -> dict[str, str]:
        return {}

    async def get_response(self, path: str, scope: Scope) -> Response:
        if _hidden(path.replace(os.sep, "/")):
            raise HTTPException(status_code=404)
        return await super().get_response(path, scope)

    def file_response(self, full_path, stat_result, scope, status_code=200) -> Response:
        ext = os.path.splitext(str(full_path))[1].lower()
        route = "/" + os.path.relpath(full_path, os.path.realpath(self.directory or ".")).replace(
            os.sep, "/"
        )
        headers = {
            "cache-control": self.cache_for(route),
            "x-content-type-options": "nosniff",
            "strict-transport-security": HSTS,
            **self.extra_headers(route, str(full_path)),
        }
        if ext == ".html" and not route.startswith("/bridge/"):
            headers["content-security-policy"] = PAGE_CSP
        response = FileResponse(
            full_path,
            status_code=status_code,
            stat_result=stat_result,
            media_type=CONTENT_TYPES.get(ext),
            headers=headers,
        )
        if status_code == 200 and self.is_not_modified(response.headers, Headers(scope=scope)):
            not_modified = NotModifiedResponse(response.headers)
            for k, v in headers.items():
                not_modified.headers[k] = v
            return not_modified
        return response

    def cache_for(self, route: str) -> str:
        return self.cache_control


class AgenticFiles(_Static):
    def extra_headers(self, route_path: str, full_path: str) -> dict[str, str]:
        out = {}
        if _PUBLIC_FILES.match(route_path):
            out["access-control-allow-origin"] = "*"
        if route_path == "/runtime/sandbox-worker.js":
            out["content-security-policy"] = WORKER_CSP
        return out


class SpaFiles(_Static):
    """The React build. Unknown paths without a file extension (client-side
    routes such as /app/results) get index.html; a missing asset stays 404."""

    def cache_for(self, route: str) -> str:
        # Vite puts content-hashed files under assets/.
        if route.startswith("/assets/"):
            return "public, max-age=31536000, immutable"
        return "no-cache"

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            last = path.replace(os.sep, "/").rsplit("/", 1)[-1]
            if exc.status_code != 404 or "." in last or scope["method"] not in ("GET", "HEAD"):
                raise
            return await super().get_response("index.html", scope)


DEMO_ROUTER = "/api/demo-llm/v1"


def demo_manifest(agentic_dir: Path) -> bytes:
    """agent-manifest.json with the shared demo model as the default router.

    Served in place of the file only when DEMO_LLM_API_KEY is set
    (backend/app/routers/demo_llm.py), so local runs, CI and other hosts keep the file
    as built. The runtime then calls the demo route with no key (`publisher_funded`).
    A visitor who adds a key goes to their own provider, or to byok_router, and their
    key never comes here."""
    manifest = json.loads((agentic_dir / "agent-manifest.json").read_text(encoding="utf-8"))
    declared = manifest.get("llm_router") or {}
    manifest["llm_router"] = {
        "base_url": DEMO_ROUTER,
        "mock": False,
        "publisher_funded": True,
        "publisher_model": demo_llm.policy.models[0],
        "byok_router": declared.get("byok_router") or declared.get("base_url"),
    }
    return json.dumps(manifest, indent=2).encode("utf-8")


def create_app(
    agentic_dir: Path | None = None,
    frontend_dir: Path | None = None,
) -> Starlette:
    agentic_dir = Path(agentic_dir or os.environ.get("XILAB_AGENTIC_DIR") or ROOT / "agentic")
    frontend_dir = Path(
        frontend_dir or os.environ.get("XILAB_FRONTEND_DIR") or ROOT / "frontend" / "dist"
    )
    routes: list = [Mount("/api", app=api_app)]
    if demo_llm.enabled() and (agentic_dir / "agent-manifest.json").is_file():
        body = demo_manifest(agentic_dir)

        async def manifest(request: Request) -> Response:
            return Response(
                body,
                media_type=CONTENT_TYPES[".json"],
                headers={
                    "access-control-allow-origin": "*",
                    "cache-control": "no-cache",
                    "x-content-type-options": "nosniff",
                    "strict-transport-security": HSTS,
                },
            )

        routes.append(Route("/agent-manifest.json", manifest))
    if (frontend_dir / "index.html").is_file():
        routes += [
            Route("/app", lambda request: RedirectResponse("/app/", status_code=308)),
            Mount("/app", app=SpaFiles(frontend_dir)),
        ]
    # Last: everything not matched above is an agentic site file (or a 404).
    routes.append(Mount("/", app=AgenticFiles(agentic_dir)))
    # Compress text responses: the page's scripts and styles shrink about 70%, and the
    # host does not compress them on its own.
    return Starlette(routes=routes, middleware=[Middleware(GZipMiddleware, minimum_size=1024)])


app = create_app()
