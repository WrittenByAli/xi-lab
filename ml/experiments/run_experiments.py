"""
Match-outcome experiments under the rolling-origin protocol.

Folds: validation years 2023, 2024, 2025; each trains only on labelled
matches dated before 1 January of the fold year. Matches dated >= 2026-01-01
(the frozen holdout) are removed by `common.pre_holdout` before any metric is
computed. Every run appends one line to ml/experiments/registry.jsonl.

    python ml/experiments/run_experiments.py --suite elo_grid
    python ml/experiments/run_experiments.py --suite models --fcfg <name>
    python ml/experiments/run_experiments.py --suite baselines
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

from ml.experiments.common import (
    CACHE,
    FOLDS,
    dataset_hash,
    fold_metrics,
    fold_split,
    record,
    summarise,
)
from ml.models.match.features import (
    ANTISYMMETRIC,
    POST_TOSS_FEATURES,
    PRE_TOSS_FEATURES,
    FeatureConfig,
    build_features,
    load_inputs,
)
from ml.models.match.model import fit_spec

FEATURE_CONFIGS = {
    "fc_default": FeatureConfig(),
    "fc_k_low": FeatureConfig(player_k=12.0, team_k=16.0),
    "fc_k_high": FeatureConfig(player_k=40.0, team_k=48.0),
    "fc_k_vhigh": FeatureConfig(player_k=64.0, team_k=64.0),
    "fc_hl365": FeatureConfig(half_life_days=365.0),
    "fc_hl1460": FeatureConfig(half_life_days=1460.0),
    # second round, after elo_grid: combine the two best single changes
    "fc_hl365_klow": FeatureConfig(half_life_days=365.0, player_k=12.0, team_k=16.0),
    "fc_hl180_klow": FeatureConfig(half_life_days=180.0, player_k=12.0, team_k=16.0),
    "fc_hl365_kmix": FeatureConfig(half_life_days=365.0, player_k=40.0, team_k=16.0),
    # third round
    "fc_hl90_klow": FeatureConfig(half_life_days=90.0, player_k=12.0, team_k=16.0),
    "fc_hl180_kvlow": FeatureConfig(half_life_days=180.0, player_k=8.0, team_k=12.0),
    # fourth (last) round of the feature-config search
    "fc_hl180_k4": FeatureConfig(half_life_days=180.0, player_k=4.0, team_k=8.0),
    "fc_hl180_kp8_t24": FeatureConfig(half_life_days=180.0, player_k=8.0, team_k=24.0),
}


def get_features(name: str, fmt: str = "t20", gender: str = "male", inp=None) -> pd.DataFrame:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"features_{fmt}_{gender}_{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    cfg = FEATURE_CONFIGS[name]
    inp = inp or load_inputs(fmt, gender)
    F = build_features(inp, cfg)
    F.to_parquet(path, index=False)
    return F


def _expected(d, scale=400.0):
    return 1.0 / (1.0 + 10.0 ** (-np.asarray(d, float) / scale))


# ── model specs ────────────────────────────────────────────────────────────


def predict_spec(spec: dict, tr: pd.DataFrame, va: pd.DataFrame) -> np.ndarray:
    kind = spec["kind"]
    if kind == "elo_raw":
        return _expected(va[spec["feature"]].to_numpy())
    if kind == "const_team1":
        return np.full(len(va), tr["y"].mean())
    if kind == "side_rule":  # always back the side given by column (toss / bat-first)
        col = spec["column"]
        sa_tr = (tr[col] == tr["team1"]).to_numpy()
        won_tr = np.where(sa_tr, tr["y"], 1 - tr["y"])
        rate = float(np.nanmean(won_tr[tr[col].notna().to_numpy()]))
        sa = (va[col] == va["team1"]).to_numpy()
        known = va[col].notna().to_numpy()
        return np.where(~known, 0.5, np.where(sa, rate, 1 - rate))
    if kind == "home_city":
        d = va["d_city_share"].to_numpy()
        trd = tr["d_city_share"].to_numpy()
        mk = trd != 0
        rate = float(
            np.mean(np.where(trd[mk] > 0, tr["y"].to_numpy()[mk], 1 - tr["y"].to_numpy()[mk]))
        )
        return np.where(d > 0, rate, np.where(d < 0, 1 - rate, 0.5))
    if kind in ("logit", "lgbm", "ensemble"):
        return fit_spec(spec, tr, ANTISYMMETRIC).predict_proba(va)
    raise ValueError(kind)


def run_spec(
    exp_id: str,
    spec: dict,
    F: pd.DataFrame,
    fcfg: str,
    dhash: str,
    notes: str = "",
    save_preds: bool = False,
) -> dict:
    t0 = time.time()
    per_fold = {}
    preds = []
    for year in FOLDS:
        tr, va = fold_split(F, year, spec.get("train_start"))
        p = predict_spec(spec, tr, va)
        assert np.all(np.isfinite(p))
        per_fold[str(year)] = fold_metrics(va["y"].to_numpy(), p)
        if save_preds:
            preds.append(va[["match_id", "date", "y"]].assign(p=p, fold=year))
    s = summarise(per_fold)
    entry = {
        "id": exp_id,
        "dataset_hash": dhash,
        "feature_config": fcfg,
        "feature_config_values": FEATURE_CONFIGS[fcfg].to_dict()
        if fcfg in FEATURE_CONFIGS
        else None,
        "model": spec["kind"],
        "spec": spec,
        "training": "rolling-origin; train on labelled matches before fold year; holdout >= 2026 excluded",
        "seed": 42,
        "per_fold": per_fold,
        **s,
        "runtime_s": round(time.time() - t0, 2),
        "observations": notes,
    }
    record(entry)
    print(
        f"{exp_id:40s} acc={s['mean_accuracy']:.4f} ll={s['mean_log_loss']:.4f} br={s['mean_brier']:.4f}  "
        + " ".join(f"{y}:{v['accuracy']:.3f}" for y, v in per_fold.items()),
        flush=True,
    )
    if save_preds:
        CACHE.mkdir(parents=True, exist_ok=True)
        pd.concat(preds).to_parquet(
            CACHE / f"valpreds_{exp_id.replace('/', '__')}.parquet", index=False
        )
    return entry


LGB_DEFAULT: dict = {}
LGB_REG = {"num_leaves": 4, "min_data_in_leaf": 200, "lambda_l2": 30.0, "learning_rate": 0.02}


def suite_elo_grid(gender: str):
    inp = load_inputs("t20", gender)
    dh = dataset_hash("t20", gender)
    for name in FEATURE_CONFIGS:
        F = get_features(name, "t20", gender, inp)
        run_spec(
            f"{gender}/{name}/elo_team_raw", {"kind": "elo_raw", "feature": "d_t_elo"}, F, name, dh
        )
        run_spec(
            f"{gender}/{name}/elo_player_raw",
            {"kind": "elo_raw", "feature": "d_p_elo_mean"},
            F,
            name,
            dh,
        )
        run_spec(
            f"{gender}/{name}/logit_pre",
            {"kind": "logit", "features": PRE_TOSS_FEATURES, "C": 1.0},
            F,
            name,
            dh,
        )


def suite_grid2(gender: str, round3: int = 2):
    inp = load_inputs("t20", gender)
    dh = dataset_hash("t20", gender)
    names: tuple[str, ...] = ("fc_hl365_klow", "fc_hl180_klow", "fc_hl365_kmix")
    if round3 == 3:
        names = ("fc_hl90_klow", "fc_hl180_kvlow")
    elif round3 == 4:
        names = ("fc_hl180_k4", "fc_hl180_kp8_t24")
    for name in names:
        F = get_features(name, "t20", gender, inp)
        run_spec(
            f"{gender}/{name}/elo_player_raw",
            {"kind": "elo_raw", "feature": "d_p_elo_mean"},
            F,
            name,
            dh,
        )
        run_spec(
            f"{gender}/{name}/logit_pre",
            {"kind": "logit", "features": PRE_TOSS_FEATURES, "C": 1.0},
            F,
            name,
            dh,
        )


def suite_baselines(gender: str, fcfg: str):
    dh = dataset_hash("t20", gender)
    F = get_features(fcfg, "t20", gender)
    run_spec(
        f"{gender}/baseline/const_team1",
        {"kind": "const_team1"},
        F,
        fcfg,
        dh,
        "predicts Cricsheet team1 at the training base rate; exploits file orientation",
    )
    run_spec(
        f"{gender}/baseline/toss_winner",
        {"kind": "side_rule", "column": "toss_winner"},
        F,
        fcfg,
        dh,
    )
    run_spec(
        f"{gender}/baseline/bat_first",
        {"kind": "side_rule", "column": "bat_first_from_toss"},
        F,
        fcfg,
        dh,
    )
    run_spec(
        f"{gender}/baseline/home_city",
        {"kind": "home_city"},
        F,
        fcfg,
        dh,
        "back the side with the larger as-of share of past matches in this city; 0.5 when equal",
    )


def suite_models(gender: str, fcfg: str):
    dh = dataset_hash("t20", gender)
    F = get_features(fcfg, "t20", gender)
    pre, post = PRE_TOSS_FEATURES, POST_TOSS_FEATURES
    sym_ctx: list[str] = []  # no symmetric context features by default
    specs: dict[str, dict] = {
        "logit_pre_C0.1": {"kind": "logit", "features": pre, "C": 0.1},
        "logit_pre_C1": {"kind": "logit", "features": pre, "C": 1.0},
        "logit_pre_C1_from2015": {"kind": "logit", "features": pre, "C": 1.0, "train_start": 2015},
        "logit_pre_C1_recency3y": {
            "kind": "logit",
            "features": pre,
            "C": 1.0,
            "recency_half_life_years": 3,
        },
        "logit_post_C1": {"kind": "logit", "features": post, "C": 1.0},
        "logit_elo_only": {"kind": "logit", "features": ["d_p_elo_mean", "d_t_elo"], "C": 1.0},
        "lgbm_pre": {"kind": "lgbm", "features": pre + sym_ctx, "params": LGB_DEFAULT},
        "lgbm_pre_reg": {"kind": "lgbm", "features": pre + sym_ctx, "params": LGB_REG},
        "lgbm_pre_reg_platt": {"kind": "lgbm", "features": pre, "params": LGB_REG, "platt": True},
        "lgbm_post_reg": {"kind": "lgbm", "features": post, "params": LGB_REG},
    }
    specs["ens_pre_logit_lgbm"] = {
        "kind": "ensemble",
        "members": [specs["logit_pre_C1"], specs["lgbm_pre_reg"]],
    }
    specs["ens_post_logit_lgbm"] = {
        "kind": "ensemble",
        "members": [specs["logit_post_C1"], specs["lgbm_post_reg"]],
    }
    for k, s in specs.items():
        run_spec(f"{gender}/{fcfg}/{k}", s, F, fcfg, dh, save_preds=True)


def suite_ablation(gender: str, fcfg: str):
    """Drop-one-group ablation on the pre-toss logistic model."""
    dh = dataset_hash("t20", gender)
    F = get_features(fcfg, "t20", gender)
    groups = {
        "player_elo": ["d_p_elo_mean", "d_p_elo_top6"],
        "team_elo": ["d_t_elo"],
        "batting": ["d_bat_rpb", "d_bat_avg", "d_bat_index"],
        "bowling": ["d_bowl_cpb", "d_bowl_wpb", "d_bowl_depth"],
        "experience": ["d_exp_log_matches", "d_n_newcomers", "d_team_log_matches"],
        "form": ["d_form"],
        "home_venue": ["d_city_share", "d_venue_share"],
        "h2h": ["h2h"],
    }
    for g, cols in groups.items():
        feats = [f for f in PRE_TOSS_FEATURES if f not in cols]
        run_spec(
            f"{gender}/{fcfg}/ablate_minus_{g}",
            {"kind": "logit", "features": feats, "C": 1.0},
            F,
            fcfg,
            dh,
        )
    for g, cols in groups.items():
        run_spec(
            f"{gender}/{fcfg}/only_{g}", {"kind": "logit", "features": cols, "C": 1.0}, F, fcfg, dh
        )
    # Toss contribution on top of pre-toss
    for extra in (
        ["toss_a"],
        ["bat_first_a"],
        ["bat_first_a", "bf_x_venue"],
        ["bat_first_a", "bf_x_dpelo"],
    ):
        run_spec(
            f"{gender}/{fcfg}/pre_plus_{'+'.join(extra)}",
            {"kind": "logit", "features": PRE_TOSS_FEATURES + extra, "C": 1.0},
            F,
            fcfg,
            dh,
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--suite",
        required=True,
        choices=["elo_grid", "grid2", "grid3", "grid4", "baselines", "models", "ablation"],
    )
    ap.add_argument("--gender", default="male")
    ap.add_argument("--fcfg", default="fc_default")
    a = ap.parse_args()
    if a.suite == "elo_grid":
        suite_elo_grid(a.gender)
    elif a.suite == "grid2":
        suite_grid2(a.gender)
    elif a.suite == "grid3":
        suite_grid2(a.gender, round3=3)
    elif a.suite == "grid4":
        suite_grid2(a.gender, round3=4)
    elif a.suite == "baselines":
        suite_baselines(a.gender, a.fcfg)
    elif a.suite == "models":
        suite_models(a.gender, a.fcfg)
    else:
        suite_ablation(a.gender, a.fcfg)
    print(json.dumps({"done": a.suite}))
