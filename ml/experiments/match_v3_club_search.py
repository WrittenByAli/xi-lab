"""
Club-only model search on folds 2023-2025 against the frozen v2 club member.
Every run is logged. `club_frame` is shared with the confirmation script.
"""

from __future__ import annotations

import json

import pandas as pd

from ml.experiments.common import CACHE, EXP_DIR, pre_holdout, record
from ml.experiments.match_v2 import VAL, fold_preds, paired, per_fold
from ml.experiments.match_v3_club import PHASES, table

V2 = json.loads((EXP_DIR / "choice_t20_male_v2.json").read_text())["models"]
BASE = V2["pre_toss"]["club"]["features"]
LG = {"natwest_t20_blast": "blast", "vitality_blast": "blast", "vitality_blast_men": "blast"}


def club_frame() -> pd.DataFrame:
    B = pre_holdout(pd.read_parquet(CACHE / "features_t20_male_v2base.parquet"))
    F = B.merge(pd.read_parquet(CACHE / "ratings_t20_male_v2.parquet"), on="match_id")
    F = F[F["team_type"] == "club"].reset_index(drop=True)
    sub = {}
    for p in (*PHASES, "spin", "pace", "club"):
        t = F[["match_id"]].merge(table(p), on="match_id", how="left").fillna(0.0)
        sub[p] = t
        F[f"{p}_bat"] = t["bat_a"] - t["bat_b"]
        F[f"{p}_bowl"] = t["bowl_a"] - t["bowl_b"]
        F[f"{p}_net"] = F[f"{p}_bat"] + F[f"{p}_bowl"]
    s, q = sub["spin"], sub["pace"]
    # A's batting preference for spin times B's spin share (against a 40% norm), minus the reverse
    pa, pb = s["bat_a"] - q["bat_a"], s["bat_b"] - q["bat_b"]
    ha, hb = q["spinshare_a"], q["spinshare_b"]
    F["matchup"] = pa * (hb - 0.4) - pb * (ha - 0.4)
    F["spinshare"] = ha - hb
    C = F[["match_id"]].merge(table("context"), on="match_id", how="left")
    for k in [c[:-2] for c in C.columns if c.endswith("_a")]:
        F[k] = (C[f"{k}_a"] - C[f"{k}_b"]).fillna(0.0)
    F["vlevel"], F["ko"] = C["vlevel"].fillna(0.0), C["ko"].fillna(0.0)
    F["style_v"] = (F["d_rv_bat"] - F["d_rv_bowl"]) * F["vlevel"] / 10
    F["spin_v"] = F["spinshare"] * F["vlevel"] / 10
    F["rv_ko"] = F["d_rv_net"] * F["ko"]
    F["mg_ko"] = F["d_mg_net"] * F["ko"]
    F["lg"] = F["league_id"].replace(LG)
    return F


def club_spec(feats, C=1.0, **k):
    return {"kind": "logit", "features": list(feats), "C": C, "platt": True, **k}


class Search:
    def __init__(self, F, years=VAL):
        self.F, self.years = F, years
        self.base = fold_preds(V2["pre_toss"]["club"], F, years)

    def add(self, name, spec=None, preds=None, base=None):
        p = fold_preds(spec, self.F, self.years) if preds is None else preds
        c = paired(self.base if base is None else base, p)
        record(
            {
                "id": f"male/v3club/{name}",
                "dataset_hash": "t20_male club matches before 2026-01-01",
                "folds": list(self.years),
                "spec": spec,
                "per_fold": per_fold(p),
                "paired_vs_v2_club": c,
                "mean_accuracy": c["acc_b"],
                "mean_log_loss": c["ll_b"],
                "observations": "club matches only; mean_* pooled over folds",
            }
        )
        f = " ".join(f"{v['accuracy']:.3f}/{v['log_loss']:.4f}" for v in per_fold(p).values())
        print(
            f"{name:26s} acc {c['acc_b']:.4f} ({100 * c['d_acc']:+.1f}) ll {c['ll_b']:.5f} "
            f"d {c['d_ll']:+.5f} {c['d_ll_ci']} | {f}",
            flush=True,
        )
        return p


GROUPS = {
    "phase_net": ["pp_net", "mid_net", "death_net"],
    "phase_batbowl": [f"{p}_{k}" for p in PHASES for k in ("bat", "bowl")],
    "paceSpin_matchup": ["matchup", "spinshare"],
    "clubonly_rating": ["club_bat", "club_bowl"],
    "venue_style": ["style_v", "spin_v"],
    "home_ground": ["hshare", "vnexp", "vres"],
    "season_form": ["swin", "sres"],
    "season_resid": ["sres"],
    "continuity": ["cont", "core"],
    "stars": ["caps", "ncaps"],
    "familiarity": ["lgexp", "tmexp"],
    "activity": ["act30"],
    "travel": ["away"],
    "knockout": ["rv_ko", "mg_ko"],
    "form": ["d_form"],
}


def main():
    F = club_frame()
    S = Search(F)
    S.add("v2_club", V2["pre_toss"]["club"])
    for g, cols in GROUPS.items():
        S.add(f"v2+{g}", club_spec([*BASE, *cols]))
    every = [*BASE, *dict.fromkeys(c for v in GROUPS.values() for c in v)]
    for C in (1.0, 0.01, 0.001):
        S.add(f"all_C{C}", club_spec(every, C))
    for C in (0.01, 0.001):
        S.add(f"v2feats_C{C}", club_spec(BASE, C))
    for y in (2014, 2017):
        S.add(f"v2feats_from{y}", club_spec(BASE, 0.01, train_start=y))


if __name__ == "__main__":
    main()
