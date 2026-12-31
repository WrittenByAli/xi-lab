"""
v4 search: does the simulator, rating averaging or a monotone GBM add anything to
the frozen v2 model? Chosen on folds 2023-2025. Stack weights are fitted on
walk-forward predictions for earlier years only (2017 up to the year before).

    python ml/experiments/match_v4_search.py
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ml.experiments.common import CACHE, EXP_DIR, fold_split, record
from ml.experiments.generalisation_v2 import frame
from ml.experiments.match_v2 import VAL, fold_preds, paired, per_fold
from ml.experiments.match_v4_sim import sim_table
from ml.models.match.features import ANTISYMMETRIC
from ml.models.match.model import LGBMModel
from ml.models.match.ratings import RATING_FEATURES

V2 = json.loads((EXP_DIR / "choice_t20_male_v2.json").read_text())["models"]
KEEP = ["match_id", "date", "team_type", "y", "intl"]
SIM = ["or_bat", "or_bowl", "sim_z"]


def logit(p):
    p = np.clip(np.asarray(p, float), 0.005, 0.995)
    return np.log(p / (1 - p))


def add_sim(F: pd.DataFrame) -> pd.DataFrame:
    """Simulator signals turned to team1 minus team2; 0 where not available."""
    T = sim_table().copy()
    # the simulator's own bat-first bias, from years before the first fold used
    c = float(logit(T["sim_p"])[: int(len(T) * 0.3)].mean())
    T["sim_z"] = logit(T["sim_p"]) - c
    F = F.merge(T[["match_id", "first", *SIM]], on="match_id", how="left")
    s = np.where(F["first"] == F["team1"], 1.0, -1.0)
    F["has_sim"] = F["first"].notna().astype(float)
    for k in SIM:
        F[k] = (F[k] * s).fillna(0.0)
    F["or_net"] = F["or_bat"] + F["or_bowl"]
    return F


def walk(spec, F, first=2017, last=2025) -> pd.DataFrame:
    p = fold_preds(spec, F, range(first, last + 1))
    return p[["match_id", "fold"]].assign(z=logit(p["p"]))


def stack(F, Z, cols, years, by_segment=True, pen=5.0) -> pd.DataFrame:
    """Second stage: logistic on the v2 logit plus `cols`, fitted on earlier years'
    walk-forward rows. The v2 weight is shrunk to 1, the others to 0."""
    D = F.merge(Z, on="match_id")
    D = D[D["y"].notna()]
    out = []
    for yr in years:
        tr, va = D[D["fold"] < yr], D[D["fold"] == yr]
        for s in (1.0, 0.0) if by_segment else (None,):
            a = tr if s is None else tr[tr["intl"] == s]
            b = va if s is None else va[va["intl"] == s]
            sc = np.sqrt((a[cols] ** 2).mean()).to_numpy() + 1e-9
            # offset form: y ~ z + (w-1) z + others
            X = np.column_stack([a["z"], a[cols] / sc])
            w = offset_logit(X, a["y"].to_numpy(), a["z"].to_numpy(), pen)
            q = b["z"].to_numpy() + np.column_stack([b["z"], b[cols] / sc]) @ w
            out.append(b[KEEP].assign(p=1 / (1 + np.exp(-q)), fold=yr))
    return pd.concat(out, ignore_index=True)


def offset_logit(X, y, off, pen):
    b = np.zeros(X.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-(off + X @ b)))
        H = (X * (p * (1 - p))[:, None]).T @ X + pen * np.eye(X.shape[1])
        d = np.linalg.solve(H, X.T @ (y - p) - pen * b)
        b += d
        if np.abs(d).max() < 1e-9:
            break
    return b


def average(ps) -> pd.DataFrame:
    q = ps[0].sort_values("match_id").reset_index(drop=True)
    z = [logit(p.sort_values("match_id")["p"]) for p in ps]
    q["p"] = 1 / (1 + np.exp(-np.mean(z, axis=0)))
    return q


def monotone_gbm(F, feats, years, minus=("d_bowl_cpb", "d_n_newcomers")) -> pd.DataFrame:
    """Small trees, each strength feature constrained to push the right way."""
    up = {"d_rv_bat", "d_rv_bowl", "d_mg_player", "d_mg_team", "d_bat_rpb", "d_bat_avg",
          "d_bat_index", "d_bowl_wpb", "d_t_elo", "d_p_elo_mean", "d_p_elo_top6", "home",
          "or_bat", "or_bowl", "sim_z"}  # fmt: skip
    prm = {"num_leaves": 6, "min_data_in_leaf": 100, "lambda_l2": 20.0, "learning_rate": 0.03,
           "num_threads": 6,
           "monotone_constraints": [1 if f in up else -1 if f in minus else 0 for f in feats]}  # fmt: skip
    anti = [f for f in feats if f in ANTISYMMETRIC | set(RATING_FEATURES) | set(SIM)]
    out = []
    for yr in years:
        tr, va = fold_split(F, yr)
        cut = tr["date"].quantile(0.85)
        a, b = tr[tr["date"] < cut], tr[tr["date"] >= cut]
        m = LGBMModel(features=feats, antisym=anti, params=prm)
        m.fit(a, a["y"].to_numpy(), b, b["y"].to_numpy())
        n = max(20, m.best_iter_)
        m = LGBMModel(features=feats, antisym=anti, params=prm)
        m.fit(tr, tr["y"].to_numpy(), fixed_rounds=n)
        out.append(va[KEEP].assign(p=m.predict_proba(va), fold=yr))
    return pd.concat(out, ignore_index=True)


class Log:
    def __init__(self, base):
        self.base, self.n = base, 0

    def __call__(self, name, p, note=""):
        c = paired(self.base, p)
        m = p["team_type"] == "international"
        k = self.base["team_type"] == "international"
        seg = {t: paired(self.base[a], p[b]) for t, a, b in (("intl", k, m), ("club", ~k, ~m))}
        self.n += 1
        record({"id": f"male/v4/{name}", "dataset_hash": "t20_male rows before 2026-01-01",
                "folds": sorted(int(v) for v in p["fold"].unique()), "per_fold": per_fold(p),
                "paired_vs_v2": c, "by_segment": seg, "mean_accuracy": c["acc_b"],
                "mean_log_loss": c["ll_b"], "observations": "mean_* pooled over folds. " + note})  # fmt: skip
        print(f"{name:34s} acc {c['acc_b']:.4f} ({100 * c['d_acc']:+.1f}) ll {c['ll_b']:.5f} "
              f"d {c['d_ll']:+.5f} {c['d_ll_ci']} | intl {seg['intl']['d_ll']:+.4f} club "
              f"{seg['club']['d_ll']:+.4f} | "
              + " ".join(f"{v['log_loss']:.4f}" for v in per_fold(p).values()), flush=True)  # fmt: skip
        return p


def plus(spec, cols, drop=(), **kw):
    s = json.loads(json.dumps(spec))
    for k in ("international", "club"):
        s[k]["features"] = [f for f in s[k]["features"] if f not in drop] + list(cols)
        s[k].update(kw)
    return s


def rating_average(F, spec, names, years):
    ps = []
    base = F.drop(columns=RATING_FEATURES)
    for n in names:
        R = pd.read_parquet(CACHE / f"ratings_t20_male_{n}.parquet")
        ps.append(fold_preds(spec, base.merge(R, on="match_id"), years))
    return average(ps)


def main():
    F = add_sim(frame("male"))
    for moment in ("pre_toss", "post_toss"):
        spec = V2[moment]
        base = fold_preds(spec, F, VAL)
        log = Log(base)
        t = moment[:4].strip("_")
        log(f"{t}/v2", base)
        Z = walk(spec, F)
        log(f"{t}/stack_none", stack(F, Z, [], VAL), "recalibration only")
        log(f"{t}/stack_or", stack(F, Z, ["or_bat", "or_bowl"], VAL))
        log(f"{t}/stack_ornet", stack(F, Z, ["or_net"], VAL))
        log(f"{t}/stack_sim", stack(F, Z, ["sim_z"], VAL))
        log(f"{t}/stack_sim_or", stack(F, Z, SIM, VAL))
        log(f"{t}/stack_sim_pooled", stack(F, Z, ["sim_z"], VAL, by_segment=False))
        log(f"{t}/direct_or_from2017", fold_preds(plus(spec, SIM[:2], train_start=2017), F[F["date"] >= "2017"], VAL))  # fmt: skip
        log(f"{t}/v2_from2017", fold_preds(spec, F[F["date"] >= "2017"], VAL))
        log(f"{t}/direct_or", fold_preds(plus(spec, SIM[:2]), F, VAL), "0 before 2017")
        log(f"{t}/direct_sim_or", fold_preds(plus(spec, SIM), F, VAL), "0 before 2017")
        if moment == "post_toss":
            break
        names = ["v2", "hl365", "r2b", "r3hl3000", "lp800"]
        avg = log("pre/average_5_ratings", rating_average(F, spec, names, VAL))
        log("pre/average_3_ratings", rating_average(F, spec, ["v2", "r2b", "r3hl3000"], VAL))
        cs = [fold_preds(plus(spec, [], C=c), F, VAL) for c in (0.001, 0.01, 0.1, 1.0)]
        log("pre/average_4_C", average(cs))
        feats = [*spec["club"]["features"], "intl"]
        g = log("pre/monotone_gbm", monotone_gbm(F, feats, VAL))
        gs = log("pre/monotone_gbm_sim", monotone_gbm(F, [*feats, *SIM], VAL))
        log("pre/avg_v2_gbm", average([base, base, g]))
        log("pre/avg_v2_gbmsim", average([base, base, gs]))
        st = stack(F, Z, ["or_bat", "or_bowl"], VAL)
        log("pre/avg_stack_ratings_gbm", average([st, avg, gs]))
        # internationals: thin histories and mismatches
        F["thin"] = F["d_rv_net"] * (F["prior_min"] < 20)
        F["sat"] = np.tanh(F["d_rv_net"] / 40)
        log("pre/thin_teams", fold_preds(plus(spec, ["thin"]), F, VAL))
        log("pre/saturating_strength", fold_preds(plus(spec, ["sat"]), F, VAL))


if __name__ == "__main__":
    main()
