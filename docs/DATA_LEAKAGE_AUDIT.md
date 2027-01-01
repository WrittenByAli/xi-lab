# Data and leakage audit: match-outcome prediction

Scope: T20 men (primary), plus T20 women, ODI and Test where noted. Data: Cricsheet JSON in
`data/raw/cricsheet/`, parsed by `ml/ingest/parse.py` into `data/interim/{fmt}/{gender}/`.
Audit date: 2026-12-27. Every number here comes from a script in `ml/experiments/` (mainly
`data_audit.py`, output in `ml/experiments/results/data_audit_t20_{gender}.json`).

## 1. Prediction moments

The original code never said when a prediction is made. The audit uses two moments:

| Moment | Known at prediction time | Never used |
|---|---|---|
| **pre-toss** | official playing XIs, venue, city, team names, every earlier match | anything from this match |
| **post-toss** | the above plus toss winner and decision, so who bats first | innings, scores, result, player of the match, who batted or bowled |

In T20 the XIs are exchanged at the toss. "Pre-toss" therefore means "XIs known, toss outcome
ignored". Before the toss, only squads are public; the model does not cover that case.

## 2. Findings, ranked by severity

| # | Severity | Finding | Evidence | Fix |
|---|---|---|---|---|
| L1 | Critical | **Post-match lineups were used as team composition.** `parse.py` builds `lineups.parquet` from the players who *batted or bowled* (`ml/ingest/parse.py:245-281`). The original backtest (`ml/evaluate/backtest.py:_get_team_ratings`) averaged ratings over these lineups. How many batters appear depends on how many wickets fell, so this leaks the result. | The difference in lineup size alone predicts the winner in **67.3%** of T20 men's matches (90.8% coverage). For T20 women it is 72.5%. Both beat the honest model's overall holdout accuracy. | New `ml/ingest/match_info.py` extracts the official XI (`info.players`) and registry ids into `playing_xi.parquet`. All new features use it. Test: `tests/leakage/test_match_features.py`. |
| L2 | Critical | **Ratings were frozen at Dec 2023.** `ml/models/ability/train.py` only produced ratings for snapshot months up to `val_end`. Every 2024–2026 backtest prediction, and the live API, used ratings that were up to 3 years old, and players who debuted after 2023 were unrated. | The pre-audit `ratings.parquet` ended at 2023-12-01. | Ratings are now produced for every month up to 2027-01-01. Priors are as-of: for snapshot month M, priors use only the month-M snapshot rows, which are built from deliveries strictly before M (`apply_asof_shrinkage`). Tests: `tests/unit/test_ability.py::TestAsOfShrinkage`, including a future-poisoning test. |
| L3 | High | **The test set was used for model selection.** The `_select_l2` docstring in `ml/evaluate/backtest.py` says the L2 rule was kept because alternatives "score markedly worse on the actual test set". | Code comment. | The new protocol uses rolling-origin validation (folds 2023, 2024 and 2025) and an untouched holdout (dated 2026-01-01 or later). The holdout was scored once, after `ml/experiments/FROZEN_CONFIG.json` was written. A marker file blocks a second run. |
| L4 | High | **Team order leaks who batted first.** Cricsheet lists the side that batted first as `team1` in **88.5%** of T20 men's matches (92.7% for women). Any model that is not symmetric in team order, such as the original logistic with its intercept, can learn the batting order. | `data_audit.py`: `team1_bats_first_rate`. | Every model feature is antisymmetric: an A-minus-B difference, or a ±1 indicator multiplied by a symmetric context value. Models are trained on both orientations: logistic regression without an intercept; LightGBM averaged over the original and swapped rows. p(A)+p(B)=1 exactly, enforced by tests. One feature I designed (`bf_x_dpelo = bf * d`) was symmetric by mistake. The swap test caught it and it is now `bf * abs(d)`. |
| L5 | High | **Ties were scored as team-2 wins.** `parse.py:92` checks `"tie" in outcome`, a dict key Cricsheet never uses. The 101 T20 men's ties are therefore stored as `result_type="normal"` with `winner=NaN`, and the original label `winner == team1` scores each of them as a team-2 win. | `outcome_result_counts`: 101 ties, 68 of them decided by super over (`outcome.eliminator`). | New label (`ml/models/match/features.py:build_match_table`): use `winner`, otherwise the super-over `eliminator`. Ties without an eliminator, no-results and "Awarded" matches have no label and are excluded from training and scoring. `parse.py` itself is unchanged (see §4). |
| L6 | Medium | **Player identity.** `player_id` is the Cricsheet display name. In T20 men's data, **66 names map to more than one registry id** (different people, e.g. two "A Mishra"s), and 19 registry ids appear under several names. Snapshots and ratings merge these people. | `names_with_multiple_registry_ids`. | The new features key players by registry id. `predict.py` maps a name to the registry id of the name's most recent appearance (`name_map.json`). Snapshots and ratings are still keyed by name (API compatibility). |
| L7 | Medium | **Same-day matches.** 58 T20 men's pairs share date, team1 and team2 (94 groups once team order is ignored). | All 94 groups have different scores. They are double headers on associate tours (e.g. Cambodia tour of Indonesia), not duplicates. No `match_id` is duplicated. | Kept. The walk-forward pass computes features for every match on a date from the same state, then applies that date's results, so double headers never see each other's results. Test: `test_same_day_matches_do_not_see_each_other`. |
| L8 | Low | Snapshots use a monthly cutoff (the 1st of the month, data strictly before it). They do not leak, but they are up to one month stale. | `ml/features/snapshots.py:_prepare_balls`. | The match model uses its own per-match walk-forward state, updated after every match date. |
| L9 | Low | Ball model (`ml/models/ball/train.py`): the as-of join uses `allow_exact_matches=False` with monthly snapshots, so no leakage was found. The train/val/test split is by date (≤2022 / 2023 / 2024+). In-play state features (score, wickets, required run rate) are legitimate for a per-ball model that the simulator feeds. `venue_id` is categorical and not a leak. | Code review. | None needed. See §4 for two correctness bugs (not leaks) in this file. |
| L10 | Info | No-results: 177 (men), 61 (women). "Awarded": 3. D/L-reduced: 319. These are flagged by `method == "D/L"`; `result_type="dls"` is never set because `parse.py:96` compares against `"dls"` while Cricsheet writes `"D/L"`. | `method_counts`. | D/L results are kept (a real result). No-results and awarded matches are excluded. |

### Other checks

| Check | Result |
|---|---|
| Duplicate `match_id` | 0 |
| Matches dated after the audit date | 0 |
| Official XI missing | 0 matches. XI sizes: 11 (17,578 team-matches), 12 (952; IPL impact player), 10 (5), 13 (7) |
| Registry id missing in the XI | 0 |
| Class balance, T20 men (Cricsheet orientation) | team1 wins 49.0%. Toss winner wins 51.2%. Side batting first wins 48.1% |
| Missing values (`matches`) | only `winner` (278 = 177 no-result + 101 ties) |
| `is_international` vs Cricsheet `team_type` | 10 international matches are flagged club (team names missing from `COUNTRY_TEAMS`). The new subsets use `team_type` |
| Venue country (home advantage) | `data/reference/venue_map.csv` covers 14 venues, 10.2% of matches, so country-based home advantage cannot be derived. A proxy is used instead: the as-of share of a team's past matches played in this city or at this venue |
| Distribution shift | matches per year: 855 (2023), 1,102 (2024), 1,064 (2025), 1,060 (2026). The mix of franchise and associate matches changes by year. Out-of-sample accuracy is reported per season and per subset in `MODEL_EVALUATION.md` |
| Train/validation/test overlap | Splits are by date, never random. Features use strictly earlier dates. The holdout (2026) is scored with a model fitted on matches dated ≤ 2025-12-31. Since 2027-01-01 the site serves a refit that includes 2026; it is never scored on 2026, and a test checks that the published scores name the earlier version |

## 3. Automated leakage tests

`tests/leakage/test_match_features.py` builds a synthetic league with double headers, ties and
no-results. It checks:

* **Poison the future.** Flip every winner and inflate every delivery after a cutoff. Features of
  earlier matches are bit-for-bit identical. Features of later matches do change, so the test is
  not vacuous.
* **Own result.** Changing a match's own result and deliveries leaves its features unchanged.
* **Same-day isolation**, as above.
* **Antisymmetry.** Swapping team1 and team2 negates every model feature.
* **Labels.** A tie takes the super-over winner. A no-result has no label.
* **Bat-first comes from the toss.** Corrupting the innings table does not change the bat-first
  feature.

`tests/unit/test_ability.py::TestAsOfShrinkage` checks that poisoning future snapshot rows leaves
past ratings unchanged.

The existing `tests/leakage/test_leakage.py` (snapshot truncation and poisoning) still passes.

## 4. Bugs found here that are not fixed (out of scope, or would change other artifacts)

* `ml/ingest/parse.py:92` ignores ties and `parse.py:96` never sets `"dls"` (L5, L10). The fix
  belongs in a re-parse. All new code works from `match_info.parquet` instead.
* `ml/ingest/parse.py:76`: when the file has no `cricsheet_id`, `match_id` is a uuid5 of the
  **absolute file path**. Moving the repository changes every `match_id`. The Cricsheet file name
  (e.g. `1050219.json`) would be a stable id. `match_info.parquet` stores it as `cricsheet_file`.
* `ml/features/snapshots.py:_prepare_balls`: `bat_avg_wtd` only counts dismissals credited to the
  bowler. Run-outs do not count as outs, so averages are inflated.
* `ml/models/ball/train.py:asof_join_snapshots`: (a) `bowl_type` is joined from the *batter's*
  snapshot, and because the column already exists the bowler's `bowl_type` is skipped, so the
  model's `bowl_type` feature is the batter's bowling type. (b) `toss_bat_first =
  toss_decision == "bat"` is a match-level constant, not "the batting side chose to bat". These
  are not leaks. Fixing them needs a ball-model retrain and a new simulator backtest.
