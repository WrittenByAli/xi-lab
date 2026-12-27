# XI-Lab API reference

Base URL: the API on its own (`http://localhost:8000`), or `/api` behind the
frontend (Vite dev proxy and nginx both strip the `/api` prefix).
Interactive docs: `/docs` (turned off when `ENABLE_DOCS=false`).

All bodies are JSON. Every response carries an `X-Request-ID` header. Quote it
when you report a problem: it is also in the server log line for that request.

## Errors

| Status | Meaning | Body |
|---|---|---|
| 404 | Unknown player, team or route | `{"detail": "..."}` |
| 413 | Body over `MAX_BODY_BYTES` (default 256 KiB), declared or streamed | `{"detail": "Request body too large (limit N bytes)"}` |
| 422 | Invalid input: wrong type, out of bounds, unknown enum value, duplicate player, or an XI that can't be legally formed | `{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}` or `{"detail": "..."}`. The offending input is not echoed back. |
| 429 | Rate limit (only when `RATE_LIMIT_PER_MINUTE` > 0), on `/simulate`, `/compare`, `/predict`, `/recommend`, `/match/*`, `/publish` (one budget per IP across all of them); `POST /publish` also has its own limit (below) | `{"detail": "..."}` plus a `Retry-After` header |
| 503 | A required model or data artifact is missing or unreadable, e.g. simulation for a format/gender with no trained model | `{"detail": "No trained match model for ODI male. Simulation is currently available for: t20/male."}` |
| 500 | Bug | `{"detail": "Internal server error", "request_id": "..."}`. No stack trace or path; the traceback is in the server log. |

## Shared types

**PlayerIn**

| Field | Type | Default | Limits |
|---|---|---|---|
| `player_id` | string | required | 1-100 chars |
| `name` | string | required | 1-100 chars |
| `role` | enum | `pure_bat` | `pure_bat`, `bat_allrounder`, `bowl_allrounder`, `pure_bowl`, `keeper_bat` |
| `bat_rating` | number | `0.5` | finite, between -1000 and 1000 |
| `bowl_rating` | number | `-50.0` | finite, between -1000 and 1000 |
| `is_keeper`, `is_overseas` | bool | `false` | |
| `bat_hand`, `bowl_type` | string | `R`, `none` | 1-32 chars |

`bat_rating 0.5` / `bowl_rating -50` is the **"no rating" placeholder**. The
optimiser treats such a player as the weakest bat and a non-bowler. Responses
add a warning when the XI contains such players, and squad entries carry
`"rated": false`.

Enums: `format` is `t20` | `odi` | `test`; `gender` is `male` | `female`;
`pitch_condition` is `auto` | `balanced` | `batting_friendly` |
`bowling_friendly` | `spin_friendly` | `seam_friendly`; `toss_decision` is
`bat` | `bowl` | `null`.

**Toss convention.** `toss_decision` is from team1's point of view (the
squad's, for `/recommend`). `bat` means team1 bats first, `bowl` means team1
bowls first, and `null` means undecided: half the simulations are run each
way. Responses report `batting_first`: `team1`, `team2` or `both`.

**Availability.** Simulation (`/simulate`, `/compare`, opponent-aware
`/recommend`) needs a trained match model for the requested format and gender.
Today only **T20 men** has one. Other combinations get a 503 (for
`/recommend`, the opponent is ignored with a warning). The API no longer falls
back silently to the hand-tuned rating heuristic in `ml/simulate/cards.py`,
because those numbers are not model output.

## Endpoints

### `GET /health`
Liveness. `{"status": "ok", "version": "0.3.0"}`. Reads no artifacts.

### `GET /ready`
Readiness. Returns 200 when at least one match model loads and the player
reference data exists, and 503 otherwise. It reports state per format/gender:
`match_model` (`ok` | `missing` | `unreadable`), `model_version` (sha256 prefix
and timestamp), and booleans for `ratings`, `snapshots` and `match_data`.
`simulation_available_for` lists the combinations that work. No file paths are
returned. The first call loads the model; later calls are cached.

### `POST /simulate`
Two XIs, Monte Carlo win probability.

| Field | Limits |
|---|---|
| `team1`, `team2` | exactly 11 `PlayerIn` each, no duplicate `player_id` within a team |
| `n_sims` | 100-50,000 (default 10,000) |
| `seed` | 0 to 2^31-1 (default 0). The same body and seed give an identical result. |
| `format`, `gender`, `venue` (≤100 chars or null), `pitch_condition`, `toss_decision` | see above |

Batting order is the list order. The attack is the first five players whose
role bowls, topped up by `bowl_rating` if there are fewer than five.

Response: `team1_win_prob`, `team2_win_prob`, `tie_prob` (each rounded to 4 dp;
they sum to 1 within rounding), `team1_scores` / `team2_scores`
(`mean`, `std`, `median`, `q10`, `q90`), `batting_first`, `n_sims`,
`warnings[]`. A chasing side's score stops when it passes the target, as in a
real match.

### `POST /predict`
Calibrated match-outcome probability from `ml/models/match` (docs/MODEL_EVALUATION.md).
Needs no ball model, so it serves every combination with a trained match model
(`/ready` → `prediction_available_for`).

Body: `team1`, `team2` (1–11 `PlayerIn` each, no duplicates), `format`, `gender`,
optional `venue` (venue_id), `team1_name`, `team2_name` (feed team Elo and head-to-head;
neutral if omitted) and `toss_decision` (`bat` = team1 bats first, `bowl` = team2 bats
first; switches to the post-toss model).

Response: `team1_win_prob` + `team2_win_prob` = 1 (no tie), `moment` (`pre_toss` /
`post_toss`), `model_version`, `data_through`, `n_unknown_players`, `warnings`, and
`confident_pick`: `{cutoff, pick, holdout_accuracy, holdout_coverage}`. `pick` is `team1` or
`team2` when the larger probability is at least `cutoff`, and `null` when the match is too
close to call or the format has no cut-off (`cutoff: null`, currently ODI). The cut-offs live in
`ml/models/match/confident_picks.json`; a missing or unreadable file disables picks. `GET /results`
also returns `confident_picks` with the cut-off, its validation numbers and the 2026 holdout result.
Errors: 422 for bad input or identical team names, 503 when there is no model for that combination.

`/simulate` now also returns `model` (the same object, or `null` with a warning when no
model exists), and `/compare` returns `model_team_a`, `model_team_b` and `model_delta_wp`.
Both accept the optional team names (`team1_name`/`team2_name`, or
`team1_name`/`opponent_name` on compare). The simulator's own probabilities are kept for
score distributions and paired comparisons, but they scored 54.0% accuracy on 300 held-out
matches against 61.9% for the calibrated model, so clients should headline `model`.

### `POST /compare`
Paired comparison of two variants of a side against the same opponent, using
common random numbers.

| Field | Limits |
|---|---|
| `team1_a`, `team1_b`, `opponent` | exactly 11 each, no duplicates within a team |
| `n_sims` | 100-20,000 (default 10,000) |
| `toss_decision` | optional, from team1_a/b's side; null means both orders |

Response: `delta_wp` (= `team_a_wp - team_b_wp`, with a tie counted as half a
win), `ci_lower`/`ci_upper` (95% CI from the per-simulation paired
differences), `team_a_wp`, `team_b_wp`, `batting_first`, `n_sims`,
`warnings[]`.

### `POST /recommend`
Best XI from a squad.

| Field | Limits |
|---|---|
| `squad` | 11-30 `PlayerIn`, no duplicates |
| `max_overseas` | 0-11 (default 4) |
| `opponent_team` | team name as in `/teams`, ≤100 chars, optional |
| `venue`, `pitch_condition`, `toss_decision` | used only with an opponent |
| `n_sims` | 100-50,000. Only the final reported win probability uses it (capped at 5,000); the search budget is fixed server-side. |

Constraints: 11 players, at least one keeper (when the squad has one; a
warning is returned otherwise), at least five bowling options (or as many as
the squad has), of which at least `optimizer.min_frontline_bowlers` (params.yaml,
default 4) are front-line bowlers (`pure_bowl` / `bowl_allrounder`) when the squad
has them, and at most `max_overseas` overseas players. The bowling plan gives
front-line bowlers their overs before part-timers. If no legal XI
exists, for example with too many overseas players, the response is a 422.

How it works: the 30 best XIs by normalised rating are found exactly. Squads
of 22 or fewer are enumerated in-process; larger squads go to the CBC ILP.
- **With an opponent** (T20 men only): each candidate is simulated against
  the opponent's 11 most-capped players from the last 12 months, at 400
  simulations per evaluation with common random numbers. Successive halving
  ranks the candidates, a swap matrix is computed for every bench-for-XI
  swap, and the winner is re-estimated on independent draws for the reported
  `win_prob`. `win_prob_kind` is `"simulated"`.
- **Without an opponent**: candidates are ranked by normalised rating.
  `win_prob` is a 0-1 rating score, **not a probability**. `win_prob_kind` is
  `"rating_score"`, and a warning says so.

Response: `xi[]`, `win_prob`, `win_prob_kind`, `batting_order[]`,
`bowling_plan` (player_id to overs; fills the format's overs, at most
overs/5 each), `tie_set[][]`, `swap_matrix` (bench id to {XI id: delta}),
`warnings[]`.

**Search budget (why 400 simulations per evaluation).** Each evaluation was
previously capped at 25 simulations, a standard error of about 0.10 on a win
probability. That is larger than the gaps between candidate XIs. Experiment:
India's 16 most-capped players against South Africa's XI, 30 candidates,
6 different random seeds per cap, each chosen XI then re-scored with 20,000
independent simulations.

| sims per evaluation | distinct "best" XIs over 6 seeds | share picking the modal XI | mean regret vs best found | mean latency |
|---|---|---|---|---|
| 25 | 6 | 17% | 0.0105 | 10.1 s |
| 100 | 5 | 33% | 0.0106 | 12.1 s |
| 400 | 2 | 83% | 0.0020 | 9.0 s |

The simulator is vectorised over simulations, so the per-call cost is mostly
fixed overhead: 400 simulations cost about the same as 25 (measured at about
80-100 ms per evaluation either way, and about 185 ms at 1,000). The cap is
now 400, evaluations are memoised, and the reported `win_prob` comes from a
separate 5,000-simulation run on independent seeds, so it doesn't carry the
winner's-curse bias of the search. The experiment ran on a busy machine, so
the latencies are relative.

Latency (dev machine, see docs/DEPLOYMENT.md): about 30 ms without an
opponent and about 5-6 s with one for a 16-player squad.

### `GET /match/recommend`, `GET /match/predict`, `GET /match/compare`
Read-only versions of `POST /recommend`, `/predict` and `/compare` that take team
names and player ids in the query string. The server builds the player lists from
`GET /teams/{team}/squad` (same `format`, `gender`, `months`), cuts each entry to the
`PlayerIn` fields and calls the POST route's code, so the response is the same JSON as
the POST below would give. `agentic/xi-api.js` calls these first and falls back to the
POST routes on a 404 `"Not Found"` or a 405, so these routes never answer with that bare
detail.

Shared query parameters: `team`, `opponent` (required, 1-100 chars, names as in
`/teams`, must differ), `format` (default `t20`), `gender` (default `male`), `months`
(3-36, default 18), `toss_decision` (`bat`/`bowl` from `team`'s side; omit for
undecided). `xi` is repeated (`xi=id1&xi=id2...`).

| Route | Extra query | Same as |
|---|---|---|
| `/match/recommend` | `pitch_condition` (default `auto`), `max_overseas` (0-11, default 4) | `POST /recommend` with `squad` = the team's squad cut to its 30 most-capped, `opponent_team` = `opponent` |
| `/match/predict` | `xi`: 0 or 11 player_ids of `team`'s squad; none = its 11 most-capped | `POST /predict` with `team1` = those players in that order, `team2` = the opponent's 11 most-capped, `team1_name`/`team2_name` set |
| `/match/compare` | `xi` (11 ids, batting order), `out` (in `xi`), `in` (in the squad, not in `xi`), `pitch_condition`, `n_sims` (100-20,000, default 10,000) | `POST /compare` with `team1_b` = `xi`, `team1_a` = `xi` with `out` replaced by `in` in the same slot, `opponent` = the opponent's 11 most-capped, `team1_name`/`opponent_name` set |

Errors: 404 `{"detail": "Unknown team 'X': no male t20 line-ups in the last 18
months"}` (or `Unknown opponent ...`); 422 with a string detail for a wrong `xi`
count, a duplicate, a player not in the team's squad (`Not <team> players in its
line-ups from the last N months: ...`), a bad swap, a team playing itself or a side
with fewer than 11 players; 422 in the list form for an out-of-bounds parameter;
405 for a POST. The POST routes' own errors (503 without a model, 422 for an XI
that can't be formed) pass through unchanged.

Caching: every API response, these included, carries `Cache-Control: no-store`
(set by the security-headers middleware), so no proxy or browser stores a forecast
for a model or line-up data that may have changed. The routes are rate limited with
the POST routes.

### `GET /player/search?q=&limit=`
Case-insensitive **literal** substring match on player names. `q` is 2-100
chars and `limit` 1-100.

### `GET /player/{player_id}?format=&gender=`
Profile: ratings, weighted stats and phase splits. 404 if unknown.

### `GET /teams?format=&gender=&limit=&months=`
Teams with line-ups in the last `months` (3-36, default 12; the same window
as the squad default), with `limit` 1-200.

### `GET /teams/{team}/squad?format=&gender=&months=&all_time=`
Players from the team's line-ups in the window, most appearances first, ties
broken by id. Each player has `rated`, `recent_matches` and the
`PlayerIn` fields. 404 if the team has no line-ups in the window.

### `GET /teams/venues?format=&gender=&limit=`
Grounds by match count (`limit` 1-500).

### `GET /results`, `/results/ability`, `/results/ball`, `/results/policies`, `/results/all`
Evaluation metrics for `format` and `gender`. Only the file for that exact
combination is served. The unqualified "last run" file is used only if it
declares the same format and gender, so another combination's metrics are
never shown under the wrong label. Where nothing exists, `/results` returns
`test_matches: 0` and the others return `{"error": ...}` (or `{}` for `/all`).

### `GET /live?format=&limit=`, `GET /live/stats?format=`
Published predictions and their resolved accuracy (`limit` 1-500). Malformed
records are skipped and logged. A corrupt file returns 503.

### `POST /publish`
Announces an XI on a public, append-only log (`data/published/xi_log.jsonl`;
the deployment needs that directory writable). There is no update or delete
route and no authentication, so the input is checked strictly.

Body (unknown fields are refused):

| Field | Type | Default | Limits |
|---|---|---|---|
| `team` | string | required | 1-100 chars; a team in the line-up data for `format`/`gender` |
| `opponent` | string | required | same as `team`, and different from it |
| `format` | enum | `t20` | `t20`, `odi`, `test` |
| `gender` | enum | `male` | `male`, `female` |
| `pitch_condition` | enum | `auto` | as in `/recommend` |
| `toss_decision` | enum or null | null | `bat`, `bowl` |
| `xi` | string[] | required | exactly 11 different names, 1-100 chars each; each must have played for `team` (names as `/teams/{team}/squad` gives them) |

No text field may contain control or invisible format characters (including
bidi overrides), `<` or `>`, or leading/trailing spaces.

Response 200: the record, `{team, opponent, format, gender, pitch_condition,
toss_decision, xi, published_at, sha256}`. `sha256` is over the canonical
JSON of the other fields. Header `X-Publish-Result` is `new`, or `existing`
when the same XI (same fields, same order) is already on the log; the
existing record is then returned and nothing is added. The record holds no
IP address, headers or other client data.

| Status | When |
|---|---|
| 422 | Bad shape or enum, wrong count, duplicate names, unknown team or opponent, a name not in that team's line-ups. Shape errors use the list form; the real-player check uses `{"detail": "Not <team> players in the match data: ..."}` or `{"detail": "Unknown team: ..."}` |
| 429 | More than `PUBLISH_RATE_LIMIT_PER_MINUTE` (default 5) POSTs from one IP in a minute, invalid ones included. `Retry-After` header |
| 503 | `PUBLISH_ENABLED=false`; the log has `PUBLISH_MAX_ENTRIES` (default 5000) entries; more than `PUBLISH_MAX_PER_HOUR` (default 120) new entries this hour across all clients (`Retry-After`); or no line-up data to check the XI against |

### `GET /publish?limit=&offset=`
Records, newest first. `limit` 1-100 (default 20), `offset` 0-1,000,000
(default 0, skips that many of the newest). Header `X-Total-Count` is the
total number of records. Only the fields above are returned; malformed lines
in the file are skipped.
