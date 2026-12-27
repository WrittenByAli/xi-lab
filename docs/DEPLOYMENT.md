# Deploying XI-Lab

Nothing in this repository deploys automatically to a hosting platform. CD
(`.github/workflows/cd.yml`) only builds and pushes images to GHCR, and only
on pushes to `master`. Every deployment step below is manual and needs the
owner's approval.

## Components

| Component | What it is | Port |
|---|---|---|
| API | FastAPI + uvicorn, `backend/Dockerfile` | 8000 |
| Frontend | Vite build served by nginx, `frontend/Dockerfile`; nginx proxies `/api` to the API | 80 |
| Artifacts | Trained models and data tables under `data/`, which is **not in Git** | — |

## Artifacts (the deployment's hard dependency)

The API reads these files. They are DVC-tracked (see `dvc.yaml`), but **this
repository has no DVC remote configured**, so `dvc pull` cannot fetch them.
They exist only where the pipeline was run. Until a remote is set up, copy
them from a machine that has them.

| Path | Needed for | If missing |
|---|---|---|
| `data/reference/player_meta.csv`, `venue_map.csv` (in Git) | names, search, venues | `/ready` 503 |
| `data/processed/models/match/{fmt}_{gender}/` (metadata.json, weights, state.json, name map) | calibrated win probability: `/predict` and the `model` blocks on `/simulate` and `/compare` | `/predict` 503; simulate/compare still work, without `model` |
| `data/processed/models/ball/model_{fmt}_{gender}.lgb` and `data/processed/metrics/ball_{fmt}_{gender}.json` | `/simulate`, `/compare`, opponent-aware `/recommend` | 503 for that format/gender |
| `data/processed/models/ability/{gender}/ratings[_{fmt}].parquet` | squad ratings, profiles | players come back unrated (`rated: false`) |
| `data/processed/snapshots/{fmt}/{gender}/snapshots.parquet` | per-player model features | model runs with missing features (less accurate) |
| `data/interim/{fmt}/{gender}/{lineups,matches}.parquet` | `/teams`, squads, venues | empty lists / 404 |
| `data/processed/metrics/*.json` | `/results*` | empty metrics |
| `data/processed/predictions/{fmt}_predictions.json` | `/live` | empty list |

Today only **T20 men** has a trained ball model, so `/simulate`, `/compare`
and opponent-aware `/recommend` refuse other combinations with an explicit 503.
The calibrated match-outcome model exists for T20 men, T20 women, ODI men and
ODI women, so `/predict` serves all four. Its `state.json` holds the
walk-forward ratings as of the last match in the data. Re-run
`ml/experiments/train_final.py` as new matches arrive, or predictions slowly
go stale.

Artifacts are cached per process and **reloaded automatically when a file's
mtime or size changes**, so replacing a file needs no restart. Replace files
atomically (write to a temporary file, then rename) so a request never reads
a half-written file. A corrupt file gives a 503 and is retried on the next
request.

`/ready` reports which combinations work, with a model version (a sha256
prefix and timestamp) and no paths.

## Environment variables

See `.env.example` for the full list with defaults. The ones that matter in
production:

| Variable | Production value |
|---|---|
| `CORS_ORIGINS` | Empty when the UI is same-origin behind nginx. Otherwise the exact frontend origin(s). Never `*`. |
| `ENABLE_DOCS` | `false` |
| `RATE_LIMIT_PER_MINUTE` | e.g. `60` (per IP, per worker) |
| `WEB_CONCURRENCY` | `1` per 2 GB of RAM |
| `FORWARDED_ALLOW_IPS` | `*` only behind a trusted proxy (Fly, Render, nginx) |
| `MAX_BODY_BYTES` | default 262144 |
| `LOG_LEVEL` | `INFO` |

## Images

`backend/Dockerfile` has two targets:

- `runtime` (the default; this is what CI/CD builds) contains code and
  reference data only. Mount artifacts at `/app/data` (read-only), plus a
  writable `/app/data/published` for the `/publish` log.
- `bundled` adds `data/processed` and the line-up/match tables. Build it on a
  machine that has the artifacts:
  `docker build -f backend/Dockerfile --target bundled -t xi-lab-api:bundled .`

Both run as the non-root user `xilab` (uid 10001), install `libgomp1`
(LightGBM needs it at import time; it is missing from python:slim), run one
uvicorn worker by default, and have a liveness `HEALTHCHECK` on `/health`.

## Options

### docker compose (single host)
```bash
# artifacts present in ./data
docker compose up --build                      # dev-ish: API :8000, UI :3000
docker compose -f docker-compose.prod.yml up -d  # prebuilt images, limits, read-only FS
```
The prod compose file mounts `./data` read-only, uses a named volume for
`data/published`, gates the frontend on the API's `/ready` healthcheck, sets
`read_only: true` and `no-new-privileges`, and defaults `ENABLE_DOCS=false`
and `RATE_LIMIT_PER_MINUTE=60`.

### Fly.io (API)
`fly.toml` builds the `bundled` target from your local context (so the
artifacts must be in `./data`), checks `/ready`, and requests a 2 GB VM.
Measured: about 0.35 GB RSS steady and about 0.9 GB peak while loading. The
previous 1 GB VM left no headroom. Set `CORS_ORIGINS` to the frontend's URL.
`fly deploy` is a manual step.

### Render
`render.yaml` builds from Git, which has no artifacts, so the resulting API
fails `/ready` (by design) until artifacts are provided. Options: deploy a
prebuilt `bundled` image from a registry, or attach a disk and copy the
artifacts onto it. **Known blocker:** `frontend/nginx.conf` proxies to
`http://api:8000`, a docker-compose hostname that doesn't exist on Render,
so the Render frontend can't reach the API until that target is
configurable (frontend-owned).

## Health checks

| Endpoint | Use | 200 when |
|---|---|---|
| `/health` | liveness (container `HEALTHCHECK`, restart policy) | the process responds |
| `/ready` | readiness (load balancer, `depends_on`, Fly/Render checks) | ≥1 match model loads and the reference data exists |

## Logging

Each request produces one JSON line on stdout: `ts`, `level`, `request_id`,
`method`, `path` (no query string), `status`, `duration_ms`. Errors add the
traceback server-side only; the client gets `{"detail": "Internal server
error", "request_id": ...}`. Request bodies and headers are never logged.
uvicorn's own access log (which includes query strings) is turned off in the
image (`--no-access-log`).

## Performance (measured on the dev machine, Windows, real T20 artifacts; other jobs were running)

| Endpoint | p50 | p95 |
|---|---|---|
| `GET /teams/{team}/squad` | 36 ms | 47 ms |
| `GET /player/{id}` | 9 ms | 13 ms |
| `POST /simulate` (5,000 sims) | 0.96 s | 2.7 s |
| `POST /compare` (10,000 sims) | 2.7 s | 3.7 s |
| `POST /recommend`, no opponent | 30 ms | 39 ms |
| `POST /recommend`, with opponent (16-player squad) | 5.6 s | 6.3 s |

Cold start: about 5.6 s to import the app, plus about 1.5 s for the first
simulation (model and snapshot load). All endpoints are synchronous and
CPU-bound, so one worker serves a few concurrent simulations at a time. Scale
out with more instances, not with threads.

## Deployment checklist

- [ ] Artifacts for every combination you plan to serve are on the host or in
      the image. `/ready` lists them under `simulation_available_for`.
- [ ] `CORS_ORIGINS` set (empty for same-origin), never `*`.
- [ ] `ENABLE_DOCS=false`, `RATE_LIMIT_PER_MINUTE` > 0, `FORWARDED_ALLOW_IPS`
      matches your proxy.
- [ ] Memory ≥ 2 GB per worker; `WEB_CONCURRENCY` sized to match.
- [ ] `/app/data/published` writable (or `/publish` disabled), everything
      else read-only.
- [ ] Platform health check on `/ready`; container liveness on `/health`.
- [ ] `pip-audit -r backend/requirements.txt` and
      `cd frontend && npm audit --omit=dev` reviewed (see docs/SECURITY.md).
- [ ] `pytest tests/` green on the release commit.
- [ ] Frontend's API proxy target points at the real API host.
- [ ] TLS terminated at the platform/proxy (`force_https` on Fly).
- [ ] Record the release: image tag (git sha) plus the `model_version` from `/ready`.

## Rollback

- **Code:** redeploy the previous image tag. CD tags every image with the
  git sha as well as `latest`, so pin `API_TAG=<sha>` in
  `docker-compose.prod.yml`, use `fly deploy --image ghcr.io/...:<sha>`, or
  use Render's "rollback to previous deploy".
- **Model/data:** artifacts are hot-reloaded, so put the previous files back
  (atomic rename) and check `/ready`'s `model_version`. Keep the previous
  artifact set next to the new one until the release is confirmed.
- Never roll a model forward and back without recording the `model_version`.
  Published predictions embed a full-file `model_hash`.
