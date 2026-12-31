# Match-outcome model evaluation

Every number below comes from a script under `ml/experiments/` (see `EXPERIMENTS.md`). Each run
is logged in `ml/experiments/registry.jsonl`. The result files are in `ml/experiments/results/`.

> **Which model is served.** The T20 models (men and women) are **version 2**, evaluated in
> section 9: 66.8% [63.8, 69.5] on 2026 men's T20 before the toss, and 72.1% [68.0, 75.9] for women.
> Sections 3 to 7 record how version 1 was built and scored; its ODI models are still served.

## 1. Protocol

* **Label:** 1 if team A (Cricsheet `team1`) won. A tie decided by super over takes the
  super-over winner. Ties without one, no-results and awarded matches are excluded.
* **Features:** computed walk-forward. A match on date D sees only matches dated before D.
  Same-day matches are featurised before any of them updates the state.
* **Model selection:** rolling-origin validation. The folds are the years 2023, 2024 and 2025.
  Each fold trains on all labelled matches dated before 1 January of that year. The primary
  criterion is mean log loss across folds; accuracy is also reported.
* **Holdout:** every match dated 2026-01-01 or later: 1,043 labelled T20 men's matches
  (2026-01-01 to 2026-12-21; 17 excluded as unlabelled). It was not looked at until
  `ml/experiments/FROZEN_CONFIG.json` had been written (2026-12-27T07:25). It was then scored
  once.
* **Final fit:** all labelled matches from 2005-02-17 to 2025-12-31 (8,015 matches).
* **CIs:** 95% percentile bootstrap, resampling matches, 1,000 resamples, seed 20260101.

## 2. Original baseline

| What | Accuracy | Brier | Log loss | n |
|---|---|---|---|---|
| Reported in the UI before the audit (reproduced exactly with `backtest.backtest("t20","male")`) | 57.82% | 0.2411 | 0.6753 | 3,068 (2024-01-01 to 2026-12-21; ties counted as team-2 wins) |
| Same shipped weights, scored on the 2026 holdout only | 57.97% [54.9, 61.1] | 0.2408 | 0.6755 | 997 (95.6% coverage) |
| Re-scored under the protocol (fit on the previous year, folds 2023–25), original ratings, post-match lineups | 56.1% | 0.2430 | 0.6799 | mean of 3 folds |
| ... with the official XI instead of post-match lineups | 56.9% | 0.2420 | 0.6777 | |
| ... with refreshed as-of ratings and post-match lineups | 58.0% | 0.2381 | 0.6699 | |
| ... with refreshed as-of ratings and the official XI | 57.2% | 0.2377 | 0.6685 | |
| Refit on 2025, as-of ratings and XI, scored on the 2026 holdout | 59.98% [56.8, 62.9] | 0.2303 | 0.6502 | 1,037 |

Full metrics on the 2024 fold (original ratings, lineups): balanced accuracy 0.566, macro F1
0.560, ECE 0.022, accuracy CI [53.9, 59.9] (`results/original_baseline.json`).

**The Monte Carlo simulator.** This is what `/simulate` uses to produce the app's win
probabilities. It is backtested on a fixed random sample of 300 labelled 2024–2025 matches (seed
42, 2,000 simulations each, as-of XIs, snapshots, ratings, venue and toss).
`results/simulator_backtest.json`:

| Variant | Accuracy [95% CI] | Log loss | Brier | ECE |
|---|---|---|---|---|
| Engine after the audit fix (chase bowled by team 1's top 5 bowlers) | 54.0% [48.3, 59.3] | 0.6762 | 0.2419 | 0.063 |
| As the pre-audit API called it (all 11 team-1 cards as the attack) | 56.3% [50.7, 62.0] | 0.6747 | 0.2411 | 0.056 |
| Pre-audit engine (chase bowled by the chasing side's own attack) | 53.0% [47.3, 58.3] | 0.6849 | 0.2460 | 0.037 |

All three are statistically indistinguishable from a coin flip at this sample size. Runtime was
278 s for 300 matches × 3 variants (about 0.31 s per match per variant).

**After the rewrite (30 December 2026).** The engine now rotates the strike, plays ten-wicket
innings, combines batter and bowler against the league rate, picks bowlers by phase and workload,
and uses opponent-adjusted player ratings. It was tuned on 2023 and earlier and scored on every
labelled 2024–25 match (n = 2,105, `results/simulator_v2.json`):

| Variant | Accuracy [95% CI] | Log loss |
|---|---|---|
| Old engine, same matches | 56.0% [53.9, 58.0] | 0.680 |
| New engine and ratings | **61.8% [59.7, 63.9]** | **0.637** |

The gain is 5.8 points [3.5, 8.1]. It has not been scored on 2026. It is still less accurate than
the match model, so the app headlines the match model.

## 3. Experiment comparison (version 1, T20 men, validation, mean of folds 2023/2024/2025)

"Pre" means pre-toss features. Accuracy columns are per fold.

| Id (registry) | Model | Mean acc | Mean log loss | Mean Brier | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|
| baseline/const_team1 | Cricsheet team1 at the training base rate | 50.0% | 0.6930 | 0.2499 | 46.4 | 50.9 | 52.7 |
| baseline/toss_winner | always the toss winner | 51.6% | 0.6928 | 0.2498 | 49.5 | 51.6 | 53.6 |
| baseline/bat_first | always the side batting first | 52.4% | 0.6922 | 0.2495 | 53.6 | 50.9 | 52.7 |
| baseline/home_city | larger as-of city share | 50.6% | 0.6932 | 0.2500 | 51.7 | 52.1 | 48.0 |
| fc_default/elo_team_raw | team-name Elo, K=32 (best raw K) | 59.6% | 0.6604 | 0.2344 | 57.2 | 59.1 | 62.5 |
| fc_k_high/elo_player_raw | player Elo (XI mean), K=40 | 59.3% | 0.6629 | 0.2355 | 55.9 | 60.4 | 61.7 |
| fc_default/logit_pre | logistic, pre features, half-life 730 d, K 24/32 | 63.2% | 0.6279 | 0.2200 | 60.8 | 63.8 | 65.1 |
| fc_hl365/logit_pre | half-life 365 d | 63.8% | 0.6256 | 0.2190 | 60.2 | 64.4 | 66.7 |
| fc_hl180_klow/logit_pre | half-life 180 d, K 12/16 | 64.4% | 0.6224 | 0.2175 | 62.3 | 64.9 | 66.0 |
| fc_hl180_kvlow/logit_pre | K 8/12 | 64.7% | 0.6210 | 0.2169 | 62.7 | 65.2 | 66.1 |
| fc_hl180_k4/logit_pre_C1 | K 4/8 | 65.1% | 0.6196 | 0.2163 | 64.0 | 65.4 | 65.9 |
| fc_hl180_k4/logit_pre_C0.1 | stronger L2 | 65.0% | 0.6205 | 0.2165 | 64.1 | 65.2 | 65.8 |
| fc_hl180_k4/logit_pre_C1_recency3y | recency-weighted training | 64.5% | 0.6191 | 0.2162 | 62.3 | 65.2 | 66.0 |
| fc_hl180_k4/lgbm_pre | LightGBM (7 leaves, early stopping on inner time split) | 64.0% | 0.6217 | 0.2175 | 62.3 | 64.5 | 65.3 |
| fc_hl180_k4/lgbm_pre_reg_platt | LightGBM (4 leaves, strong L2) + Platt | 63.9% | 0.6220 | 0.2176 | 62.0 | 64.2 | 65.4 |
| fc_hl180_k4/ens_pre_logit_lgbm | mean of logit and LightGBM | 64.8% | 0.6197 | 0.2162 | 62.8 | 65.5 | 65.9 |
| fc_hl180_k4/final_cand_pre_noform | logit, without the form feature | 65.2% | 0.6190 | 0.2160 | 63.8 | 65.3 | 66.5 |
| **fc_hl180_k4/final_cand_pre_noform_platt** | **chosen pre-toss** (+ Platt slope on an inner 20% time split) | **65.2%** | **0.6160** | **0.2151** | 63.8 | 65.3 | 66.5 |
| fc_hl180_k4/final_cand_post_noform_bf | + bat-first indicator | 65.2% | 0.6179 | 0.2154 | 63.9 | 65.2 | 66.4 |
| **fc_hl180_k4/final_cand_post_noform_bf_platt** | **chosen post-toss** | **65.2%** | **0.6149** | **0.2146** | 63.9 | 65.2 | 66.4 |
| fc_hl180_k4/final_cand_post_noform_bf_toss | + toss-winner indicator | 65.3% | 0.6178 | 0.2154 | | | |

**Feature ablation** (pre-toss logit; log loss when the group is removed vs 0.6196 with
everything; accuracy with that group alone):

| Group | Removed: log loss | Alone: accuracy |
|---|---|---|
| batting (shrunk runs per ball, average, combined index of the top-7 by volume) | 0.6346 (largest loss) | 60.6% |
| experience (log matches, newcomers, team matches) | 0.6299 | 59.7% |
| player Elo | 0.6238 | 56.5% |
| bowling (shrunk economy, wickets per ball, depth) | 0.6237 | 57.6% |
| team Elo | 0.6218 | 58.5% |
| head-to-head | 0.6201 | 58.5% |
| home / venue share | 0.6201 | 50.9% |
| recent form | **0.6190 (better without it, so dropped)** | 59.3% |

Toss: adding the bat-first indicator improves log loss by about 0.001. The toss winner alone adds
nothing. LightGBM never beat the regularised logistic on validation log loss. The ensemble tied
the logistic and was not chosen (it is more complex for no gain).

The configuration search took 4 rounds (Elo K and decay half-life). The validation folds were
used for this search, so the 65.2% validation figure is slightly optimistic. The holdout below is
the unbiased number.

## 4. Chosen model (version 1)

An **antisymmetric L2 logistic regression** (C=1, no intercept) on 15 A-minus-B features:

* XI player Elo (mean and top 6);
* shrunk batting runs per ball, batting average and combined index for the 7 players with the
  most batting volume;
* shrunk bowling economy, wickets per ball and depth for the 5 players with the most bowling
  volume;
* XI experience and newcomer count;
* team-name Elo and team history size;
* city and venue share;
* head-to-head.

All player stats decay with a 180-day half-life. The post-toss variant adds `bat_first_a`. A Platt
slope without intercept (so antisymmetry is preserved) is fitted on the last 20% of the training
window. The model was chosen because it had the best validation log loss and is the simplest
model near the top. LightGBM and the ensemble did not justify their complexity.

Artifact: `data/processed/models/match/t20_male/` (`metadata.json`, `pre_toss_logit.json`,
`post_toss_logit.json`, `state.json`, `name_map.json`; no pickle). Version
`match-t20-male-20261227`. State data runs through 2026-12-21.

## 5. Frozen holdout, version 1 (T20 men, 2026, n = 1,043, evaluated once)

`ml/experiments/results/holdout_t20_male.json`

| Metric | Pre-toss | Post-toss |
|---|---|---|
| Accuracy [95% CI] | **61.9% [59.0, 65.0]** | 62.5% [59.5, 65.6] |
| Balanced accuracy | 0.619 | 0.622 |
| Precision / recall (class "team1 wins") | 0.594 / 0.607 | 0.610 / 0.566 |
| Macro F1 / weighted F1 | 0.619 / 0.620 | 0.622 / 0.624 |
| Confusion matrix (tp, fp, tn, fn) | 298, 204, 348, 193 | 278, 178, 374, 213 |
| Brier [CI] | 0.2195 [0.2085, 0.2305] | 0.2192 [0.2080, 0.2305] |
| Log loss [CI] | 0.6227 [0.5972, 0.6495] | 0.6221 [0.5958, 0.6485] |
| ECE (10 bins) | 0.069 | 0.067 |

The holdout is 3.3 points below validation (65.2%). Reliability: the 0.7–0.8 bin predicts 0.745
but the realised rate is 0.565 (n=108). The model was overconfident on 2026 franchise games.

**Frozen baselines on the same holdout** (`results/holdout_baselines_t20_male.json`):

| Model | Accuracy [CI] | Log loss | Brier |
|---|---|---|---|
| Chosen pre-toss model | 61.9% [59.0, 65.0] | 0.6227 | 0.2195 |
| Team-name Elo, K=32 | 61.8% [59.0, 64.7] | 0.6414 | 0.2261 |
| Original logistic refit on 2025 (as-of ratings, XI) | 60.0% [56.8, 62.9] | 0.6502 | 0.2303 |
| Original logistic as shipped | 58.0% [54.9, 61.1] | 0.6755 | 0.2408 |
| Bat-first rule | 52.9% | 0.6918 | 0.2493 |
| Toss-winner rule | 50.8% | 0.6930 | 0.2499 |

On 2026 accuracy, the chosen model only ties plain team Elo. Its gain is in probability quality:
log loss is 0.019 lower and Brier 0.0066 lower. On validation it led Elo by 5.6 points of
accuracy. That lead did not carry over to 2026.

**Subsets (pre-toss, holdout):**

| Subset | n | Accuracy [CI] | Log loss |
|---|---|---|---|
| International | 577 | 67.9% [64.0, 71.6] | 0.558 |
| Club / franchise / domestic | 466 | 54.5% [50.2, 59.2] | 0.703 (worse than a coin flip's 0.693) |
| Full member vs full member | 91 | 62.6% [52.8, 72.5] | 0.676 |
| Full member vs associate | 30 | 83.3% [70.0, 93.3] | 0.389 |
| Associate vs associate | 456 | 68.0% [63.6, 72.2] | 0.545 |
| T20 World Cup | 49 | 77.6% [65.3, 89.8] | 0.487 |
| IPL | 73 | 49.3% [38.4, 60.3] | 0.744 |
| BBL | 34 | 61.8% [44.1, 79.4] | 0.654 |
| Blast | 113 | 59.3% [50.4, 68.1] | 0.665 |
| PSL | 43 | 62.8% [46.5, 76.7] | 0.610 |
| CPL | 38 | 44.7% [29.0, 63.2] | 0.817 |

Validation (out-of-sample, 2023–25, `results/ceiling_analysis_t20_male.json`): international
73.6%, club 57.3%, IPL 56.7%, BBL 51.5%, by season 63.8% / 65.3% / 66.5%.

## 6. Other formats and genders (version 1)

The frozen T20-men recipe was applied **unchanged** (no re-tuning). Each holdout was scored once.
Folds are 2023–2025; the holdout is 2026.

| Format / gender | Validation acc (mean of folds) | Validation log loss | Team-Elo validation acc | Holdout n | Holdout acc [CI] (pre-toss) | Holdout log loss |
|---|---|---|---|---|---|---|
| T20 women | 73.1% | 0.543 | 62.8% | 535 | **71.8% [67.9, 75.3]** | 0.546 |
| ODI men | 61.4% | 0.661 | 58.4% | 150 | 57.3% [49.3, 64.7] | 0.667 |
| ODI women | 70.5% | 0.617 | 62.5% | 56 | 76.8% [66.1, 89.3] | 0.448 |
| Test men (decisive results only) | 64.6% | 0.673 (team Elo: 0.613) | 64.7% | 26 | 50.0% [30.8, 69.2] | 0.673 |
| Test women | not run: only 25 Tests in Cricsheet | | | | | |

T20 women: international 77.2% (n=447), club 44.3% (n=88).

Test cricket: draws (19% of matches) are not modelled, and the transferred recipe is worse than
plain Elo on validation. The Test artifact was moved to `data/processed/_experimental/` and is not
served.

ODI was downloaded (Cricsheet `odis_json.zip`, `tests_json.zip`) and parsed during the audit. The
API has no ODI ratings or ball model yet.

## 7. The 75–80% target (written for version 1)

**Not achieved.** Overall T20 men's holdout accuracy is 61.9% (CI upper bound 65.0%). The pre-toss
and post-toss models agree within 0.6 points. The evidence that 75–80% overall is not reachable
honestly with these data:

1. **The match pool is close to 50/50.** Even the model's own probabilities put 22% of validation
   matches within 0.55 of a coin flip and 44% within 0.60. If the model were perfectly
   calibrated, its expected accuracy would be the mean of max(p, 1−p): 64.3%.
2. **An optimistic ceiling for the features is about 65%.** Fitting the chosen logistic *and*
   scoring it on the same 2023–2025 matches gives 64.9% in-sample. No generalisation gap is left
   to close, yet it is still far from 75%. A 63-leaf LightGBM scored in-sample reaches 92.1%.
   That is memorisation, and it shows how easily a leaky or in-sample evaluation produces an
   "80%" figure.
3. **The leaks already in the repository beat the honest model.** Lineup size alone (post-match
   information) "predicts" 67.3%. That is more than our honest 61.9%.
4. **Franchise cricket is close to a coin flip.** Auctions, drafts and salary caps exist to
   produce parity. Holdout accuracy is 54.5% for club matches and 49.3% for the IPL. There is no
   market odds data locally, so a market benchmark could not be computed.
5. **Accuracy rises with confidence** (holdout, pre-toss):

| Minimum confidence max(p,1−p) | Coverage | Accuracy |
|---|---|---|
| 0.50 (all) | 100% | 61.9% |
| 0.60 | 67.9% | 68.8% |
| 0.65 | 52.9% | 73.0% |
| 0.70 | 40.8% | 74.7% |
| 0.75 | 29.8% | 79.7% |
| 0.80 | 21.2% | 88.2% |

So 75–80% is reached on the roughly 30–40% of matches where the model is confident, and on
mismatched internationals: full member vs associate 83.3% (n=30), T20 World Cup 77.6% (n=49).
These are subsets. The headline figure is 61.9%.

## 8. Firm calls ("confident picks")

The app names a winner only when the model is sure enough. Below a cut-off it shows
"too close to call", and the probabilities stay visible either way. This is how the product
reaches about 80% accuracy on the calls it makes. It does **not** change overall accuracy.

**Rule, fixed before scoring 2026** (`ml/experiments/confident_picks.py`): the cut-off is the
lowest value of max(p, 1−p), on a 0.01 grid from 0.55, at which the **2025** validation fold
has at least 30 confident matches and the lower end of the 95% Wilson interval of their
accuracy is at least 80%. 2025 is used because accuracy at any given cut-off fell from 2023
to 2024 to 2025; the lower bound is the margin for that drift. The same rule was applied to
every format and moment, with no exceptions.

**Served now (version 2, same rule, `ml/experiments/confident_picks_v2.py`):**

| Model | Cut-off | Validation 2023–25 (pooled) | **2026 holdout** | Coverage 2026 | All 2026 matches |
|---|---|---|---|---|---|
| T20 men, pre-toss | 0.70 | 85.5% (n=797) | **81.0% [76.9, 84.6]** (n=395) | 37.9% | 66.8% |
| T20 men, post-toss | 0.70 | 85.2% (n=802) | **80.9% [76.7, 84.4]** (n=397) | 38.1% | 65.9% |
| T20 women, pre-toss | 0.61 | 80.6% (n=915) | **80.6% [76.4, 84.3]** (n=382) | 71.4% | 72.1% |
| T20 women, post-toss | 0.58 | 80.3% (n=984) | **79.2% [75.0, 82.8]** (n=408) | 76.3% | 72.3% |
| ODI men / women (version 1) | none | no cut-off met the rule (2025: 107 / 88 matches) | — | — | — |

**Before (version 1):**

| Model | Cut-off | Validation 2023–25 (pooled) | 2026 holdout, scored once | Coverage 2026 | All 2026 matches |
|---|---|---|---|---|---|
| T20 men, pre-toss | 0.78 | 88.9% (n=406) | 85.5% [80.6, 89.4] (n=249) | 23.9% | 61.9% |
| T20 men, post-toss | 0.80 | 89.6% (n=336) | 87.8% [82.9, 91.5] (n=222) | 21.3% | 62.5% |
| T20 women, pre-toss | 0.69 | 83.3% (n=684) | 79.8% [75.4, 83.6] (n=366) | 68.4% | 71.8% |
| T20 women, post-toss | 0.68 | 82.8% (n=716) | 79.2% [74.9, 83.0] (n=380) | 71.0% | 71.6% |

Wilson 95% intervals. ODI gets no firm calls: there are too few recent matches to show 80%.
The men's calls are less accurate than version 1's (81.0% against 85.5%) because the lower cut-off
makes many more of them (395 against 249). At a cut-off of 0.75 version 2 would be right 85.1% of
the time on 335 matches.

**Caveats, stated plainly**

- For version 1, the holdout confidence table in section 7 was already known when the rule was
  written. For version 2, version 1's 2026 results were known. The rule uses only validation data
  and is applied mechanically, but neither 2026 figure is a fully blind test.
- Coverage moves with the model: 27% of the men's validation matches got a call, and 38% of the
  2026 matches. Expect it to change after a retrain.
- Accuracy on firm calls is not overall accuracy. About six in ten men's T20 matches get no call.

## 9. Version 2 of the T20 models (30 December 2026)

**What changed.** Five opposition-adjusted rating features were added to version 1's 15: a ridge
regression on the run value of every ball (batter, bowler, team and match effects) and one on match
margins (team strength, home side). Ratings are refitted every Monday on earlier matches only.
Internationals and club matches have separate weights and calibration slopes. The features, the
model family and the calibration are otherwise those of section 4.

**Protocol.** Choices used the 2023–25 folds, and 2020–22 was held back to confirm them. The model
was then frozen (`FROZEN_CONFIG_t20_{male,female}_v2.json`) and scored once on 2026. Version 1 had
been scored on the same matches on 27 December, so **this is a second look at 2026**.

| Out-of-sample set | n | Version 1 | Version 2 |
|---|---|---|---|
| Men, validation 2023–25: accuracy, log loss | 2,946 | 65.3%, 0.615 | 65.7%, 0.594 |
| Men, confirmation 2020–22 | 1,884 | 60.2%, 0.657 | 60.4%, 0.651 |
| Women, validation 2023–25 | 1,292 | 73.5%, 0.536 | 74.3%, 0.522 |

**2026 holdout** (`results/holdout_t20_{male,female}_v2.json`)

| Metric | Men, pre-toss (n=1,043) | Men, post-toss | Women, pre-toss (n=535) | Women, post-toss |
|---|---|---|---|---|
| Accuracy [95% CI] | **66.8% [63.8, 69.5]** | 65.9% [62.8, 68.7] | **72.1% [68.0, 75.9]** | 72.3% [68.4, 76.3] |
| Brier | 0.2041 [0.1941, 0.2148] | 0.2036 | 0.1732 | 0.1720 |
| Log loss | 0.583 [0.558, 0.610] | 0.582 | 0.514 [0.458, 0.567] | 0.510 |
| ECE | 0.051 | 0.037 | 0.054 | 0.053 |
| Balanced accuracy | 0.667 | 0.655 | 0.720 | 0.723 |
| Change in accuracy from version 1 (paired) | **+4.9 points [2.5, 7.2]** | +3.4 [1.1, 5.7] | +0.4 [−2.6, 3.4] | +0.8 [−2.2, 3.7] |
| Change in log loss (paired) | −0.040 [−0.056, −0.023] | −0.040 [−0.057, −0.023] | −0.032 [−0.059, −0.006] | −0.033 [−0.059, −0.007] |

The men's accuracy gain on 2026 is much larger than on validation (0.4 points). The gain in log
loss is consistent across all sets; treat the size of the accuracy gain as partly luck. For women
only the probabilities improved, not the accuracy.

**Subsets, men, pre-toss:**

| Subset | n | Accuracy [95% CI] | Log loss |
|---|---|---|---|
| International | 577 | 74.2% [70.2, 77.8] | 0.499 |
| Club / franchise / domestic | 466 | 57.7% [53.4, 62.2] | 0.686 |
| Full member vs full member | 91 | 61.5% [51.7, 71.4] | 0.680 |
| Full member vs associate | 30 | 80.0% [63.3, 93.3] | 0.314 |
| Associate vs associate | 456 | 76.3% [72.4, 80.3] | 0.476 |
| T20 World Cup | 49 | 75.5% [63.3, 87.8] | 0.454 |
| IPL | 73 | 52.1% [39.7, 63.0] | 0.699 |
| BBL | 34 | 67.6% [52.9, 82.4] | 0.665 |
| Blast | 113 | 64.6% [55.8, 73.5] | 0.668 |
| PSL | 43 | 67.4% [53.5, 81.4] | 0.658 |
| CPL | 38 | 50.0% [34.2, 65.9] | 0.710 |

Women: internationals 77.0% [72.9, 80.8] (n=447), club 47.7% [37.5, 58.0] (n=88, no skill shown).

**Accuracy by confidence, men, pre-toss:** at least 0.60: 74.1% (54% of matches); 0.65: 78.1%
(45%); 0.70: 81.0% (38%); 0.75: 85.1% (32%); 0.80: 87.9% (27%).

### Does it overfit or underfit?

All on matches before 2026 (`results/generalisation_v2_*`, `results/extended_data_*`).

| Check | Men | Women |
|---|---|---|
| Accuracy on its own training matches → on the following years | 60.2% → 65.7% | 73.2% → 74.3% |
| Competitions absent from the training data | 63.9% [61.4, 66.3] (n=1,500); Elo 60.4%, a gap of 3.1 points [0.4, 5.7] | 67.0% [61.1, 72.2] (n=270); edge over Elo not significant |
| Calibration slope (1 is ideal) | 1.08 | 1.03 |
| Regularisation from C=0.01 to 10,000 | accuracy moves by 0.03 points | by 0.8 points |

* **Not overfit (men).** A large LightGBM given the same features reaches 99.8% on its training
  matches and 62.8% afterwards; version 2 shows no such gap. With shuffled labels accuracy falls
  to 49.8%, as it should.
* **Not badly underfit.** Elo alone gets 58.6% on the same years. More history stops helping after
  about eight years, and neither boosted trees nor more competitions improved on it.
* **Women: mild overfitting.** Training accuracy (73%) is above cross-validated accuracy on the
  same years (70–71%), but accuracy on later years holds up.

### How high could men's club accuracy go?

About 57–60%, and 63% on a generous reading (`results/club_ceiling.json`). When the same two clubs
meet again, the same side wins only 54.7% of the time. Extra club features
(`match_v3_club*.py`) gave no gain that held on the confirmation years, so they were not shipped.

## 10. Refit for matches still to come (1 January 2027)

Player and team ratings update with every match, but the weights that turn them into a win chance
stopped at the end of 2025. `ml/experiments/refresh_check.py` asks what fresher weights are worth.
Each year from 2023 to 2025 is scored with weights fitted up to the day before it ("fresh") and up
to a year before that ("a year old"). Settings are the frozen ones, and no 2026 match is scored.

| Pooled 2023–25 | n | Accuracy, fresh / a year old | Log loss, fresh / a year old | Change in log loss [95% CI] |
|---|---|---|---|---|
| T20 men | 2,946 | 65.7% / 65.7% | 0.5937 / 0.5958 | −0.0022 [−0.0052, +0.0008], could be chance |
| T20 women | 1,292 | 74.3% / 74.9% | 0.5215 / 0.5410 | −0.0195 [−0.0328, −0.0063] |

So fresh weights give better probabilities for women, and do no harm for men. Accuracy does not
improve. The served T20 models (`-v2r-20270101`) are therefore refitted on every labelled match,
2026 included (`train_final_v2.py --refresh`). Nothing else was changed or tuned, and the firm-call
cut-offs are the same.

**The refit has no 2026 score.** It was fitted on those matches, so scoring it there would mean
nothing. Every 2026 figure in this repository and on the site belongs to `-v2-20261230`, which never
saw 2026. `GET /results` names both versions, and
`tests/ml/test_production_artifact.py` fails if scores are ever published for a model that saw 2026.

As a check, both versions forecast all 780 pairings of the 40 most active teams, men and women.
Every forecast was valid and symmetric. The mean change was 1.1 points for men and 3.5 for women, and
the favourite changed in 1.2% and 4.1% of pairings.
