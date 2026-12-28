"""Runtime configuration from environment variables (documented in .env.example)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

log = logging.getLogger("xilab.config")

# Local development only: the Vite dev server / `vite preview` (:3000) and the
# agentic site served by the agentify-website skill's serve_site.mjs (:8080).
# In production the frontend is served from the same origin as the API (nginx
# proxies /api; the Space serves everything from one app), so CORS is not
# needed there at all; set CORS_ORIGINS only for a split-origin deploy.
DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
)


@dataclass(frozen=True)
class Settings:
    cors_origins: list[str]
    max_body_bytes: int
    rate_limit_per_minute: int
    log_level: str
    enable_docs: bool
    # POST /publish (backend/app/routers/publish.py)
    publish_enabled: bool = True
    publish_rate_limit_per_minute: int = 5
    publish_max_per_hour: int = 120
    publish_max_entries: int = 5000
    # POST /recommend's search (backend/app/routers/recommend.py). A small host
    # (a fraction of a CPU) cannot afford the full search: 0 candidates means
    # params.yaml's optimizer.ilp_n_candidates.
    recommend_candidates: int = 0
    recommend_swap_matrix: bool = True


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        log.warning("ignoring non-integer env var", extra={"var": name})
        return default
    return max(minimum, value)


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def parse_origins(raw: str | None) -> list[str]:
    """Comma-separated allowlist. Unset -> local dev origins. Empty string ->
    CORS disabled (same-origin only). "*" is honoured (no credentials are
    ever allowed, so it can't leak cookies) but logged as a warning."""
    if raw is None:
        return list(DEFAULT_CORS_ORIGINS)
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    if "*" in origins:
        log.warning("CORS_ORIGINS contains '*': any website may call this API from a browser")
        return ["*"]
    return origins


def load() -> Settings:
    return Settings(
        cors_origins=parse_origins(os.environ.get("CORS_ORIGINS")),
        max_body_bytes=_int("MAX_BODY_BYTES", 256 * 1024, minimum=1024),
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 0),
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        enable_docs=_bool("ENABLE_DOCS", True),
        publish_enabled=_bool("PUBLISH_ENABLED", True),
        publish_rate_limit_per_minute=_int("PUBLISH_RATE_LIMIT_PER_MINUTE", 5),
        publish_max_per_hour=_int("PUBLISH_MAX_PER_HOUR", 120),
        publish_max_entries=_int("PUBLISH_MAX_ENTRIES", 5000, minimum=1),
        recommend_candidates=_int("RECOMMEND_CANDIDATES", 0),
        recommend_swap_matrix=_bool("RECOMMEND_SWAP_MATRIX", True),
    )
