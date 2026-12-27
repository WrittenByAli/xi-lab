# Model card: XI-Lab match-outcome model

| | |
|---|---|
| Name / version | `match-t20-male-20261227` (also `t20_female`, `odi_male` and `odi_female` artifacts built from the same recipe) |
| Type | Antisymmetric L2 logistic regression (no intercept) with a Platt slope, on walk-forward team and XI features |
| Code | `ml/models/match/{features,model,artifact,predict}.py` |
| Artifact | `data/processed/models/match/{fmt}_{gender}/` (JSON plus the online state; no pickle) |
| Frozen config | `ml/experiments/FROZEN_CONFIG.json` (git `93efff0`, dataset hash `6645575fd199ee5e`) |
| Owner | XI-Lab |

## Intended use

Estimate the probability that one named playing XI beats another, given the venue and optionally
the toss. This supports the XI-Lab selection and what-if workflow: comparing XIs and explaining
team strength. It is designed for **T20 men**. The T20 women and ODI artifacts are secondary.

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
2005-02-17 to 2026-12-21. The fit uses 8,015 labelled matches up to 2025-12-31. The state
(Elo ratings, decayed player stats) is updated through 2026-12-21. Labels: the winner, or the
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
* Post-toss only: which side bats first.

Player stats decay with a 180-day half-life. Each feature is the A value minus the B value.

## Performance (frozen 2026 holdout, evaluated once)

| Set | n | Accuracy [95% CI] | Brier | Log loss |
|---|---|---|---|---|
| T20 men, pre-toss | 1,043 | 61.9% [59.0, 65.0] | 0.2195 | 0.6227 |
| T20 men, post-toss | 1,043 | 62.5% [59.5, 65.6] | 0.2192 | 0.6221 |
| T20 men, international | 577 | 67.9% [64.0, 71.6] | 0.193 | 0.558 |
| T20 men, club / franchise | 466 | 54.5% [50.2, 59.2] | 0.253 | 0.703 |
| T20 women | 535 | 71.8% [67.9, 75.3] | 0.184 | 0.546 |
| ODI men | 150 | 57.3% [49.3, 64.7] | 0.235 | 0.667 |
| ODI women | 56 | 76.8% [66.1, 89.3] | 0.147 | 0.448 |

**Firm calls.** The model names a winner only above a cut-off chosen on validation data
(`MODEL_EVALUATION.md` section 8). On 2026 those calls were right 85.5% of the time for T20 men
pre-toss (24% of matches) and 79.8% for T20 women (68%). ODI has no cut-off and makes no firm calls.

Validation (T20 men, 2023–2025, out-of-sample): 65.2%, log loss 0.616. The original model shown
in the UI before the audit scored 57.8%, and that figure was inflated by post-match lineups. The
Monte Carlo simulator scored 54.0% [48.3, 59.3] on 300 validation matches. Details are in
`MODEL_EVALUATION.md`.

## Limitations

* **Franchise leagues are close to a coin flip** (IPL holdout 49.3%, n=73). On club matches the
  probabilities are overconfident: log loss 0.703, worse than the 0.693 of a coin flip.
* On 2026 accuracy the model only ties plain team-name Elo (61.8%). Its advantage is better
  calibrated probabilities (lower log loss and Brier).
* There is no squad-level pre-toss model. The XIs are assumed known, which in practice means at
  the toss.
* Player identity: names are mapped to the registry id of their most recent appearance. A name
  shared by two players (66 such names in T20 men's data) resolves to the most recent of them.
* Unknown players are treated as debutants, rated just below their known teammates. Unknown
  teams and venues get neutral features. Predictions for fully unknown XIs are close to 0.5.
* There is no venue country, pitch, weather or market information. Rain-reduced (D/L) matches
  are treated like full matches.
* The state must be refreshed (re-run `train_final.py`) as new matches arrive. Otherwise
  predictions go stale: the data currently runs through 2026-12-21.
* Test cricket: draws are not modelled, so no Test artifact is served. Women's Tests: there is
  too little data (25 matches).
* The ODI artifacts have small holdouts (150 and 56 matches), so their CIs are wide.

## Ethical note

These are probabilities from public scorecards, not certainties. They must not be presented as
betting tips or used to make claims about individual players. Associate-nation and women's data
are sparser. Uncertainty for those teams is higher than the point estimate suggests.
