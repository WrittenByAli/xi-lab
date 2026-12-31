# Model card: XI-Lab match-outcome model

| | |
|---|---|
| Name / version | Served: `match-t20-male-v2r-20270101` and `match-t20-female-v2r-20270101`, a refit on matches to December 2026. Scored on 2026: `match-t20-male-v2-20261230` and `match-t20-female-v2-20261230`, the same recipe fitted on matches to 2025. The `odi_male` and `odi_female` artifacts are still version 1 (`-20261227`) |
| Type | Antisymmetric L2 logistic regression (no intercept) with a Platt slope, on walk-forward team and XI features and opposition-adjusted ratings. T20 has separate weights for internationals and for club matches |
| Code | `ml/models/match/{features,ratings,model,artifact,predict}.py` |
| Artifact | `data/processed/models/match/{fmt}_{gender}/` (JSON plus the online state; no pickle) |
| Frozen config | `ml/experiments/FROZEN_CONFIG_t20_{male,female}_v2.json` (v1: `FROZEN_CONFIG.json`) |
| Owner | XI-Lab |

## Intended use

Estimate the probability that one named playing XI beats another, given the venue and optionally
the toss. This supports the XI-Lab selection and what-if workflow: comparing XIs and explaining
team strength. It covers men's and women's T20. The ODI artifacts are secondary.

**Not intended for** betting or gambling decisions, financial decisions, or any judgement about
individual players' worth. There are no market odds in the data. The `kelly_roi` field kept in
the UI metrics uses even-money odds and is not an estimate of betting returns.

## Inputs

`predict_match(team1_xi, team2_xi, venue, fmt, gender, team1_name=, team2_name=, city=,
toss_winner=, toss_decision=)`

Players are Cricsheet names or registry ids. Team names, city and toss are optional. Without
toss information the pre-toss model is used. With both `toss_winner` (team1 or team2) and
`toss_decision` (bat or field), the post-toss model is used.

## Training data

Cricsheet ball-by-ball and match-info JSON (ODC-BY). For T20 men: 9,271 matches from
2005-02-17 to 2026-12-21. The scored version was fitted on 7,970 labelled matches up to 2025-12-31,
the served refit on 9,013 up to 2026-12-21 (women: 3,039 up to 2026-12-15). The state
(Elo ratings, decayed player stats, opposition-adjusted ratings) is updated through 2026-12-21. Labels: the winner, or the
super-over winner for a tie. No-results, ties without a super over and awarded matches are
excluded.

## Features (all as-of, from strictly earlier matches)

* XI player Elo (mean and top 6).
* Shrunk batting runs per ball, batting average and combined index (top 7 by volume).
* Shrunk bowling economy, wickets per ball and depth (top 5 by volume).
* XI experience and number of newcomers.
* Team-name Elo and number of past team matches.
* Share of the team's past matches in this city or at this venue (a home proxy).
* Head-to-head.
* T20 (v2): five opposition-adjusted rating features. A ridge regression on every ball gives each
  batter and bowler a run value adjusted for who they faced; a second one on match margins gives
  team strength and home advantage. Both are refitted every Monday on earlier matches only.
* Post-toss only: which side bats first.

Player stats decay with a 180-day half-life. Each feature is the A value minus the B value.

## Performance (2026 holdout)

ODI was scored once. The T20 rows are version 2, frozen and scored once, but version 1 had already
been scored on the same matches, so they are a second look at 2026. They belong to the version fitted
on matches to 2025. The served refit has seen these matches and has no score on them
(`MODEL_EVALUATION.md` section 10).

| Set | n | Accuracy [95% CI] | Brier | Log loss |
|---|---|---|---|---|
| T20 men, pre-toss | 1,043 | 66.8% [63.8, 69.5] | 0.2041 | 0.5828 |
| T20 men, post-toss | 1,043 | 65.9% [62.8, 68.7] | 0.2036 | 0.5819 |
| T20 men, international | 577 | 74.2% [70.2, 77.8] | 0.170 | 0.499 |
| T20 men, club / franchise | 466 | 57.7% [53.4, 62.2] | 0.246 | 0.686 |
| T20 women, pre-toss | 535 | 72.1% [68.0, 75.9] | 0.173 | 0.514 |
| T20 women, international | 447 | 77.0% [72.9, 80.8] | 0.158 | 0.477 |
| T20 women, club / franchise | 88 | 47.7% [37.5, 58.0] | 0.253 | 0.699 |
| ODI men | 150 | 57.3% [49.3, 64.7] | 0.235 | 0.667 |
| ODI women | 56 | 76.8% [66.1, 89.3] | 0.147 | 0.448 |

**Generalisation (T20 men, all before 2026).** On 1,500 matches from competitions absent from the
training data: 63.9% [61.4, 66.3], against 60.4% for team Elo. For women, 270 such matches gave
67.0% [61.1, 72.2]; its edge over Elo there is not significant.

**Firm calls.** The model names a winner only above a cut-off chosen on validation data
(`MODEL_EVALUATION.md` section 8). On 2026 those calls were right 81.0% of the time for T20 men
pre-toss (38% of matches) and 80.6% for T20 women (71%). ODI has no cut-off and makes no firm calls.

Validation (T20 men, 2023–2025, out-of-sample): 65.7%, log loss 0.594. The original model shown
in the UI before the audit scored 57.8%, and that figure was inflated by post-match lineups. The
Monte Carlo simulator scored 61.8% [59.7, 63.9] on 2,105 matches from 2024–25. Details are in
`MODEL_EVALUATION.md`.

## Limitations

* **Franchise leagues are close to a coin flip** (club matches 57.7%; IPL 52.1%, n=73). Estimates
  from pre-2026 data put the ceiling for men's club matches near 57–60%.
* **Women's club matches: no skill shown** (47.7%, n=88). The women's figure comes from
  internationals.
* Between 65% and 80% the men's model was overconfident on 2026: calls near 75% came in about 60%
  of the time for the first-listed side (n=58).
* The women's model overfits mildly (73% on its training matches, 70–71% in cross-validation), but
  its accuracy holds up on later years.
* There is no squad-level pre-toss model. The XIs are assumed known, which in practice means at
  the toss.
* Player identity: names are mapped to the registry id of their most recent appearance. A name
  shared by two players (66 such names in T20 men's data) resolves to the most recent of them.
* Unknown players are treated as debutants, rated just below their known teammates. Unknown
  teams and venues get neutral features. Predictions for fully unknown XIs are close to 0.5.
* There is no venue country, pitch, weather or market information. Rain-reduced (D/L) matches
  are treated like full matches.
* The state must be refreshed (re-run `train_final_v2.py`, or `train_final.py` for ODI) as new matches arrive. Otherwise
  predictions go stale: the data currently runs through 2026-12-21.
* Test cricket: draws are not modelled, so no Test artifact is served. Women's Tests: there is
  too little data (25 matches).
* The ODI artifacts have small holdouts (150 and 56 matches), so their CIs are wide.

## Ethical note

These are probabilities from public scorecards, not certainties. They must not be presented as
betting tips or used to make claims about individual players. Associate-nation and women's data
are sparser. Uncertainty for those teams is higher than the point estimate suggests.
