"""Club search, second round: league pooling, team-season effects, trees,
averages and toss variants. Same folds and logging as the first round."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ml.experiments.common import fold_split
from ml.experiments.match_v2 import VAL
from ml.experiments.match_v3_club_search import BASE, GROUPS, V2, Search, club_frame, club_spec
from ml.models.match.features import ANTISYMMETRIC
from ml.models.match.model import fit_spec

KEY = ["d_rv_net", "d_mg_net", "home", "d_exp_log_matches", "d_form"]


def ridge_logit(X, y, pen, steps=30):
    b = np.zeros(X.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-X @ b))
        H = (X * (p * (1 - p))[:, None]).T @ X + np.diag(pen)
        d = np.linalg.solve(H, X.T @ (y - p) - pen * b)
        b += d
        if np.abs(d).max() < 1e-8:
            break
    return b


def pooled_preds(F, years, feats, lam0, lam_lg):
    """Common slopes plus league deviations shrunk to zero (partial pooling)."""
    out = []
    for yr in years:
        tr, va = fold_split(F, yr)
        s = np.sqrt((tr[feats].fillna(0) ** 2).mean()).to_numpy() + 1e-9
        lgs = sorted(tr["lg"].unique())

        def design(D, s=s, lgs=lgs):
            X = D[feats].fillna(0).to_numpy(float) / s
            return np.hstack([X, *[X * (D["lg"] == g).to_numpy(float)[:, None] for g in lgs]])

        pen = np.r_[np.full(len(feats), lam0), np.full(len(feats) * len(lgs), lam_lg)]
        b = ridge_logit(design(tr), tr["y"].to_numpy(), pen)
        p = 1 / (1 + np.exp(-design(va) @ b))
        out.append(va[["match_id", "date", "team_type", "y"]].assign(p=p, fold=yr))
    return pd.concat(out, ignore_index=True)


def mean_preds(*ps):
    q = ps[0].copy()
    z = np.mean([np.log(p["p"] / (1 - p["p"])) for p in ps], axis=0)
    q["p"] = 1 / (1 + np.exp(-z))
    return q


def main():
    F = club_frame()
    S = Search(F)
    v2 = S.base
    pooled = {}
    for l0, l1 in ((10, 30), (30, 100), (100, 300)):
        pooled[l0, l1] = S.add(f"leaguepool_v2_{l0}_{l1}", preds=pooled_preds(F, VAL, BASE, l0, l1))
        S.add(f"leaguepool_key_{l0}_{l1}", preds=pooled_preds(F, VAL, KEY, l0, l1))
    small = S.add("key_only", club_spec(KEY, 0.1))
    near = ["matchup", "spinshare", "caps", "ncaps", "rv_ko", "mg_ko"]
    S.add("v2+matchup+stars+ko_C.01", club_spec([*BASE, *near], 0.01))
    best = S.add(
        "v2+matchup+ko_C.001", club_spec([*BASE, "matchup", "spinshare", "rv_ko", "mg_ko"], 0.001)
    )
    every = [*BASE, *dict.fromkeys(c for v in GROUPS.values() for c in v)]
    prm = {
        "num_leaves": 3,
        "min_data_in_leaf": 150,
        "lambda_l2": 50.0,
        "learning_rate": 0.02,
        "num_threads": 2,
    }
    anti = ANTISYMMETRIC | set(every)
    gb = []
    for yr in VAL:
        tr, va = fold_split(F, yr)
        m = fit_spec({"kind": "lgbm", "features": every, "params": prm, "platt": True}, tr, anti)
        gb.append(va[["match_id", "date", "team_type", "y"]].assign(p=m.predict_proba(va), fold=yr))
    g = S.add("lgbm_all", preds=pd.concat(gb, ignore_index=True))
    S.add("avg_v2+pool+lgbm", preds=mean_preds(v2, pooled[30, 100], g))
    S.add("avg_v2+key+matchup_ko", preds=mean_preds(v2, small, best))

    # after the toss
    F["bf_vl"] = F["bat_first_a"] * F["vlevel"] / 10
    F["bf_ko"] = F["bat_first_a"] * F["ko"]
    post = V2["post_toss"]["club"]
    b0 = S.add("post_v2_club", post)
    for n, c in {
        "bfxvenue": ["bf_x_venue", "bf_x_global"],
        "bfxvenue+level": ["bf_x_venue", "bf_x_global", "bf_vl", "bf_ko"],
        "toss": ["toss_a"],
    }.items():
        S.add(f"post_v2+{n} (vs post v2)", club_spec([*post["features"], *c]), base=b0)
    S.add("post_leaguepool (vs post v2)",
          preds=pooled_preds(F, VAL, [*post["features"], "bf_x_venue"], 30, 100), base=b0)  # fmt: skip
    S.add("post_matchup_ko_C.001 (vs post v2)",
          club_spec([*post["features"], "matchup", "spinshare", "rv_ko", "mg_ko"], 0.001), base=b0)  # fmt: skip
    print(json.dumps({"runs": "done"}))


if __name__ == "__main__":
    main()
