# XI-Lab

**Pick a cricket XI. Then let an AI agent argue with it.**

### Try it: **https://xi-lab-production-511621e9.up.railway.app/** (no sign-in, no AI key)

[![The XI-Lab Selection Room in a floodlit 3D stadium: Pick the XI, then let an agent argue with it](docs/submission/screenshots/01-selection-room.png)](https://xi-lab-production-511621e9.up.railway.app/)

## The Selection Room, an open agentic website

Two agents run in the visitor's browser and use the page's own buttons as their tools:

- The **selector** sets up a men's T20 match, runs the site's optimiser, explains the XI and gives a
  calibrated forecast.
- The **challenger** argues for the player who came closest to being picked, then has to prove it: 10,000 simulated
  matches for each XI. When the swap makes no clear difference, it says so.

Ask for `Pick India's XI against Pakistan on a spin friendly pitch, batting first`, then
`Who missed out?`.

![Asked who missed out, the challenger argues for Arshdeep Singh. The swap test finds it 3.5 points worse, so Ravi Bishnoi keeps the place](docs/submission/screenshots/03-meeting.png)

- **The facts come from the site, not the model.** Every player, rating and forecast is read from the
  page's own results. A figure that no result holds is caught before the visitor sees it, and a claim
  that the ratings do not bear out is dropped.
- **You stay in charge.** Publishing an XI cannot be undone, so the page always asks first. An agent
  cannot skip that.
- **Other agent sites can call it.** Their visitors get its public reads, never its writes
  ([tried with another site](agentic/README.md#other-agent-sites)).
- **The forecast is honest about what it knows.** It names a winner only when it is sure enough. On
  2026 men's T20 matches it never trained on, those firm calls were right 81.0% of the time, on 38% of
  matches. Across every match it was right 66.8% of the time ([how it was tested](#model-performance)).

The code is in [`agentic/`](agentic/README.md), built to the
[open agentic web](https://github.com/cognizant-ai-labs/agentic-web) spec. It is an entry for the
Open Agentic Web Challenge; the entry text is in [docs/submission/](docs/submission/).

## The engine behind it

XI-Lab is a team-selection engine for men's and women's cricket. Given a squad, an opponent, the
ground, the toss and the pitch, it recommends an XI with its batting order and bowling plan, and gives
a calibrated win probability. The [full app](https://xi-lab-production-511621e9.up.railway.app/app/)
has an XI builder, a match simulator, player ratings, comparisons and the model's results.

> Data: [Cricsheet](https://cricsheet.org) (ODC-BY licence). Model estimates, not betting advice.

---

## Status (after the December 2026 audit)

| Component | Status |
|-----------|--------|
| Data pipeline (Cricsheet parse/normalise) | T20, ODI and Test, men's and women's, parsed |
| Monthly as-of player snapshots and ability ratings | T20 men and women; ratings now run to the latest data month (they used to stop at 2023-12) |
| Calibrated match-outcome model (`ml/models/match`) | T20 men, T20 women, ODI men, ODI women |
| Ball-outcome model + Monte Carlo simulator | T20 men only |
| XI selector (team-level objective + swap search) | All formats without an opponent; opponent-aware selection needs the simulator (T20 men) |
| FastAPI backend | 9 routers; input limits, CORS allowlist, security headers, `/ready` |
| React frontend | 6 pages; Playwright e2e at desktop, tablet and mobile |
| Tests | see [Testing](#testing) |

The full audit is in [docs/](docs/): [data leakage](docs/DATA_LEAKAGE_AUDIT.md),
[model evaluation](docs/MODEL_EVALUATION.md), [model card](docs/MODEL_CARD.md),
[experiments](docs/EXPERIMENTS.md), [API](docs/API.md), [security](docs/SECURITY.md),
[deployment](docs/DEPLOYMENT.md) and [frontend testing](docs/FRONTEND_TESTING.md).

---

## Quick start

```bash
# 1. Install
pip install -e ".[dev]"

# 2. Download data (Cricsheet, ~2 GB)
make download

# 3. Parse and build features
make parse
make features

# 4. Train the ability, ball and policy models
make train

# 5. Match-outcome model: official XIs, then the frozen recipe
python ml/ingest/match_info.py --format t20
python ml/experiments/train_final.py --choice ml/experiments/choice_t20_male.json
#    full reproduction, including the one-time holdout evaluation: docs/EXPERIMENTS.md
#    (`make backtest` now only writes the legacy backtest_legacy_*.json files)

# 6. Tests
make test

# 7. Serve API + frontend
make serve          # backend on :8000
make serve-frontend # frontend on :3000
```

Or with Docker:
```bash
docker compose up
# frontend on :3000, API on :8000
```

---

## Architecture

```
DATA      Cricsheet JSON → Parquet (balls, innings, matches, official playing XIs)
FEATURES  Monthly as-of player snapshots (data strictly before each month)
MODELS    A. Ability ratings (empirical Bayes shrinkage, as-of priors)
          B. Match-outcome model: antisymmetric logistic regression on
             walk-forward XI/team features (player Elo, batting/bowling rates,
             experience, team Elo, venue familiarity, head-to-head), Platt-scaled
          C. Ball-outcome model (LightGBM 9-class) → Monte Carlo simulator
             (score distributions, paired XI comparisons)
          D. Batting-order + bowling-allocation policies
          E. Selection optimiser (team objective in runs → simulated swap search → tie set)
EVAL      Rolling-origin validation (2023, 2024, 2025) + a frozen 2026 holdout
SERVING   FastAPI backend + React/TypeScript frontend
DEPLOY    Docker (runtime / bundled targets), Render, Fly.io, GitHub Actions CI
```

The headline win probability comes from model B. The simulator (C) is still
used for score ranges and for ranking XIs against an opponent, but on its own
it scored 61.8% on 2,105 held-out matches from 2024-25 (docs/MODEL_EVALUATION.md).

---

## Key design decisions

- **No player IDs as model features.** Ratings generalize to debutants.
- **Leakage-proof.** Every feature uses only data before the match date.
  Automated truncation and poison tests enforce this in CI.
- **Uncertainty everywhere.** Posterior sampling propagates rating uncertainty
  through simulations. The UI shows ranges, not single numbers.
- **Common random numbers.** All candidate XIs face identical random draws,
  so comparisons are paired and noise is minimal.
- **Tie sets.** The output is the best XI *and* every XI statistically
  indistinguishable from it — with a core (always selected) and flexible players.
- **Honest evaluation.** Walk-forward features, rolling-origin validation and
  a frozen holdout scored once (docs/MODEL_EVALUATION.md).

---

## Performance

Two changes account for most of the latency in this project, both fixed
by actually vectorizing code that already *claimed* to be vectorized:

- **Match simulator**: `ml/simulate/engine.py`'s docstring said "fully
  vectorized... no Python per-ball loop," but the actual implementation
  looped over every simulation at every delivery (e.g. an ODI's ~340
  deliveries × 10,000 sims = 3.4M scalar Python iterations per match
  simulated). Rewritten to vectorize across simulations with numpy array
  ops instead — verified bit-identical output against the old code for
  the same random seed (same RNG draws, same math, just not drawn one
  simulation at a time), then benchmarked: **10,000-sim T20 match: 25.0s
  → 0.46s (54x)**. This is the simulator every `/recommend`, `/simulate`,
  `/compare`, backtest, and live-publish call goes through.
- **Backtest**: `_build_dataset` rescanned the *entire* lineups table
  (222,680 rows for t20/male) and the entire ratings table from scratch
  for every match, twice over (once per team) — O(matches × lineups)
  instead of O(matches). Rewritten to index both once (lineups by
  `(match_id, team)`, ratings per player as sorted numpy arrays with a
  binary-search as-of lookup) and reuse the index across both the
  validation and test windows. **Full t20/male backtest: ~85s → ~4s**,
  and the live-publish pipeline's final high-fidelity win-probability
  evaluation (previously the one case that could exceed 120s and need to
  run in the background) now finishes in well under 20s.

With an opponent, `/recommend` takes about 6 s on the development machine, and about 2 s on the live
site, which simulates 8 swaps a step instead of 30 ([docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).

---

## API

```bash
uvicorn backend.app.main:app --reload
```

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Liveness check |
| `/recommend` | POST | Best XI from squad (team objective + simulated swaps); response includes `warnings` for degenerate squads (e.g. no recognized keeper) |
| `/simulate` | POST | Match simulation with score distributions |
| `/predict` | POST | Calibrated match-outcome probability (T20/ODI, men's and women's) |
| `/ready` | GET | Readiness: which artifacts and models are available, with versions |
| `/compare` | POST | Paired delta-WP between two XI variants (simulates a full match for each — see Limitations for a fixed bug where this used to compare projected 1st-innings scores instead) |
| `/player/{id}` | GET | Player profile with phase ratings |
| `/player/search?q=` | GET | Search players by name |
| `/live` | GET | Prediction log with results |
| `/results?format=t20` | GET | Backtest metrics (t20/odi/test) |
| `/results/ability` | GET | Ability model metrics |
| `/results/ball` | GET | Ball model metrics + feature importance |
| `/results/policies` | GET | Policy model metrics |
| `/results/all` | GET | All evaluation metrics |

Interactive docs at `http://localhost:8000/docs`.

---

## Live predictions

A scheduled GitHub Action (`publish_prediction.yml`) runs
`ml/optimize/publish.py` before a real match: given a squad, opponent,
venue, and toss/pitch context, it runs the same selector +
context-aware simulator the `/recommend` endpoint uses, then commits the
XI, win probability, batting order, bowling plan, and swap matrix to
`live/predictions/<team>_vs_<opponent>_<date>.json` and tags a GitHub
Release with the model hash — a verifiable, timestamped, pre-toss record.

After the match, `ml/optimize/record_result.py` takes that prediction file
plus the actual winner and writes two things: a per-match audit file in
`live/results/` (the result-side counterpart to the prediction file), and
an entry in `data/processed/predictions/{format}_predictions.json`, which
is what `/live` and `/live/stats` actually serve — tracked accuracy over
every prediction made this way, not just the matches the backtest already
covers.

```bash
python ml/optimize/record_result.py \
    --prediction live/predictions/India_vs_Australia_2024-03-15.json \
    --winner India
```

---

## Frontend

React 19 + TypeScript + Vite + Tailwind CSS v4.

| Page | Path | Description |
|------|------|-------------|
| Dashboard | `/` | Health status, T20/ODI comparison, calibration preview |
| Squad Builder | `/squad` | Build squad, get optimal XI with batting order + bowling plan |
| Simulator | `/simulate` | Head-to-head simulation with WP bar + score distributions |
| Players | `/players` | Search, profile cards, phase breakdown bars |
| Compare | `/compare` | Paired delta-WP between two XI variants against the same opponent |
| Results | `/results` | Calibration scatter plot, feature importance, model metrics |

All pages support T20/ODI/Test format toggle, and men's/women's.

---

## Model performance

All numbers come from `docs/MODEL_EVALUATION.md`. Protocol: every feature is
computed walk-forward (only matches strictly before the one being predicted).
Model selection used rolling folds 2023, 2024 and 2025. The T20 model is now version 2 (30 December
2026). It was chosen on 2023–25, confirmed on 2020–22, frozen, and scored **once** on every match
from 2026-01-01 onwards. Version 1 had been scored on the same 2026 matches three days earlier, so
for version 2 this is a second look at that year, not a fully blind test.

**Headline results, on 2026 matches the model never trained on:**

| | Accuracy [95% CI] | Matches |
|---|---|---|
| Firm calls, T20 men (the app names a winner) | **81.0%** [76.9, 84.6] | 395 of 1,043 (38%) get a call |
| Firm calls, T20 women | **80.6%** [76.4, 84.3] | 382 of 535 (71%) get a call |
| T20 women, every match | **72.1%** [68.0, 75.9] | 535 |
| T20 men, every match | **66.8%** [63.8, 69.5] | 1,043 |

A firm call is made only when the model is sure enough; otherwise the app says "too close to
call". The cut-off was fixed on 2023–25 data. Firm-call accuracy is not overall accuracy: across
every men's T20 match the model is right 66.8% of the time.

### T20 men, 2026 holdout (n = 1,043, 95% bootstrap CIs)

| Model | Accuracy | Brier | Log loss |
|---|---|---|---|
| Always the side batting first (validation) | 52.4% | — | 0.692 |
| Original logistic (shipped weights) | 58.0% [54.9, 61.1] | — | 0.676 |
| Plain team Elo | 61.8% | — | 0.641 |
| Match-outcome model v1, pre-toss | 61.9% [59.0, 65.0] | 0.2195 [0.2085, 0.2305] | 0.623 [0.597, 0.650] |
| **Match-outcome model v2, pre-toss** | **66.8% [63.8, 69.5]** | **0.2041 [0.1941, 0.2148]** | **0.583 [0.558, 0.610]** |
| Match-outcome model v2, post-toss | 65.9% [62.8, 68.7] | 0.2036 | 0.582 |

Version 2 is 4.9 points [2.5, 7.2] more accurate than version 1 on the same matches. Balanced
accuracy 0.667, macro F1 0.667, ECE 0.051. By subset: internationals 74.2% (n=577),
franchise/domestic 57.7% (n=466; IPL 52.1%, n=73). When the model is at least 75% confident (32%
of matches), it is right 85.1% of the time.

**What the site serves now.** The scores above belong to the version fitted on matches up to the end
of 2025. For matches still to come, the site uses the same frozen recipe refitted on every match to
December 2026 (men 9,013, women 3,039). That refit has seen 2026, so it has no score on it. On
2023–25, one more year of training data was worth a little: log loss fell clearly for women (0.541
to 0.522) and by a margin that could be chance for men (0.596 to 0.594), with accuracy about the same.

**What changed in version 2.** Players and teams now get ratings adjusted for who they played
against (ridge regressions on every ball and on margins, refitted weekly on earlier matches only),
and internationals and club matches have separate weights.

**Firm calls.** The cut-off is the lowest one where 2025's firm calls were at least 80% right even
at the bottom of their 95% interval. The rule is the same as for version 1:

| | Cut-off | Firm-call accuracy, 2026 [95% CI] | Matches with a call |
|---|---|---|---|
| T20 men, pre-toss | 70% | **81.0%** [76.9, 84.6] | 395 of 1,043 (38%) |
| T20 men, post-toss | 70% | **80.9%** [76.7, 84.4] | 397 of 1,043 (38%) |
| T20 women, pre-toss | 61% | **80.6%** [76.4, 84.3] | 382 of 535 (71%) |
| T20 women, post-toss | 58% | **79.2%** [75.0, 82.8] | 408 of 535 (76%) |
| ODI | — | no firm calls (too few recent matches to show 80%) | — |

Version 1's men's calls were right 85.5% of the time, but it made one in only 24% of matches.
Version 2 calls 395 matches instead of 249. See section 8 of
[docs/MODEL_EVALUATION.md](docs/MODEL_EVALUATION.md) for the rule and its caveats.

**Does it generalise?** On 1,500 men's matches from competitions that are not in the training data
(all before 2026) it was right 63.9% [61.4, 66.3] of the time, 3.1 points [0.4, 5.7] better than
team Elo. Accuracy on its own training matches is lower than on the years that follow, so it is not
memorising: 60.2% against 65.7%, a rise plain Elo shows too.

**75–80% on every match is not realistic for pre-match T20 prediction from public data.** Many
matches are close to even: 46% of the 2026 matches get a prediction within 0.40–0.60. Men's club
cricket looks capped near 57–60%. The old pipeline's numbers were partly inflated by a post-match
line-up leak: the line-up-size difference alone "predicts" 67.3% (see the leakage audit).

### Other formats (2026 holdout, pre-toss; ODI and Test use the version 1 recipe)

| Format | n | Accuracy [95% CI] |
|---|---|---|
| T20 women (v2) | 535 | 72.1% [68.0, 75.9] |
| ODI men | 150 | 57.3% [49.3, 64.7] |
| ODI women | 56 | 76.8% [66.1, 89.3] |
| Test men | 26 | 50.0% (draws not modelled; not served) |

### Ball-outcome model (T20 men, 9-class, per legal delivery, validation 2023)

Log loss 1.578, accuracy 41.7%. The simulator samples from the full
probability vector, so argmax accuracy is not what it is used for.

---

## Testing

```bash
# Python: unit, leakage, ML stress, simulator and API tests
PYTHONPATH=. python -m pytest -q

# The Selection Room's agents, with a scripted model and a fake API: no key, no network
node --test agentic/tests/*.test.mjs

# Frontend (from frontend/)
npm run test:unit        # vitest
npm run test:e2e         # Playwright; needs the API on :8000 and Vite on :3000
npx oxlint src && npx tsc -b && npx vite build
```

See [docs/FRONTEND_TESTING.md](docs/FRONTEND_TESTING.md) for the e2e setup.

## Deployment

The live site is one container on Railway, built from
[deploy/render/Dockerfile](deploy/render/Dockerfile): the Selection Room at `/`, the API at `/api`
and the React app at `/app/`. Each merge to `master` redeploys it. See
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
for images, environment variables ([.env.example](.env.example)), health
checks (`/health`, `/ready`), the deployment checklist and rollback. The
trained artifacts under `data/` are not in Git and there is no DVC remote yet,
so a deployment must ship them, for example with the `bundled` image target.

---

## Limitations

- Pre-match men's T20 accuracy is about 67% on unseen 2026 matches and close
  to a coin flip in franchise leagues. Use the probabilities as estimates with
  wide uncertainty.
- Ratings and the match model's state are as of the last match in the data
  (2026-12-21). They need a pipeline re-run as new matches arrive.
- `player_id` is the Cricsheet display name. 66 names map to more than one
  registry person, so a few namesakes share a rating (docs/DATA_LEAKAGE_AUDIT.md).
- The ball model and simulator are trained for T20 men only. Known ball-model
  issues (the bowler's type is taken from the batter's snapshot, and a constant
  toss feature) need a retrain plus a new simulator backtest.
- Venue country covers only about 10% of matches, so true home advantage is not modelled.
- `/publish` (agentic layer) has no authentication, by design (the site has no accounts). It accepts only real teams and players and is rate-limited and capped, but anyone can still post a real XI (docs/SECURITY.md).

### Fix history (earlier rounds)

- Cricsheet has no pitch reports. Conditions are approximated from venue history.
- Uncapped players with little data get wide uncertainty intervals.
- Domestic coverage varies by country; some uncapped players have PSL/IPL data only.
- Cricsheet has no 4th-innings target for Test matches, so `rrr_before` is
  always null there; the ball model handles this as a genuinely-missing
  feature rather than needing a separate model shape per format.
- **`is_international` was wrong for most of the dataset, not just
  women's cricket.** It was originally decided by matching the
  competition name against `league_map.csv`'s ~17 well-known men's
  leagues/tournaments. That approach was tried once already for the long
  tail of women's bilateral tour names (a "contains 'women'" fallback)
  and fixed that gender — but never re-checked for men's cricket, where
  it was just as broken: ordinary tour names ("Australia tour of India")
  and even major ICC events ("ICC Champions Trophy", "ICC World Cup")
  never matched anything, so men's ODI measured **5.0% international**
  and men's Test measured **0.0%** — every Test is international by
  definition. Replaced entirely with team-identity matching
  (`ml.ingest.normalize.is_international_match`): a match is
  international iff both sides are national teams, which needs no
  competition-name enumeration at all. The ~259 team names appearing
  anywhere in this dataset were individually classified once (the
  reasoning, including the deliberately-excluded edge cases — "Barbados"
  plays only as a West Indian regional/franchise side here, honorary
  teams like "Asia XI" are excluded — is in `COUNTRY_TEAMS`'s comment).
  Resulting rates: t20/male 39.3%, t20/female 73.0%, odi/male 99.7%,
  odi/female 100.0%, test/male 99.9%, test/female 100.0% — now coherent
  with how much of each format is actually played domestically. Ball
  models retrained on the corrected data; the practical effect on
  accuracy was negligible either way (the feature already had enough
  other signal to lean on), but the stored data was simply wrong, which
  would have bitten anything built on it later.
- **`_compute_features`'s `bowl_top3` used `nsmallest`, picking each
  team's 3 *worst* bowlers** (most negative bowl_rating) instead of its 3
  best (least negative — see the sign-convention entry below). Logistic
  regression partly self-corrects a consistently-flipped feature by
  learning the opposite-sign weight, so this wasn't silently producing
  nonsense, but it was computing a different, mislabeled statistic.
  Fixed to `nlargest`, matching `bat_top3`. Regression-tested in
  `tests/unit/test_backtest.py`.
- The live-prediction pipeline (`publish.py` + `record_result.py`) has one
  real, verified run end-to-end as of this writing (South Africa vs India,
  2026-02-22 T20 World Cup) — real 15-man squads, real opponent/venue/toss
  context, real result recorded against it. It is not yet a track record;
  it's a demonstration that the wiring between "publish a prediction" and
  "the API that reports accuracy" actually connects, which it previously
  did not (the two sides wrote to and read from different files). The
  model called this one wrong (gave South Africa 37.4%; they won), which
  is reported as-is rather than swapped for a more flattering example.
- **`/compare` wasn't comparing win probability at all.** It simulated
  one innings per variant (`simulate_innings`, not `simulate_match`) and
  returned the *mean projected score*, with no opponent chase ever
  simulated — `team_a_wp`/`team_b_wp` were literally `mean_score / 200`,
  an arbitrary normalization that happened to land in a plausible-looking
  range, and `delta_wp` was a raw run difference (e.g. `1.49`, nothing
  close to a valid probability delta). Found by end-to-end testing real
  squads rather than unit-level checks, which is exactly the kind of bug
  that passes a unit test asserting the response *has* the right fields
  without checking the values mean what they claim to. Fixed to simulate
  a full match per variant against the same opponent, with both variants
  sharing a `crn_seed` so the comparison is properly paired (the opponent
  faces identical draws in both runs) — `delta_wp`'s confidence interval
  now comes from the actual per-simulation paired win/loss difference,
  not an ad hoc formula on two independent run totals.
- **`/recommend` could silently return an XI with no wicketkeeper.** The
  ILP's "≥1 keeper" constraint is infeasible when the squad has none to
  begin with (confirmed with a real case: Mohammad Rizwan, Pakistan's
  specialist keeper, hasn't played a T20I since Dec 2024, so he's
  correctly outside the "last 12 months" squad pool — not a bug, just a
  squad that happens to have no recent keeper) — PuLP reports every
  candidate infeasible, and the greedy fallback that kicks in next
  doesn't add a keeper either, since there's: `if keepers: ...` and the
  list is empty. The result was a plausible-looking but unfieldable XI
  with no indication anything was wrong. `/recommend` now returns a
  `warnings` field and fills it when the input squad has no flagged
  keeper, instead of silently degrading.
- **The XI-selection objective had `bowl_rating`'s sign backwards.**
  `bowl_rating` is `-(shrunk economy + shrunk strike rate)/2` — *less*
  negative is better (elite bowlers: -8 to -15; non-bowlers shrunk toward
  their role group's poor-emergency-over prior: -50 to -110+). The
  normalization used everywhere ratings feed a probability
  (`ml.simulate.cards._norm_bowl`) had this backwards — it ranked a
  specialist batter who's never bowled *above* Bumrah. Confirmed via the
  real bowl_rating distribution in
  `data/processed/models/ability/male/ratings.parquet` (percentiles, not
  guesswork) and fixed in both `cards.py` and the ILP candidate-generation
  objective in `ml/optimize/selector.py` (which also summed raw
  `bat_rating + bowl_rating` — scales that aren't comparable, so the
  objective was dominated by batting regardless of the sign bug).
  Concretely, before either fix, a real India ODI XI recommendation
  against Australia dropped Bumrah, Shami *and* Rohit Sharma entirely.
  Every "unknown rating" default that relied on the old sign (frontend
  and backend) was updated to match (`-50.0`, not `0.5`/`-0.5`).
  Regression-tested in `tests/unit/test_selector.py`.
- **Audit (2026-12): roles, front-line bowlers and the bowling scale.**
  `classify_role` tested "bat >= 60 and bowl >= 30" before the bowling
  all-rounder rule, so any front-line bowler who had faced 60+ weighted balls
  (Arshdeep Singh, Kuldeep Yadav) was a *batting* all-rounder. It now picks
  the dominant discipline; T20 ratings were retrained, and the validation
  correlations barely moved (bowl SR 0.4231 → 0.4235). The ILP's "5 bowling
  options" rule was met by batting all-rounders alone, and the recommended
  India XI had no specialist bowler; every XI now needs at least 4
  front-line bowlers (`params.yaml` `optimizer.min_frontline_bowlers`).
  The selector's bowling scale was re-based on the real rating spread
  (−20 → 0, −11 → 1; the old one assumed non-bowlers at −50 to −110).
- **XI selection rebuilt (30 December 2026).** The old objective added per-player scores, so a
  batter with a small, lucky bowling sample scored like a specialist, all-rounders beat pure
  specialists, and India's XI left out Bumrah. The new one is a team total in runs: batting by the
  balls each position usually faces, plus the best 20 overs of genuine bowlers, with every rate
  shrunk by its sample size, and a bonus for recently picked players. Every XI needs a keeper,
  five bowlers who average 2+ overs and six recognised batters, when the squad has them. On
  2024–25 men's internationals (n=1,909) it matches 7.74 of the 11 players really picked, up from
  6.29. "The eleven most recently picked players" matches 8.88: the selector is choosing the side
  it rates best, not guessing the team sheet.
- **Squad Builder, Simulator and Compare's player search added every
  result with a flat, neutral rating**, discarding whatever real ability
  data that player actually had — `/player/search` is a lightweight bio
  lookup (name/hand/role only, no rating), and the three pages never
  followed it up with a profile fetch before adding the player to a
  squad. Every player added this way looked statistically identical to
  the optimizer, which made any squad built via search (rather than via
  "load a team's roster", which already worked correctly) effectively
  meaningless to recommend from. Fixed by fetching `/player/{id}` right
  after a search result is picked and replacing the placeholder once it
  resolves — falls back to the neutral placeholder only for a genuine
  debutant with no profile at all.
- Minor dead-code cleanup this round: two empty scaffold directories
  (`ml/models/roles/`, `ml/models/style_clf/`), two placeholder-opponent
  helpers in `ml/simulate/cards.py` that every real caller had already
  stopped using in favor of computing the same mean inline, an unused
  `win_probability()` wrapper in `ml/simulate/engine.py`, and an unused
  `load_backtest_metrics()` in `backend/app/services/selection.py`.
- This is decision support, not a replacement for selectors.

---

## Citation

```
Cricsheet (https://cricsheet.org) — Open Data Commons Attribution Licence (ODC-BY)
```

## Licence

The code is under the [MIT licence](LICENSE). Third-party parts keep their own licences: the browser runtime in `agentic/runtime/` is Apache-2.0 ([licence](agentic/runtime/LICENSE.txt)), and the Cricsheet match data is ODC-BY (see Citation above).
