"""Runtime configuration from environment variables (documented in .env.example)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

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

# The shared demo model's order of preference. Each has its own allowance at the provider,
# so a limit on one hands over to the next.
DEMO_LLM_MODELS = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b")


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
    # (a fraction of a CPU) cannot afford the full search: this many swaps are simulated per step,
    # and 0 means params.yaml's optimizer.n_trials.
    recommend_candidates: int = 0
    recommend_swap_matrix: bool = True
    # Pick the Selection Room's suggested matches in the background after startup.
    recommend_warm: bool = False
    # The shared demo model (backend/app/routers/demo_llm.py): the Selection Room's
    # agents run on this server's key, so a visitor needs none. Off when the key is unset.
    # The key is a server setting only: never logged, never sent to the browser.
    demo_llm_api_key: str = field(default="", repr=False)
    demo_llm_base_url: str = "https://api.groq.com/openai/v1"
    demo_llm_models: tuple[str, ...] = DEMO_LLM_MODELS
    demo_llm_visitor_per_minute: int = 20
    demo_llm_visitor_per_day: int = 60
    demo_llm_per_day: int = 600
    demo_llm_max_completion_tokens: int = 2048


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
        recommend_warm=_bool("RECOMMEND_WARM", False),
        demo_llm_api_key=os.environ.get("DEMO_LLM_API_KEY", "").strip(),
        demo_llm_base_url=(
            os.environ.get("DEMO_LLM_BASE_URL", "").strip().rstrip("/")
            or "https://api.groq.com/openai/v1"
        ),
        demo_llm_models=tuple(
            m.strip() for m in os.environ.get("DEMO_LLM_MODELS", "").split(",") if m.strip()
        )
        or DEMO_LLM_MODELS,
        demo_llm_visitor_per_minute=_int("DEMO_LLM_VISITOR_PER_MINUTE", 20, minimum=1),
        demo_llm_visitor_per_day=_int("DEMO_LLM_VISITOR_PER_DAY", 60, minimum=1),
        demo_llm_per_day=_int("DEMO_LLM_PER_DAY", 600, minimum=1),
        demo_llm_max_completion_tokens=_int("DEMO_LLM_MAX_COMPLETION_TOKENS", 2048, minimum=256),
    )
