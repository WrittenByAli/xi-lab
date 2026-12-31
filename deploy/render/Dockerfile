# syntax=docker/dockerfile:1
#
# XI-Lab as one container for a Render free web service (512 MB, 0.1 CPU):
#
#   /        the agentic site (agentic/)
#   /api/*   the API (backend.app.main:app, unchanged routes)
#   /app/*   the React frontend, built with base /app/
#
# served by one uvicorn process: backend.app.space:app. The same layout as
# deploy/hf-space/Dockerfile, with two differences:
#
# 1. Render builds from this GitHub repository, where the trained artifacts
#    are not tracked (they are gitignored). They come from a release asset
#    instead, checked against a SHA-256 before use.
# 2. The XI search is slimmed for a tenth of a CPU (RECOMMEND_* below), and
#    glibc is held to two malloc arenas, so the process stays under 512 MB.
#
# Build from the repository root:
#   docker build -f deploy/render/Dockerfile -t xi-lab-render .

FROM python:3.11-slim AS artifacts
# Update both together when the artifacts are retrained (docs/DEPLOYMENT.md,
# "Render").
ARG ARTIFACTS_URL=https://github.com/WrittenByAli/xi-lab/releases/download/artifacts-v3/xi-lab-artifacts.tar.gz
ARG ARTIFACTS_SHA256=a994b9737f8496a27282c92d0abca38ab88cda722c9dbda7f43764b6a6dacf6e
WORKDIR /out
RUN python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/a.tgz')" "$ARTIFACTS_URL" \
    && echo "$ARTIFACTS_SHA256  /tmp/a.tgz" | sha256sum -c - \
    && tar -xzf /tmp/a.tgz -C /out \
    && rm /tmp/a.tgz \
    && test -d /out/data/processed/models

FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# The agentic site owns "/", so the React app lives under /app/.
ENV VITE_BASE=/app/
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app \
    PORT=10000 \
    WEB_CONCURRENCY=1 \
    FORWARDED_ALLOW_IPS=* \
    RATE_LIMIT_PER_MINUTE=60 \
    ENABLE_DOCS=false \
    CORS_ORIGINS= \
    LOG_LEVEL=INFO \
    PUBLISH_ENABLED=true \
    PUBLISH_RATE_LIMIT_PER_MINUTE=5 \
    PUBLISH_MAX_PER_HOUR=120 \
    PUBLISH_MAX_ENTRIES=5000 \
    RECOMMEND_CANDIDATES=8 \
    RECOMMEND_SWAP_MATRIX=false \
    RECOMMEND_WARM=true \
    MALLOC_ARENA_MAX=2

# libgomp1: the OpenMP runtime LightGBM's wheel links against.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --upgrade pip setuptools wheel \
    && pip install -r backend/requirements.txt

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin user

COPY params.yaml ./
COPY ml/ ./ml/
COPY backend/ ./backend/
COPY agentic/ ./agentic/
COPY data/reference/ ./data/reference/
COPY --from=artifacts /out/data/ ./data/
COPY --from=frontend /src/frontend/dist/ ./frontend/dist/

# data/published (the /publish log) is the only path the app writes to.
# Render's free disk is ephemeral: the log is lost on every restart.
# Save each player's latest ratings and feature row beside the 551k-row
# histories, so a cold start reads small files instead of cutting the
# histories down (about 145 MB each, on a 512 MB host). The API checks each
# saved file against its source and cuts the source down itself if they differ.
RUN python -m backend.app.services.precompute

RUN mkdir -p /app/data/published \
    && chown 1000:1000 /app/data/published

USER 1000
EXPOSE 10000

# FORWARDED_ALLOW_IPS=*: Render's proxy sets X-Forwarded-For, which the rate
# limiter keys on. Render checks readiness at /api/ready (render.yaml).
CMD ["sh", "-c", "exec uvicorn backend.app.space:app --host 0.0.0.0 --port ${PORT:-10000} --workers ${WEB_CONCURRENCY:-1} --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\" --no-server-header --no-access-log"]
