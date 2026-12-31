"""As-of simulator signals for the match model (v4 stack experiments, T20 men).

League rates and priors of the outcome ratings are fitted on data before 2017, the
ratings walk forward monthly, so every value for 2017-2025 uses earlier data only.
Two signals per match, oriented side batting first minus second:

* sim_p : simulated win probability of the side batting first (400 innings pairs)
* or_bat, or_bowl : expected run margin straight from the ratings, no simulation

Caveat: the rating hyperparameters and engine settings were tuned by the simulator
work on 2021-2023, inside both the validation and the confirmation years.

    python ml/experiments/match_v4_sim.py
"""

from __future__ import annotations

import pickle
import time

import numpy as np
import pandas as pd

from ml.experiments import sim_eval as S  # noqa: N812
from ml.experiments.common import CACHE
from ml.experiments.sim_data import load

START, END = "2017-01-01", "2026-01-01"
# expected share of an innings by batting position, and of overs by phase
SHARE = np.array([19, 18, 17, 15, 13, 11, 9, 7, 5, 3.5, 2.5])
SHARE = SHARE / SHARE.sum() * 120
PHASE_W = np.array([0.3, 0.5, 0.2])
WICKET = np.array([6.0, 5.5, 3.5])  # runs lost with a wicket, by phase
RUNS = np.array([0, 1, 2, 3, 4, 6, 0, 1, 1.5])


def value(effects: np.ndarray) -> np.ndarray:
    """(players, 3, 9) log effects -> run value per ball against average opposition."""
    p = np.stack([[c[k] for k in S.NAMES] for c in S.cards(effects)])
    return ((p @ RUNS - p[..., 6] * WICKET) @ PHASE_W).ravel()


def margins(m, rec) -> dict:
    side = {}
    for tag, t in (("1", m.first), ("2", m.second)):
        r = rec["sides"][t]
        work = np.minimum(np.nan_to_num(r["per_match"], nan=0.0), 20) / 20
        bowl = -value(r["bowl"])
        top = np.argsort(-(bowl + 0.25 * work), kind="stable")[:5]
        side["bat" + tag] = float(value(r["bat"])[:11] @ SHARE[: len(r["bat"][:11])])
        side["bowl" + tag] = float(bowl[top].mean() * 120)
    return {
        "match_id": m.match_id,
        "or_bat": side["bat1"] - side["bat2"],
        "or_bowl": side["bowl1"] - side["bowl2"],
    }


def sim_table() -> pd.DataFrame:
    path = CACHE / "v4_sim_t20_male.parquet"
    if path.exists():
        return pd.read_parquet(path)
    t0 = time.time()
    if not (S.CACHE / "eval_v4.pkl").exists():
        S.build_ratings(fit_end=START, start=START, end=END, name="v4")
        print(f"ratings {time.time() - t0:.0f}s", flush=True)
    ms = load(START, END)
    with open(S.CACHE / "eval_v4.pkl", "rb") as f:
        recs = pickle.load(f)["matches"]
    M = pd.DataFrame([margins(m, recs[m.match_id]) for m in ms])
    del recs
    r = S.run(ms, n_sims=400, jobs=5, name="v4").reset_index()
    out = r[["match_id", "p", "mean1", "mean2", "y"]].rename(columns={"p": "sim_p", "y": "y_first"})
    out["first"] = [m.first for m in ms]
    out = out.merge(M, on="match_id")
    out.to_parquet(path, index=False)
    print(f"total {time.time() - t0:.0f}s", flush=True)
    return out


if __name__ == "__main__":
    T = sim_table()
    d = T["or_bat"] + T["or_bowl"]
    print(T.describe().round(3).to_string())
    print("sim acc", ((T["sim_p"] > 0.5) == T["y_first"]).mean(), "margin acc", ((d > 0) == T["y_first"]).mean())  # fmt: skip
