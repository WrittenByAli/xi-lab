# XI-Lab

**Context-aware cricket team selection engine, for men's and women's cricket.**

Given a gender, ground, opponent, toss decision, pitch condition and available
squad, XI-Lab recommends an XI, its batting order and bowling plan, and gives
a calibrated win probability for the match-up. Squads can be built from a
team's current roster or its all-time player pool.

> Data: [Cricsheet](https://cricsheet.org) (ODC-BY licence). Model estimates, not betting advice.

---

## Status (after the December 2026 audit)

| Component | Status |
|-----------|--------|
| Data pipeline (Cricsheet parse/normalise) | T20, ODI and Test, men's and women's, parsed |
| Monthly as-of player snapshots and ability ratings | T20 men and women; ratings now run to the latest data month (they used to stop at 2023-12) |
| Calibrated match-outcome model (`ml/models/match`) | T20 men, T20 women, ODI men, ODI women |
| Ball-outcome model + Monte Carlo simulator | T20 men only |
| ILP optimiser + racing search | All formats for rating-based selection; opponent-aware selection needs the simulator (T20 men) |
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
          E. Selection optimiser (ILP shortlist → racing search → tie set)
EVAL      Rolling-origin validation (2023, 2024, 2025) + a frozen 2026 holdout
SERVING   FastAPI backend + React/TypeScript frontend
DEPLOY    Docker (runtime / bundled targets), Render, Fly.io, GitHub Actions CI
```

The headline win probability comes from model B. The simulator (C) is still
used for score ranges and for ranking XIs against an opponent, but on its own
it scored 54.0% on 300 held-out matches (docs/MODEL_EVALUATION.md).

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

Typical end-to-end `/recommend` latency against the live API (real squad,
real opponent, context-aware simulation), measured directly rather than
estimated: ~7-9s for T20/ODI, ~13-18s for Test (its 90-over innings make
it the slowest of the three formats).

---

## API

```bash
uvicorn backend.app.main:app --reload
```

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Liveness check |
| `/recommend` | POST | Best XI from squad (ILP + racing search); response includes `warnings` for degenerate squads (e.g. no recognized keeper) |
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
venue, and toss/pitch context, it runs the same ILP + racing search +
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
Model selection used rolling folds 2023, 2024 and 2025. The final model was
frozen and then scored **once** on every match from 2026-01-01 onwards.

**Headline results, on 2026 matches the model never saw:**

| | Accuracy [95% CI] | Matches |
|---|---|---|
| Firm calls, T20 men (the app names a winner) | **85.5%** [80.6, 89.4] | 249 of 1,043 (24%) get a call |
| Firm calls, T20 women | **79.8%** [75.4, 83.6] | 366 of 535 (68%) get a call |
| T20 women, every match | **71.8%** [67.9, 75.3] | 535 |
| T20 men, every match | 61.9% [59.0, 65.0] | 1,043 |

A firm call is made only when the model is sure enough; otherwise the app says "too close to
call". The cut-off was fixed on 2023–25 data before 2026 was scored. Firm-call accuracy is not
overall accuracy: across every men's T20 match the model is right 61.9% of the time.

### T20 men, frozen 2026 holdout (n = 1,043, 95% bootstrap CIs)

| Model | Accuracy | Brier | Log loss |
|---|---|---|---|
| Always the side batting first (validation) | 52.4% | — | 0.692 |
| Original logistic (shipped weights) | 58.0% [54.9, 61.1] | — | 0.676 |
| Plain team Elo | 61.8% | — | 0.641 |
| **Match-outcome model, pre-toss** | **61.9% [59.0, 65.0]** | 0.2195 [0.2085, 0.2305] | 0.623 [0.597, 0.650] |
| Match-outcome model, post-toss | 62.5% [59.5, 65.6] | 0.2192 | 0.622 |

Balanced accuracy 0.619, macro F1 0.619, ECE 0.069. By subset: internationals
67.9% (n=577), franchise/domestic 54.5% (n=466; IPL 49.3%, n=73). When the
model is at least 75% confident (30% of matches), it is right 79.7% of the time.

**Firm calls.** The app names a winner only when the model is sure enough, and shows
"too close to call" otherwise. The cut-off was chosen on 2023–25 data only (the lowest one
where 2025's firm calls were at least 80% right even at the bottom of their 95% interval),
then scored once on 2026:

| | Cut-off | Firm-call accuracy, 2026 [95% CI] | Matches with a call |
|---|---|---|---|
| T20 men, pre-toss | 78% | **85.5%** [80.6, 89.4] | 249 of 1,043 (24%) |
| T20 men, post-toss | 80% | **87.8%** [82.9, 91.5] | 222 of 1,043 (21%) |
| T20 women, pre-toss | 69% | **79.8%** [75.4, 83.6] | 366 of 535 (68%) |
| ODI | — | no firm calls (too few recent matches to show 80%) | — |

This is accuracy on the calls the app makes, not on every match. See section 8 of
[docs/MODEL_EVALUATION.md](docs/MODEL_EVALUATION.md) for the rule and its caveats.

**The 75–80% target is not met overall, and the audit explains why it is not
realistic for pre-match T20 prediction from public data.** Many matches are
close to even: 44% of the holdout gets a prediction within 0.40–0.60, and a
perfectly calibrated version of this model would be expected to score about 64%.
The old pipeline's numbers were partly inflated by a post-match line-up leak:
the line-up-size difference alone "predicts" 67.3% (see the leakage audit).

### Other formats (same recipe, not re-tuned; 2026 holdout, pre-toss)

| Format | n | Accuracy [95% CI] |
|---|---|---|
| T20 women | 535 | 71.8% [67.9, 75.3] |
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

# Frontend (from frontend/)
npm run test:unit        # vitest
npm run test:e2e         # Playwright; needs the API on :8000 and Vite on :3000
npx oxlint src && npx tsc -b && npx vite build
```

See [docs/FRONTEND_TESTING.md](docs/FRONTEND_TESTING.md) for the e2e setup.

## Selection Room (agentic site)

[`agentic/`](agentic/) is the XI-Lab Selection Room, an open agentic website
built on this API. Two agents run in the visitor's browser, on a free
shared model or the visitor's own key: a selector picks and explains a men's
T20 XI, and a challenger tests the case for a player left out. Publishing an XI
asks the visitor first.
Other agent sites can call its public reads. See
[agentic/README.md](agentic/README.md). The Hugging Face Space serves it at
`/`, with the API at `/api` and this React app at `/app/`
([docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)). The Open Agentic Web Challenge
entry text is in [docs/submission/](docs/submission/).

## Deployment

Nothing deploys automatically. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
for images, environment variables ([.env.example](.env.example)), health
checks (`/health`, `/ready`), the deployment checklist and rollback. The
trained artifacts under `data/` are not in Git and there is no DVC remote yet,
so a deployment must ship them, for example with the `bundled` image target.

---

## Limitations

- Pre-match T20 outcome accuracy is about 62% on unseen 2026 matches and close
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
  **Still open:** the objective adds per-player scores, so a batter with a
  small, lucky bowling sample (Rinku Singh at −14.9) scores like a specialist
  even though he will rarely bowl, and India's recommended XI still leaves out
  Bumrah and Varun Chakravarthy. Fixing it needs a team-level objective (best
  batting plus best five bowlers, with each bowling rating weighted by its
  uncertainty) that is checked against real results. That has not been done.
- **Remaining, deliberately not fixed (earlier round):** even with both of the above
  corrected, the objective still sums normalized bat + bowl in equal
  weight, which structurally favors all-rounders over pure specialists —
  a specialist's weak secondary skill drags their sum below an
  all-rounder's two merely-good skills, even when the specialist is
  elite at the one thing the XI needs them for. In the same India-vs-
  Australia test case, Bumrah and Shami were still excluded after the
  sign/scale fix. The existing "≥5 bowling options" constraint doesn't
  prevent this — it's satisfied by any mix of pure bowlers and
  occasional-bowling all-rounders, so the objective is free to swap out
  genuine strike bowlers entirely. A real fix needs role-aware weighting
  (e.g. weight bowling heavily for pure_bowl, lightly for pure_bat) or a
  minimum-specialist-bowlers constraint, both of which are judgment calls
  on actual weights that deserve their own validation pass, not a
  same-session follow-on to a sign-convention bug fix.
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
