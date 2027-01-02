# Deploying XI-Lab

The live site, https://xi-lab-production-511621e9.up.railway.app/, is a Railway service
connected to this repository. Each merge to `master` rebuilds it from
`deploy/render/Dockerfile` (the service's `RAILWAY_DOCKERFILE_PATH` variable), which takes about a
minute and empties the public log. So a merge to `master` is a deployment, and needs the owner's
approval.

Nothing else deploys automatically. CD (`.github/workflows/cd.yml`) only builds and pushes images to
GHCR, on pushes to `master`, and the other hosts below are manual.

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

### Render (the whole product, one free web service)
`render.yaml` deploys the same one-container layout as the Hugging Face
Space (`/` agentic site, `/api` API, `/app/` React app) from
`deploy/render/Dockerfile`, on Render's free plan: 512 MB of memory and a
tenth of a CPU. Create it with **New > Blueprint** in the Render dashboard,
pointed at this repository; pushes to `master` then redeploy it.

**Artifacts.** They are not in Git, so the Dockerfile downloads them from the
GitHub release `artifacts-v3` (`xi-lab-artifacts.tar.gz`, the same files
`deploy/hf-space/build_space.sh` copies) and checks the archive's SHA-256.
After retraining, pack the files again, publish them as a new release, and
update `ARTIFACTS_URL` and `ARTIFACTS_SHA256` in the Dockerfile together:

```bash
{ for d in models metrics snapshots predictions; do find -L data/processed/$d -type f ! -name '*.tmp'; done
  find -L data/interim -type f \( -name lineups.parquet -o -name matches.parquet \); } | grep -v '\.latest-' | sort > files.txt
tar -czf xi-lab-artifacts.tar.gz -T files.txt && sha256sum xi-lab-artifacts.tar.gz
gh release create artifacts-v4 xi-lab-artifacts.tar.gz --title "Trained artifacts v4"
```

(`*.latest-*` files are caches a running API writes; it makes them again.)

**Fitting 512 MB and 0.1 CPU.** Measured locally (Windows working set):

| | Before | After |
|---|---|---|
| Peak while loading ratings and snapshots | ~890 MB | ~470 MB |
| Steady | ~430 MB | ~320 MB |
| CPU for one `GET /match/recommend` | 20-40 s | ~3.6 s |

- `artifacts._latest_by_player_file` reads the 551k-row snapshot and ratings
  tables a few columns at a time, keeping only each player's latest row, and
  returns Arrow's freed buffers. The result is identical (tests in
  `tests/unit/test_latest_by_player_file.py`); this applies everywhere.
- `RECOMMEND_CANDIDATES=8` simulates 8 swaps per step instead of 30, and
  `RECOMMEND_SWAP_MATRIX=false` skips the bench-by-XI swap table (about 80%
  of the simulations), so `swap_matrix` comes back empty and the XI Builder
  shows no swap suggestions. Only the Render Dockerfile sets these; the defaults are the full
  search.
- `GET /match/recommend` answers are kept in memory (`backend/app/services/pick_cache.py`)
  until the model or data files change, so a repeated pick is instant. With
  `RECOMMEND_WARM=true` (set in this Dockerfile, off by default) the server works out the
  picks the page suggests in the background after it starts. It skips this in a container
  with less than 768 MB, such as Render's free plan, which has no memory or CPU to spare.
- At 0.1 CPU, expect about 10 s to pick an XI and about 5 s to test a swap (on 31 December 2026 CI measured 8 to 11 s and 3 to 5 s in a container limited to 512 MB and 0.1 CPU; peak memory was 330 to 380 MiB).
  The free service sleeps after 15 idle minutes and takes about a minute to
  wake; the `/publish` log is lost on each restart.

### Hugging Face Space (the whole product, one container)

A Docker Space serves everything from one origin, `https://<user>-<space>.hf.space`:

| Path | Served by | Notes |
|---|---|---|
| `/` | `agentic/` (static) | The agentic site. It must be the root: conformance checkers look for `/agent-manifest.json` and `/.well-known/*` there. `agent-manifest.json`, `links.json`, `*.network.json`, `agent-mcp.json` and `.well-known/*.json` get `Access-Control-Allow-Origin: *`; nothing else does. |
| `/api/*` | `backend.app.main:app`, mounted unchanged | `agentic/config.js` uses `/api` on any origin except a local `serve_site.mjs` on :8080, where it calls `http://127.0.0.1:8000`. |
| `/app/*` | `frontend/dist`, built with `VITE_BASE=/app/` | Client routes such as `/app/results` fall back to `index.html`; a missing asset is a 404. |

The entry point is `backend/app/space.py` (`uvicorn backend.app.space:app
--port 7860`). `backend.app.main:app` is still the standalone API that CI,
the tests and docker compose use. The default frontend build (no
`VITE_BASE`) still serves at `/`. The API's rate limiter and security headers
match the path inside the `/api` mount.

**Image.** `deploy/hf-space/Dockerfile`: a node stage builds the frontend
with base `/app/`; the python stage follows `backend/Dockerfile` (python
3.11-slim, `libgomp1`, `backend/requirements.txt`), runs as uid 1000 (Hugging
Face's user) on port 7860, and copies `agentic/`, the frontend build and
`data/`. `deploy/hf-space/Dockerfile.dockerignore` limits `data/` to what the
API reads: `data/reference`, `data/processed` without the `_backup*` and
`_experimental` copies, and only `lineups.parquet` / `matches.parquet` from
`data/interim`. The `/publish` validation on the publish-hardening branch also
reads those line-up tables. Environment set in the image:

| Variable | Value |
|---|---|
| `PORT` | `7860` (`app_port` in the Space README) |
| `WEB_CONCURRENCY` | `1` |
| `FORWARDED_ALLOW_IPS` | `*`, with `--proxy-headers`, so the rate limiter sees client IPs behind Hugging Face's proxy. Any client can set `X-Forwarded-For`, so per-IP limits are best-effort. |
| `RATE_LIMIT_PER_MINUTE` | `60` |
| `ENABLE_DOCS` | `false` |
| `CORS_ORIGINS` | empty: everything is same-origin |
| `PUBLISH_ENABLED`, `PUBLISH_RATE_LIMIT_PER_MINUTE`, `PUBLISH_MAX_PER_HOUR`, `PUBLISH_MAX_ENTRIES` | `true`, `5`, `120`, `5000`. The publish-hardening branch reads these; older API versions ignore them. |

Override any of these under the Space's **Settings → Variables and secrets**.

**Storage is ephemeral.** `data/published/` (the `/publish` log) is writable
but lives in the container, so the log is lost on every restart, rebuild or
wake from sleep. That is acceptable for the challenge entry. To keep it, attach
persistent storage (paid) and point the log there.

**Sleep.** A Space on free CPU hardware sleeps after 48 hours without
traffic. The next visit wakes it by restarting the container, which takes a
while (not measured here; the app itself imports in about 6 s and loads the
models on first use). A checker that hits a sleeping Space can time out. If the site must stay up
until a deadline, open it at least every 48 hours, or move to paid hardware
and set the sleep time in the Space settings.

**Deploy (manual, owner only).** Docker is not needed locally; Hugging Face
builds the image.

1. On huggingface.co, create a Space: SDK **Docker**, template **Blank**,
   hardware **CPU basic** (free: 2 vCPU, 16 GB RAM, which covers the 2 GB the
   API needs).
2. Have the trained artifacts in `data/` in this checkout (see "Artifacts").
3. Assemble the Space repository. It copies the tracked source, the
   artifacts, the Space `README.md` (with the YAML front matter Hugging Face
   reads), `Dockerfile`, `.dockerignore` and a `.gitattributes` that puts
   `*.parquet`, `*.lgb`, `*.npy`, `*.pkl` and any file of 5 MB or more in Git
   LFS. Hugging Face rejects files over 10 MB that are not in LFS; the script
   fails if there is one. It never commits or pushes.
   ```bash
   deploy/hf-space/build_space.sh ../xi-lab-space    # bash or Git Bash
   ```
   Measured on the current artifacts: 286 files, 170 MB, 163 MB of it in 19
   LFS files. The largest file is `snapshots/t20/male/snapshots.parquet` at
   80 MB.
4. Push it (needs `git-lfs`; the script prints these with your path):
   ```bash
   hf auth login --add-to-git-credential   # paste a write token when asked
   cd ../xi-lab-space
   git init -b main
   git remote add origin https://huggingface.co/spaces/<user>/<space>
   git fetch origin && git reset --soft origin/main
   git lfs install
   git add -A
   git commit -m "Deploy XI-Lab"
   git push origin main
   ```
   Alternatively, `git clone` the Space first and pass the clone to
   `build_space.sh`, which keeps its `.git`. Then skip the `init`, `remote`
   and `fetch` lines.
5. Follow the build under **Logs**. Then check
   `https://<user>-<space>.hf.space/api/ready` (200, `t20/male` listed under
   `simulation_available_for`), `/agent-manifest.json` (with
   `access-control-allow-origin: *`), `/` and `/app/`. Then run the
   conformance check against the public URL:
   `node conformance/check_site.mjs https://<user>-<space>.hf.space/`.

To redeploy, run steps 3 to 5 again on the same folder. The script replaces
everything except `.git`.

**Test it locally without Docker:**
```bash
cd frontend && VITE_BASE=/app/ npm run build && cd ..   # Git Bash: prefix MSYS_NO_PATHCONV=1
CORS_ORIGINS= RATE_LIMIT_PER_MINUTE=60 ENABLE_DOCS=false \
  uvicorn backend.app.space:app --port 7860
```
CI builds this image without artifacts and smoke-tests it: `/api/ready`
answers 503, and the site, `/app/` and the CORS headers work.

## Shared demo model (optional)

The Selection Room's agents normally run on the visitor's own AI key. With
`DEMO_LLM_API_KEY` set, they run on the site's key instead, so a visitor (a judge,
say) can try them without one (`backend/app/routers/demo_llm.py`):

- `/agent-manifest.json` is served with `/api/demo-llm/v1` as the default router,
  marked `publisher_funded` (`backend/app/space.py`). The page calls it with no key.
  Without the variable the file is served as built.
- The route passes requests on to `DEMO_LLM_BASE_URL` (Groq by default) with the
  site's key. It takes only the Selection Room's own requests (its rules in the system
  message, its own tools), from its own pages, and the server picks the model and caps
  the reply. The key is never logged or sent to the browser, and account ids in the
  provider's error text are removed.
- Limits: `DEMO_LLM_VISITOR_PER_MINUTE` (20) and `DEMO_LLM_VISITOR_PER_DAY` (60)
  requests per visitor IP (the last `X-Forwarded-For` entry, which the host's proxy
  adds), and `DEMO_LLM_PER_DAY` (600) for the site. They are in memory and reset on a
  restart. Most chat messages are one or two requests; a longer meeting between the agents
  takes more.
- When the allowance is used up, the visitor reads that and how to go on: add their
  own key in ⚙ AI model settings. A visitor's own key always goes to their provider,
  never to this route.
- The provider's limits still apply, to the whole site at once. On Groq's free tier
  that is 8,000 tokens a minute and about 100 requests a day per model. When a model
  reaches either limit it rests, and the next of `DEMO_LLM_MODELS` answers at once
  (by default `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`). When
  all three are resting, the server holds the first request of a turn for up to 20 seconds and
  then sends it on. Otherwise the page shows a countdown and continues by itself: several long
  turns in one minute still do that. A paid tier raises both limits.

**Railway.** In the service's **Variables**, add `DEMO_LLM_API_KEY` with the key as
its value, then deploy the change Railway offers. Remove the
variable to turn the shared model off.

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
- [ ] `DEMO_LLM_API_KEY` set in the host's secret settings if the shared demo
      model should be on, and never in a file.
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
