"""XI-Lab FastAPI application — context-aware cricket team selection engine."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app import config, middleware
from backend.app.routers import (
    compare,
    demo_llm,
    live,
    match,
    player,
    predict,
    publish,
    recommend,
    results,
    simulate,
    teams,
)
from backend.app.services import artifacts

settings = config.load()
middleware.configure_logging(settings.log_level)
publish.configure(settings)
demo_llm.configure(settings)
recommend.configure(settings)
if settings.recommend_warm:
    match.warm_suggested()

app = FastAPI(
    title="XI-Lab",
    description="Context-aware cricket team selection engine",
    version="0.3.0",
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url="/redoc" if settings.enable_docs else None,
    openapi_url="/openapi.json" if settings.enable_docs else None,
)

# Order: the last-added middleware is the outermost. Request logging wraps
# everything; security headers are applied to every response, including
# CORS preflights, 413s and 429s; CORS answers preflights before the body
# limit and rate limiter see them.
app.add_middleware(
    middleware.RateLimitMiddleware,
    per_minute=settings.rate_limit_per_minute,
    paths=middleware.COMPUTE_PATHS,
)
app.add_middleware(middleware.BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
        max_age=600,
    )
app.add_middleware(middleware.SecurityHeadersMiddleware)
app.add_middleware(middleware.RequestLogMiddleware)
middleware.install_exception_handlers(app)

app.include_router(recommend.router, prefix="/recommend", tags=["selection"])
app.include_router(simulate.router, prefix="/simulate", tags=["simulation"])
app.include_router(compare.router, prefix="/compare", tags=["simulation"])
app.include_router(predict.router, prefix="/predict", tags=["simulation"])
app.include_router(match.router, prefix="/match", tags=["simulation"])
app.include_router(player.router, prefix="/player", tags=["players"])
app.include_router(live.router, prefix="/live", tags=["live"])
app.include_router(results.router, prefix="/results", tags=["evaluation"])
app.include_router(teams.router, prefix="/teams", tags=["teams"])
app.include_router(publish.router, prefix="/publish", tags=["publish"])
app.include_router(demo_llm.router, prefix="/demo-llm", tags=["demo"])


@app.get("/health", tags=["ops"])
def health() -> dict:
    """Liveness: the process is up. Cheap; touches no artifacts."""
    return {"status": "ok", "version": app.version}


@app.get("/ready", tags=["ops"])
def ready():
    """Readiness: which artifacts are loaded/available, per format/gender,
    with model versions (content hash prefix + timestamp, never paths).
    503 when no match model is available at all, so a load balancer won't
    route traffic to an instance that can only serve errors."""
    from fastapi.responses import JSONResponse

    info = artifacts.readiness()
    ok = bool(info["simulation_available_for"]) and info["player_reference"]
    body = {"status": "ready" if ok else "unavailable", "version": app.version, **info}
    return JSONResponse(body, status_code=200 if ok else 503)
