"""Does the simulator pick the bowlers real captains picked? (2023, as-of ratings.)

For each side's first innings with the ball, the share of the overs actually bowled that went
to the five bowlers the rule names, for the old rule and several weights on usual workload.
"""

# ruff: noqa: N812

from __future__ import annotations

import pickle

import numpy as np
import pandas as pd

from ml.experiments import sim_eval as S
from ml.experiments.common import ROOT
from ml.experiments.sim_baseline import BOWL_ROLES
from ml.experiments.sim_data import CACHE, load


def main() -> None:
    b = pd.read_parquet(
        ROOT / "data/interim/t20/male/balls.parquet",
        columns=["match_id", "innings_no", "over", "bowler_id", "is_legal"],
    )
    matches = load("2023-01-01", "2024-01-01")
    b = b[(b["innings_no"] <= 2) & b["match_id"].isin({m.match_id for m in matches})]
    bowled = b.groupby(["match_id", "bowler_id"]).size().to_dict()
    S._init({})
    with open(CACHE / "eval_lgb.pkl", "rb") as f:
        old = pickle.load(f)
    share: dict[str, list[float]] = {}
    for m in matches:
        for team in (m.first, m.second):
            xi = m.xi[team]
            real = np.array([bowled.get((m.match_id, p), 0) for p in xi], dtype=float)
            if real.sum() < 60:
                continue
            o = old[m.match_id][team]
            pick = [i for i in range(len(xi)) if o["role"][i] in BOWL_ROLES][:5]
            rest = [i for i in range(len(xi)) if i not in pick]
            pick += sorted(rest, key=lambda i: -o["bowl_rating"][i])[: 5 - len(pick)]
            share.setdefault("old rule", []).append(real[pick].sum() / real.sum())
            side = S._DATA["matches"][m.match_id]["sides"][team]
            probs = S.cards(side["bowl"])
            for w in (0.0, 0.1, 0.25, 0.5, 1.0, 5.0):
                got = [int(c.player_id) for c in S.attack_of(side, probs, w, 5)]
                share.setdefault(f"workload credit {w}", []).append(real[got].sum() / real.sum())
            best = np.sort(real)[-5:].sum() / real.sum()
            share.setdefault("ceiling (actual top five)", []).append(best)
    for k, v in share.items():
        print(f"{k:28s} n={len(v)} share of balls {np.mean(v):.3f}")


if __name__ == "__main__":
    main()
