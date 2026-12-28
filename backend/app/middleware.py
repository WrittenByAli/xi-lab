"""Cross-cutting HTTP concerns: structured logging, error handling, security
headers, request-size limit and an optional per-client rate limit.

All are pure ASGI middleware (no BaseHTTPMiddleware), so they don't buffer
responses or break streaming.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import uuid
from collections import deque

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.app.services.artifacts import ArtifactUnavailableError

log = logging.getLogger("xilab.http")

# CPU-heavy endpoints the optional rate limiter applies to. "/match/" is the
# GET versions of /recommend, /predict and /compare (routers/match.py).
COMPUTE_PATHS = ("/simulate", "/compare", "/predict", "/recommend", "/publish", "/match/")

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message"}


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Only fields passed explicitly via `extra`
    are added: request bodies, query strings and headers are never logged."""

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS and not k.startswith("_"):
                out[k] = v
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger("xilab")
    if any(getattr(h, "_xilab", False) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._xilab = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(getattr(logging, level, logging.INFO))
    root.propagate = False


def route_path(scope) -> str:
    """The request path relative to where this app is mounted.

    When the API is mounted under a prefix (backend/app/space.py mounts it at
    /api), Starlette keeps the full path in scope["path"] and puts the prefix
    in scope["root_path"]. Path-based checks must strip it, or "/api/simulate"
    would never match "/simulate"."""
    path = scope.get("path", "")
    root = scope.get("root_path", "")
    if root and path.startswith(root) and (len(path) == len(root) or path[len(root)] == "/"):
        return path[len(root) :] or "/"
    return path


def _client_ip(scope) -> str:
    client = scope.get("client")
    return client[0] if client else "unknown"


class RequestLogMiddleware:
    """Assigns a request id (X-Request-ID, echoed back) and logs method,
    path, status and duration for each request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["request_id"] = rid
        start = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            log.info(
                "request",
                extra={
                    "request_id": rid,
                    "method": scope.get("method"),
                    "path": scope.get("path"),
                    "status": status["code"],
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                },
            )


_SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-site"),
    (b"permissions-policy", b"geolocation=(), camera=(), microphone=()"),
    # JSON API: nothing should ever be rendered/executed from a response.
    # /docs needs inline scripts + a CDN, so it's exempted below.
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"cache-control", b"no-store"),
    # Browsers ignore this over plain http, so local runs are unaffected.
    (b"strict-transport-security", b"max-age=15552000"),
]


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = route_path(scope)
        is_docs = path in ("/docs", "/redoc") or path.startswith("/docs/")

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {k.lower() for k, _ in headers}
                for k, v in _SECURITY_HEADERS:
                    if is_docs and k == b"content-security-policy":
                        continue
                    if k not in present:
                        headers.append((k, v))
            await send(message)

        await self.app(scope, receive, send_wrapper)


async def _send_json(send, status: int, body: dict, extra_headers=()) -> None:
    payload = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
                *extra_headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})


class BodySizeLimitMiddleware:
    """413 for request bodies over `max_bytes`, whether declared via
    Content-Length or streamed (chunked) — the stream is counted as it is
    read, so an oversized body is never fully buffered."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        for k, v in scope.get("headers", []):
            if k == b"content-length":
                try:
                    declared = int(v)
                except ValueError:
                    return await _send_json(send, 400, {"detail": "Invalid Content-Length"})
                if declared > self.max_bytes:
                    return await _send_json(send, 413, self._detail())
        received = 0
        state = {"rejected": False, "started": False}

        async def guarded_send(message):
            if state["rejected"]:
                return  # we already answered 413; drop the app's response
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        async def limited_receive():
            nonlocal received
            if state["rejected"]:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes and not state["started"]:
                    # Answer now and tell the app the client went away, so it
                    # stops reading. (Raising here would be caught by
                    # FastAPI's body parser and turned into a 400.)
                    await _send_json(send, 413, self._detail())
                    state["rejected"] = True
                    return {"type": "http.disconnect"}
            return message

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not state["rejected"]:
                raise

    def _detail(self) -> dict:
        return {"detail": f"Request body too large (limit {self.max_bytes} bytes)"}


class SlidingWindowLimiter:
    """At most `limit` hits per key in any `window` seconds; limit <= 0 means
    unlimited. In-memory and per process. Thread-safe."""

    def __init__(self, limit: int, window: float = 60.0, max_keys: int = 10_000):
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, now: float | None = None) -> int | None:
        """Record a hit for `key`. Returns None when allowed, else the number
        of seconds to wait (for Retry-After); a refused hit is not recorded."""
        if self.limit <= 0:
            return None
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            q.append(now)
            if len(self._hits) > self.max_keys:  # bound memory under IP churn
                for k in [k for k, v in self._hits.items() if not v][: self.max_keys // 2]:
                    del self._hits[k]
        return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RateLimitMiddleware:
    """Sliding-window limit of `per_minute` requests per client IP on the
    compute-heavy paths. Disabled when per_minute == 0 (the default).

    Per-process and in-memory: with N workers the effective limit is N x
    per_minute, and it resets on restart. Behind a proxy, run uvicorn with
    --proxy-headers so the client IP is the real one, not the proxy's.
    """

    def __init__(self, app, per_minute: int, paths=COMPUTE_PATHS):
        self.app = app
        self.per_minute = per_minute
        self.paths = tuple(paths)
        self._limiter = SlidingWindowLimiter(per_minute, 60.0)

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or self.per_minute <= 0
            or scope.get("method") == "OPTIONS"
            or not route_path(scope).startswith(self.paths)
        ):
            return await self.app(scope, receive, send)
        retry = self._limiter.hit(_client_ip(scope))
        if retry is not None:
            return await _send_json(
                send,
                429,
                {"detail": "Too many requests; slow down."},
                extra_headers=[(b"retry-after", str(retry).encode())],
            )
        await self.app(scope, receive, send)


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ArtifactUnavailableError)
    async def _artifact_unavailable(request: Request, exc: ArtifactUnavailableError):
        return JSONResponse(status_code=503, content={"detail": exc.public_message})

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        # FastAPI's default echoes every offending input back ("input": ...),
        # which for a 1 MB string means a 1 MB error response. Keep the
        # location/message/type, drop the echoed input.
        errors = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        rid = request.scope.get("state", {}).get("request_id")
        log.error(
            "unhandled error",
            exc_info=exc,
            extra={"request_id": rid, "path": request.url.path},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": rid},
        )
