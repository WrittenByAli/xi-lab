# XI-Lab security review (backend, deployment, CI)

Scope: the API (`backend/`), the optimiser it calls, the container, compose
and platform configs, and the GitHub workflows. Frontend source was out of
scope apart from `npm audit` and the nginx config.

## Summary

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | Unbounded inputs: `n_sims` up to any value (0 or negative gave a 500), unbounded squad size and string lengths, NaN/inf ratings accepted, duplicate players accepted | High (DoS / wrong results) | **Fixed**: pydantic bounds and enums (docs/API.md), 413 body limit |
| 2 | `/player/search` passed user input to pandas as a **regex**: `((` gave a 500, and crafted patterns could backtrack catastrophically (ReDoS) | High | **Fixed**: literal match, `q` ≤ 100 chars |
| 3 | CORS default `*` (with all methods and headers) | Medium | **Fixed**: env-driven allowlist; defaults to the local dev origins; credentials never allowed; `*` logged as a warning |
| 4 | Workflow script injection: `publish_prediction.yml` interpolated `${{ github.event.inputs.* }}` straight into `run:` shell | Medium (needs write access to dispatch) | **Fixed**: inputs passed via `env`, validated, quoted; `choice` inputs for enums; explicit `permissions` |
| 5 | No `permissions:` blocks in workflows (default token scope) | Medium | **Fixed**: least privilege in every workflow |
| 6 | Container ran as root; no healthcheck; whole research stack (mlflow, dvc, pymc, shap...) installed in the API image | Medium | **Fixed**: non-root uid 10001, `HEALTHCHECK`, runtime-only `backend/requirements.txt`; prod compose is read-only with `no-new-privileges` |
| 7 | `fly.toml` `[[statics]]` published `/app/data/reference` (the full player reference table) at `/data` | Low | **Fixed**: removed |
| 8 | Validation errors echoed the full offending input back (a 1 MB string meant a 1 MB 422) | Low | **Fixed**: errors return loc/msg/type only |
| 9 | Unhandled errors: plain-text 500, nothing logged with context | Low | **Fixed**: JSON 500 with `request_id`, traceback logged server-side only |
| 10 | No security headers | Low | **Fixed**: `nosniff`, `X-Frame-Options: DENY`, CSP `default-src 'none'` (except `/docs`), `Referrer-Policy`, CORP, `Permissions-Policy`, `Cache-Control: no-store` on every response (including 413/429/preflight); uvicorn `Server` header off |
| 11 | No rate limiting on CPU-heavy endpoints | Medium | **Added, off by default**: `RATE_LIMIT_PER_MINUTE` (per IP, per worker, in-memory). For multi-instance deployments, enforce at the edge instead. |
| 12 | `make serve` bound `0.0.0.0` with `--reload` | Low | **Fixed**: 127.0.0.1 |
| 13 | `/publish` is an unauthenticated public write endpoint (append-only, capped at 5,000 entries) | Medium | **Mitigated, auth still absent** (the site is browser-only with no accounts). Strict input: unknown fields refused, enums, length caps, no control/bidi characters or `<`/`>`, and the team, opponent and all 11 names must exist in the line-up data, so made-up values get a 422 and never reach the log. Per-IP limit on POST (`PUBLISH_RATE_LIMIT_PER_MINUTE`, default 5, junk requests counted), global cap on new entries (`PUBLISH_MAX_PER_HOUR`, default 120), entry cap (`PUBLISH_MAX_ENTRIES`, default 5000; past it POST is refused, nothing is dropped), identical republishes return the existing record. Writes are temp file + fsync + rename under a lock; the log path takes no input; records hold no IP, headers or client data; GET returns only known fields, paginated. `PUBLISH_ENABLED=false` turns POST off. **Remaining:** anyone can still publish real XIs (up to the caps) and fill the log over time; limits are per process and in memory (one worker only, reset on restart, and behind a proxy the client IP is only real with `--proxy-headers`); see residual risk 1. |
| 14 | Untrusted-model risk: LightGBM 4.7.0 advisory CVE-2026-92786 / GHSA-fhjh-xqqj-cjf5 (crafted text models can write out of bounds during SHAP prediction); no fixed version listed | Low here | **Accepted**: the API loads only its own model files and never calls SHAP/`pred_contrib`. Never load model files from an untrusted source. CI's `pip-audit` ignores this one ID (`--ignore-vuln CVE-2026-92786`), and `tests/unit/test_lightgbm_cve_guard.py` fails if SHAP contributions or a new model loader appear. Remove both once LightGBM ships a fix. |
| 15 | `.env.example` is matched by `.gitignore`'s `.env.*` rule | Info | Needs `!.env.example` in `.gitignore` or `git add -f` (the `.gitignore` edit was left to the owner) |

## Secrets scan

- **Tools:** gitleaks and trufflehog are not installed on this machine. Done
  instead: a regex scan over the full `git log -p --all` (33 commits, about
  3.4 MB of patches) for API keys, tokens, passwords, private-key blocks,
  AWS/GitHub/Slack/Google/OpenAI-style key formats and bearer tokens, plus a
  list of every file ever added whose name looks like
  env/secret/credential/pem/key.
- **Result: no secrets found.** Every hit was a false positive (React
  `PlayerToken` components, CSS "design tokens", `.gitignore` comments, and
  `secrets.GITHUB_TOKEN` / `secrets.GDRIVE_CREDENTIALS_DATA` references in
  workflows, which are how secrets should be used). No `.env` files exist in
  the tree or the history. The untracked `agentic/` directory has no keys
  either; it only *mentions* the `sk-ant-` prefix as a redaction pattern.
- `.pre-commit-config.yaml` already runs `detect-private-key`. Consider
  adding gitleaks to pre-commit and CI.

## Dependency audit

**`pip-audit -s osv -r backend/requirements.txt`** (API runtime):
1 advisory, lightgbm 4.7.0 CVE-2026-92786 (see #14).

**`pip-audit -s osv`** (whole dev venv): 22 advisory entries in 3 packages.
- lightgbm, as above.
- pip 24.0 (PYSEC-2026-1795/1796/196/2875/2876/3721; fixed by ≥ 26.2) and
  setuptools 65.5.0 (PYSEC-2022-43012, PYSEC-2025-49, PYSEC-2026-1918/3447,
  GHSA-xmj3-9gf7-h52w; fixed by ≥ 84.1.0). These are venv tooling and are not
  imported at runtime. The Dockerfile now upgrades pip/setuptools before
  installing. Upgrade the local venv with
  `python -m pip install -U pip setuptools`.

The PyPI JSON vulnerability service timed out from this machine, so these
audits used the OSV service (`-s osv`).

**`npm audit --omit=dev`** (frontend; report only, frontend-owned):
4 advisories (1 critical, 3 high), all with fixes available:
- vite 8.3.0-8.3.6: **critical**, GHSA-p4f5-76q4-ffq7, "network-exposed
  development server permits remote code execution". This affects anyone who
  runs `vite` with `--host` / `server.host`. It does not affect the nginx
  production image, which serves static files only, but patch it.
- react-router / react-router-dom 7.0.0-7.18.4: high, GHSA-2rq8-3rm6-2w8f
  (SSR denial of service) and GHSA-qhgm-jj2j-75wj (prototype pollution in
  the turbo-stream deserializer).
- es-toolkit 1.26.0-1.53.0: high, GHSA-mc5p-3gj7-h877 (template injection
  in `compat.template`).

CI now runs both audits in an `audit` job.

## Input validation

Enforced by the schemas and query constraints. Full limits are in
`docs/API.md`.

- Enums for `format`, `gender`, `pitch_condition`, `toss_decision` and
  `role`. Unknown values return 422; previously they silently fell back to
  T20 / male / no adjustment.
- `n_sims` 100-50,000 (`/simulate`) or 100-20,000 (`/compare`). Squads
  11-30, XIs exactly 11. Strings ≤ 100 chars (≤ 32 for tags). Ratings must
  be finite and within ±1000. Duplicate `player_id`s within a team return
  422.
- Query params have lower and upper bounds (`limit ≥ 1`, negative limits
  used to be accepted).
- An XI that can't legally be formed (for example, too few non-overseas
  players) returns 422. It used to return 200 with a 1-4 player "XI".
- Body limit 256 KiB (`MAX_BODY_BYTES`), enforced on both `Content-Length`
  and streamed bodies.

## Error handling

- Missing or corrupt artifacts return 503 with a plain-language message and
  no path. An untrained format/gender returns 503 naming the combinations
  that are available.
- Unhandled exceptions return a generic 500 with a `request_id`. The
  traceback goes only to the server log.
- Tests (`tests/api/test_artifacts.py`, `test_security.py`) check that
  responses contain no tracebacks, drive letters, `data/processed` or
  `.lgb`/`.parquet` names.

## Logging

JSON lines with `request_id`, method, path (no query string), status and
duration. No bodies, headers or IPs are logged by the app. uvicorn's access
log is disabled in the image. No secrets are read by the API at all; its only
environment variables are the settings in `.env.example`.

## Residual risks and recommendations

1. `/publish` has no auth. It is validated, rate-limited and capped (finding
   13), so junk is refused and the log can't grow without bound, but anyone
   can still fill it with real XIs: the cap is about 42 hours at the default
   hourly limit. For a longer public run, add a CAPTCHA or edge rate limit,
   raise `PUBLISH_MAX_ENTRIES`, or set `PUBLISH_ENABLED=false`.
2. Configure a DVC remote with least-privilege credentials. The
   retrain/publish workflows can't run without one.
3. Enforce rate limits at the edge (Fly/Render/nginx) for multi-instance
   deployments; the in-app limiter is per process.
4. Patch the frontend advisories (`npm audit fix`).
5. Add gitleaks to CI.
