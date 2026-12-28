# syntax=docker/dockerfile:1
#
# XI-Lab as one container for a Hugging Face Docker Space (port 7860):
#
#   /        the agentic site (agentic/)
#   /api/*   the API (backend.app.main:app, unchanged routes)
#   /app/*   the React frontend, built with base /app/
#
# served by one uvicorn process: backend.app.space:app.
#
# Build context: the Space repository that deploy/hf-space/build_space.sh
# assembles (it copies this file to the root as Dockerfile), or this
# repository's root:
#   docker build -f deploy/hf-space/Dockerfile -t xi-lab-space .
# deploy/hf-space/Dockerfile.dockerignore applies to the second form.
#
# The trained artifacts under data/ are copied if present. Without them
# (a fresh clone, CI) the image still builds and serves the site, and
# /api/ready answers 503, as the `runtime` API image does.

FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# The agentic site owns "/" on the Space, so the React app lives under /app/.
ENV VITE_BASE=/app/
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app \
    PORT=7860 \
    WEB_CONCURRENCY=1 \
    FORWARDED_ALLOW_IPS=* \
    RATE_LIMIT_PER_MINUTE=60 \
    ENABLE_DOCS=false \
    CORS_ORIGINS= \
    LOG_LEVEL=INFO \
    PUBLISH_ENABLED=true \
    PUBLISH_RATE_LIMIT_PER_MINUTE=5 \
    PUBLISH_MAX_PER_HOUR=120 \
    PUBLISH_MAX_ENTRIES=5000
# PUBLISH_*: read by the /publish hardening (branch publish-hardening);
# ignored by API versions without it. That code validates published XIs
# against data/interim/<fmt>/<gender>/lineups.parquet, copied below.

# libgomp1: the OpenMP runtime LightGBM's wheel links against; python:slim
# doesn't ship it, and without it `import lightgbm` fails at startup.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --upgrade pip setuptools wheel \
    && pip install -r backend/requirements.txt

# Hugging Face runs Space containers as uid 1000.
RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin user

COPY params.yaml ./
COPY ml/ ./ml/
COPY backend/ ./backend/
COPY agentic/ ./agentic/
COPY --from=frontend /src/frontend/dist/ ./frontend/dist/
# data/reference (in Git) plus, when present, data/processed and the
# line-up/match tables from data/interim. See Dockerfile.dockerignore.
COPY data/ ./data/

# data/published (the /publish log) is the only path the app writes to.
# Space storage is ephemeral: the log is lost when the Space restarts or
# rebuilds (docs/DEPLOYMENT.md, "Hugging Face Space").
# Save each player's latest ratings and feature row beside the 551k-row
# histories, so a cold start reads small files instead of cutting the
# histories down (about 145 MB each, on a 512 MB host). The API checks each
# saved file against its source and cuts the source down itself if they differ.
RUN python -m backend.app.services.precompute

RUN mkdir -p /app/data/published \
    && chown 1000:1000 /app/data/published

USER 1000
EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD ["python", "-c", "import os,sys,urllib.request; u='http://127.0.0.1:%s/api/health' % os.environ.get('PORT','7860'); sys.exit(0 if urllib.request.urlopen(u, timeout=4).status == 200 else 1)"]

# FORWARDED_ALLOW_IPS=*: the Space sits behind Hugging Face's proxy, so the
# client IP the rate limiter keys on comes from X-Forwarded-For.
CMD ["sh", "-c", "exec uvicorn backend.app.space:app --host 0.0.0.0 --port ${PORT:-7860} --workers ${WEB_CONCURRENCY:-1} --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\" --no-server-header --no-access-log"]
