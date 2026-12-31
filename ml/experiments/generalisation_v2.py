"""
Does the frozen v2 match model generalise? Pre-toss model, matches before
2026-01-01 only. Diagnostics, not model selection: v2 is not changed here.

    python ml/experiments/generalisation_v2.py --gender male

Writes results/generalisation_v2_t20_<gender>.json.
"""

from __future__ import annotations

import argparse
import copy
import json

import numpy as np
import pandas as pd

from ml.experiments.common import CACHE, EXP_DIR, fold_metrics, fold_split, pre_holdout, record
from ml.experiments.match_v2 import CONF, VAL
from ml.models.match.features import ANTISYMMETRIC
from ml.models.match.model import LGBMModel, fit_spec
from ml.models.match.ratings import RATING_FEATURES

YEARS = (*CONF, *VAL)
LG = {
    "t20_blast": "blast",
    "natwest_t20_blast": "blast",
    "vitality_blast": "blast",
    "vitality_blast_men": "blast",
}


def frame(gender: str) -> pd.DataFrame:
    B = pre_holdout(pd.read_parquet(CACHE / f"features_t20_{gender}_v2base.parquet"))
    F = B.merge(pd.read_parquet(CACHE / f"ratings_t20_{gender}_v2.parquet"), on="match_id")
    F["intl"] = (F["team_type"] == "international").astype(float)
    F["lg"] = np.where(F["intl"] > 0, "international", F["league_id"].replace(LG))
    n: dict = {}
    prior = np.zeros(len(F))
    F = F.sort_values(["date", "match_id"]).reset_index(drop=True)
    for _, d in F.groupby("date", sort=True):
        for i, a, b in zip(d.index, d["team1"], d["team2"], strict=True):
            prior[i] = min(n.get(a, 0), n.get(b, 0))
        for t in (*d["team1"], *d["team2"]):
            n[t] = n.get(t, 0) + 1
    F["prior_min"] = prior
    return F


def with_c(spec: dict, C: float) -> dict:
    s = copy.deepcopy(spec)
    for k in ("international", "club"):
        s[k]["C"] = C
    return s


def met(y, p) -> dict:
    m = fold_metrics(np.asarray(y, float), np.asarray(p, float))
    return {k: m[k] for k in ("n", "accuracy", "log_loss")}


def oot(F, fit, years) -> pd.DataFrame:
    """fit(train) -> predictor; out-of-time predictions pooled over fold years."""
    out = []
    for yr in years:
        tr, va = fold_split(F, yr)
        out.append(va.assign(p=fit(tr)(va), fold=yr))
    return pd.concat(out, ignore_index=True)


def calib(y, p) -> dict:
    """Slope and intercept of y on logit(p), with standard errors."""
    z = np.log(p / (1 - p))
    X = np.column_stack([np.ones(len(z)), z])
    b = np.array([0.0, 1.0])
    for _ in range(50):
        q = 1 / (1 + np.exp(-X @ b))
        H = (X * (q * (1 - q))[:, None]).T @ X
        b = b + np.linalg.solve(H, X.T @ (y - q))
    se = np.sqrt(np.diag(np.linalg.inv(H)))
    return {
        "n": len(y),
        "slope": round(float(b[1]), 3),
        "slope_se": round(float(se[1]), 3),
        "intercept": round(float(b[0]), 3),
        "intercept_se": round(float(se[0]), 3),
    }


def big_gbm(feats, anti):
    prm = {"num_leaves": 127, "min_data_in_leaf": 5, "lambda_l2": 0.0, "learning_rate": 0.05,
           "feature_fraction": 1.0, "bagging_fraction": 1.0, "num_threads": 6}  # fmt: skip

    def fit(tr):
        m = LGBMModel(features=feats, antisym=[f for f in feats if f in anti], params=prm)
        m.fit(tr, tr["y"].to_numpy(), fixed_rounds=500)
        return m.predict_proba

    return fit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gender", default="male")
    gender = ap.parse_args().gender
    F = frame(gender)
    spec = json.loads((EXP_DIR / f"choice_t20_{gender}_v2.json").read_text())["models"]["pre_toss"]
    anti = ANTISYMMETRIC | set(RATING_FEATURES)
    rng = np.random.default_rng(20260101)

    def v2(s=spec):
        return lambda tr: fit_spec(s, tr, anti).predict_proba

    res: dict = {"note": "pre-toss v2 recipe; matches before 2026-01-01 only"}

    # 1. overfit gap: same rows seen in training, same rows held out at random, next year
    gap = {}
    for yr in YEARS:
        tr, va = fold_split(F, yr)
        tr = tr.reset_index(drop=True)
        f = v2()(tr)
        part = rng.integers(0, 5, len(tr))
        cv = np.zeros(len(tr))
        for k in range(5):
            cv[part == k] = v2()(tr[part != k])(tr[part == k])
        gap[str(yr)] = {
            "train_in_sample": met(tr["y"], f(tr)),
            "train_5fold_cv": met(tr["y"], cv),
            "next_year": met(va["y"], f(va)),
        }
    res["overfit_gap"] = gap

    def summary(fit, years=VAL):
        """Pooled in-sample and out-of-time metrics over fold years."""
        a, b = [], []
        for yr in years:
            tr, va = fold_split(F, yr)
            f = fit(tr)
            a.append(tr[["y"]].assign(p=f(tr)))
            b.append(va[["y"]].assign(p=f(va)))
        a, b = pd.concat(a), pd.concat(b)
        return {"train": met(a["y"], a["p"]), "out_of_time": met(b["y"], b["p"])}

    # 2. learning curves
    curve = {}
    for n in (1, 2, 4, 8, None):

        def recent(tr, n=n):
            if n:
                tr = tr[tr["date"] >= tr["date"].max() - pd.DateOffset(years=n)]
            return v2()(tr)

        curve[f"last_{n}_years" if n else "all_years"] = summary(recent)["out_of_time"]
    for frac in (0.1, 0.25, 0.5, 0.75, 1.0):
        runs = []
        for _ in range(1 if frac == 1 else 6):

            def part_fit(tr, frac=frac):
                return v2()(tr[rng.random(len(tr)) < frac])

            runs.append(summary(part_fit)["out_of_time"])
        curve[f"random_{int(frac * 100)}pct"] = {
            k: round(float(np.mean([r[k] for r in runs])), 5) for k in ("accuracy", "log_loss")
        } | {"runs": len(runs)}
    res["learning_curve_2023_2025"] = curve

    # 3. regularisation path (the chosen C is 1.0)
    res["regularisation_path_2023_2025"] = {
        f"C={c:g}": summary(v2(with_c(spec, c)))
        for c in (1e-5, 1e-4, 1e-3, 1e-2, 0.1, 1, 10, 100, 1e4)
    }

    # 4. bracket: too simple, v2, too complex
    feats = spec["club"]["features"]
    elo = {"kind": "logit", "features": ["d_t_elo"], "C": 1.0, "platt": True}
    res["bracket_2023_2025"] = {
        "elo_only_1_feature": summary(v2(elo)),
        "v2": summary(v2()),
        "large_gbm_127_leaves_500_trees": summary(big_gbm([*feats, "intl"], anti)),
    }

    # 5. calibration, teams put in alphabetical order (file order hints at who batted first)
    P = oot(F, v2(), YEARS)
    flip = (P["team1"] > P["team2"]).to_numpy()
    y = np.where(flip, 1 - P["y"], P["y"])
    p = np.where(flip, 1 - P["p"], P["p"])
    cal = {
        str(k): calib(y[(P["fold"] == k).to_numpy()], p[(P["fold"] == k).to_numpy()]) for k in YEARS
    }
    for seg, m in (("international", P["intl"] > 0), ("club", P["intl"] == 0)):
        for lab, ys in (("2020_2022", CONF), ("2023_2025", VAL)):
            k = (m & P["fold"].isin(ys)).to_numpy()
            cal[f"{seg}_{lab}"] = calib(y[k], p[k])
    k = P["fold"].isin(VAL).to_numpy()
    cal["all_2023_2025"] = calib(y[k], p[k])
    res["calibration"] = cal

    # 6. competitions and teams the weights never saw
    V = P[k]
    loco = {}
    for lg, g in V[V["intl"] == 0].groupby("lg"):
        if len(g) < 40:
            continue
        held = []
        for yr in VAL:
            tr, va = fold_split(F, yr)
            va = va[va["lg"] == lg]
            if len(va):
                held.append(va[["y"]].assign(p=v2()(tr[tr["lg"] != lg])(va)))
        h = pd.concat(held)
        loco[lg] = {
            "league_in_training": met(g["y"], g["p"]),
            "league_left_out": met(h["y"], h["p"]),
        }
    res["leave_one_club_league_out"] = loco
    res["by_prior_matches_of_newer_team"] = {
        seg: {
            lab: met(g["y"], g["p"])
            for lab, lo, hi in (
                ("0-9", 0, 10),
                ("10-29", 10, 30),
                ("30-99", 30, 100),
                ("100+", 100, 1e9),
            )
            if len(g := V[(V["intl"] == s) & (V["prior_min"] >= lo) & (V["prior_min"] < hi)]) >= 20
        }
        for seg, s in (("international", 1.0), ("club", 0.0))
    }

    # 7. shuffled labels
    perm = []
    for _ in range(10):

        def shuffled(tr):
            return v2()(tr.assign(y=rng.permutation(tr["y"].to_numpy())))

        perm.append(summary(shuffled)["out_of_time"]["accuracy"])
    res["permutation_test"] = {
        "accuracy_mean": round(float(np.mean(perm)), 4),
        "accuracy_min": min(perm),
        "accuracy_max": max(perm),
        "runs": len(perm),
    }
    path = EXP_DIR / "results" / f"generalisation_v2_t20_{gender}.json"
    path.write_text(json.dumps(res, indent=2))
    record({"id": f"{gender}/v2/generalisation_report", "result_file": path.name,
            "observations": "diagnostics of the frozen v2 recipe; no choice made from them"})  # fmt: skip
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
