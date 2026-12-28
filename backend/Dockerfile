# syntax=docker/dockerfile:1
#
# XI-Lab API image. Two targets:
#
#   runtime  (default)  code + reference data only. Model/data artifacts are
#                       mounted at runtime (docker-compose mounts ./data).
#   bundled             runtime + data/processed and the line-up/match tables
#                       from data/interim baked in, for hosts without volumes.
#                       Needs those artifacts in the build context:
#                       docker build -f backend/Dockerfile --target bundled .
#
# Build context is the repo root.

FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app

# libgomp1: the OpenMP runtime LightGBM's wheel links against; python:slim
# doesn't ship it, and without it `import lightgbm` fails at startup.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
# Upgrade the image's pip/setuptools first (the bundled versions have
# known advisories; pip-audit flags them in the base image).
RUN pip install --upgrade pip setuptools wheel \
    && pip install -r backend/requirements.txt

COPY params.yaml ./
COPY ml/ ./ml/
COPY backend/ ./backend/
COPY data/reference/ ./data/reference/

# Non-root runtime user. data/published is the only path the API writes to
# (the /publish log); everything else is read-only.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin xilab \
    && mkdir -p /app/data/published \
    && chown xilab /app/data/published

EXPOSE 8000

# Liveness only: /ready (artifact availability) is for the platform's
# readiness/health check, see docs/DEPLOYMENT.md.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os,sys,urllib.request; u='http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'); sys.exit(0 if urllib.request.urlopen(u, timeout=4).status == 200 else 1)"]

# One worker by default: each worker holds its own copy of the artifacts
# (~0.5-0.9 GB). PORT is honoured for platforms that inject it.
# FORWARDED_ALLOW_IPS: set to "*" only behind a trusted proxy (Fly/Render),
# so X-Forwarded-For is believed for client IPs (used by the rate limiter).
CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1} --proxy-headers --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-127.0.0.1} --no-server-header --no-access-log"]

FROM base AS bundled
COPY data/processed/ ./data/processed/
COPY data/interim/ ./data/interim/
# Save each player's latest ratings and feature row beside the 551k-row
# histories, so a cold start reads small files instead of cutting the
# histories down (about 145 MB each, on a 512 MB host). The API checks each
# saved file against its source and cuts the source down itself if they differ.
RUN python -m backend.app.services.precompute
USER xilab

FROM base AS runtime
USER xilab
