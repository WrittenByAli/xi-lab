# Reproducing the match-model experiments

Run all commands from the repository root:

```bash
export PYTHONPATH=. PYTHONIOENCODING=utf-8
PY=.venv/Scripts/python.exe   # or python
```

## 0. Data

```bash
$PY ml/ingest/parse.py --format t20 --gender male      # existing pipeline
$PY ml/ingest/parse.py --format t20 --gender female
$PY ml/ingest/match_info.py --format t20               # NEW: official XIs, registry ids, full outcome
$PY ml/features/snapshots.py --format t20 --gender female
$PY ml/models/ability/train.py --format t20 --gender male    # ratings for every month (as-of priors)
$PY ml/models/ability/train.py --format t20 --gender female
```

ODI and Test: download Cricsheet `odis_json.zip` and `tests_json.zip` (as
`ml/ingest/download.py` does) and extract them into `data/raw/cricsheet/{odis,tests}/`. Then run
`parse.py --format odi|test` and `match_info.py --format odi|test`.

## 1. Audit and baselines

```bash
$PY ml/experiments/data_audit.py --gender male          # results/data_audit_t20_male.json
$PY -c "from ml.evaluate.backtest import backtest; print(backtest('t20','male'))"  # reproduces 57.82%
$PY ml/experiments/original_baseline.py                 # original logistic under the protocol
# The simulator rows of MODEL_EVALUATION.md section 2 came from an older simulator_backtest.py (in Git history)
```

`original_baseline.py` needs the pre-audit ratings in
`data/processed/_backup_pre_audit/models/ability/male/ratings.parquet`.

## 2. Model search (validation folds 2023/2024/2025 only)

```bash
$PY ml/experiments/run_experiments.py --suite elo_grid      # 6 feature configs
$PY ml/experiments/run_experiments.py --suite grid2
$PY ml/experiments/run_experiments.py --suite grid3
$PY ml/experiments/run_experiments.py --suite grid4
$PY ml/experiments/run_experiments.py --suite models    --fcfg fc_hl180_k4
$PY ml/experiments/run_experiments.py --suite baselines --fcfg fc_hl180_k4
$PY ml/experiments/run_experiments.py --suite ablation  --fcfg fc_hl180_k4
$PY ml/experiments/ceiling_analysis.py
```

Each run appends one JSON line to `ml/experiments/registry.jsonl`. The line records the id,
dataset hash, feature config, model spec, seed, per-fold metrics, runtime and notes. Feature
tables are cached in `ml/experiments/cache/` (git-ignored); delete the cache to rebuild. Every
evaluation goes through `common.pre_holdout`, which drops matches dated 2026-01-01 or later and
asserts that it did.

The final candidates (`final_cand_*` in the registry) and the chosen specs are in
`ml/experiments/choice_t20_male.json`.

## 3. Freeze, train and evaluate the holdout once

```bash
$PY ml/experiments/train_final.py --choice ml/experiments/choice_t20_male.json
#   -> ml/experiments/FROZEN_CONFIG.json and data/processed/models/match/t20_male/
$PY ml/experiments/evaluate_holdout.py --format t20 --gender male
#   -> results/holdout_t20_male.json and a marker; a second run is refused without --allow-repeat
$PY ml/experiments/holdout_baselines.py                 # frozen baselines on the holdout, for context
$PY ml/experiments/write_ui_metrics.py --format t20 --gender male   # metrics served by GET /results
$PY ml/experiments/other_formats.py                     # same recipe: t20 women, ODI, Test
$PY ml/experiments/confident_picks.py                   # firm-call cut-offs, validation only
$PY ml/experiments/confident_picks.py --holdout         # score them once on 2026 (marker refuses a repeat)
```

`confident_picks.py` writes `ml/models/match/confident_picks.json` (committed; read by the API).
Re-run `write_ui_metrics.py` afterwards so `GET /results` carries the firm-call numbers.

`train_final.py` is deterministic: the logistic regression is lbfgs and there is no randomness
in the features. Re-running it on the same data reproduces the same weights. This was verified: the maximum
coefficient difference is 0.0 and the Platt slope is 1.429. Note that a re-run rewrites
`FROZEN_CONFIG.json` with a new `frozen_at` timestamp. The timestamp of the configuration
actually used for the holdout is the `frozen_at` recorded in `results/holdout_t20_male.json`
(2026-12-27T07:25:12; holdout evaluated at 07:25:58). To refresh the
production state with new matches, re-parse, re-run `match_info.py`, then re-run
`train_final.py`.

## 4. Version 2 of the T20 models (30 December 2026)

Choices use 2023–25, and 2020–22 is a confirmation set. Everything from 2026 on is dropped on load,
except in the two scripts marked "holdout".

```bash
$PY ml/experiments/match_v2.py --gender male            # rating features; also --gender female
$PY ml/experiments/generalisation_v2.py --gender male   # overfitting checks, results/generalisation_v2_*
$PY ml/experiments/ext_eval.py --gender male            # unseen competitions (needs the extra Cricsheet leagues)
$PY ml/experiments/club_ceiling.py                      # how predictable men's club matches are
$PY ml/experiments/train_final_v2.py --choice ml/experiments/choice_t20_male_v2.json --freeze
$PY ml/experiments/evaluate_holdout_v2.py --format t20 --gender male   # holdout; refuses a second run
$PY ml/experiments/confident_picks_v2.py                # firm-call cut-offs, validation only
$PY ml/experiments/confident_picks_v2.py --holdout      # holdout; score them on 2026
$PY ml/experiments/write_ui_metrics_v2.py               # metrics and confident_picks.json the API serves
```

Refit for serving (1 January 2027). The check uses 2023–25 only; the refit is never scored on 2026:

```bash
$PY ml/experiments/refresh_check.py --choice ml/experiments/choice_t20_male_v2.json   # results/refresh_check_*
$PY ml/experiments/train_final_v2.py --choice ml/experiments/choice_t20_male_v2.json --refresh
```

Tried and not shipped: `match_v3_club*.py` (extra club features) and `match_v4_*.py` (more
competitions, and stacking the simulator). Neither showed a clear validation gain with no loss on
the confirmation years, so neither was scored on 2026.

## 5. Simulator and XI selector (30 December 2026)

```bash
$PY ml/models/ball/build_ratings.py --through 2027-01-01   # the simulator's player ratings
$PY ml/experiments/sim_baseline.py                         # the old engine, ~15 min
$PY ml/experiments/sim_eval.py --build ratings             # as-of ratings, ~3 min
$PY ml/experiments/simulator_backtest.py                   # before/after on 2024-25, results/simulator_v2.json
$PY ml/experiments/xi_fit.py                               # constants in ml/optimize/value_params.json
$PY -m ml.experiments.xi_validate --gender male --from 2024 --to 2025   # overlap with the real XIs
```

## 6. Tests

```bash
$PY -m pytest -q tests/leakage tests/ml tests/unit/test_ability.py tests/simulator
$PY -m pytest -q        # whole suite
```

## 7. Restoring the original baseline

The pre-audit metrics and ability ratings are in `data/processed/_backup_pre_audit/`. Copy
`metrics/*` and `models/ability/male/*` back to restore what the UI showed before the audit.
