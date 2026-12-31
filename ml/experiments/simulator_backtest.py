"""
Backtest the Monte Carlo simulator against real results: every labelled 2024-2025 T20 men's
match, before and after the engine rewrite. Results go to results/simulator_v2.json.

Everything was chosen on 2023 and earlier (ball log loss on 2023, match log loss on
2021-2023). League rates and priors are fitted before 2023; player ratings, batting positions
and workloads are as of the first day of each match's month. The holdout (2026 on) is dropped
on load.

This does not go through ml.simulate.cards.build_cards: that serves each player's LATEST
rating, which would leak later matches into a backtest. ml/experiments/sim_eval.py builds the
same cards from as-of ratings. The version of this script before the rewrite, whose numbers
are in results/simulator_backtest.json, is in Git history; its engine is in sim_baseline.py.

    python ml/experiments/sim_baseline.py                  # old engine, ~15 min
    python ml/experiments/sim_eval.py --build ratings      # as-of ratings, ~3 min
    python ml/experiments/simulator_backtest.py            # ~2 min
"""

from __future__ import annotations

import json
import pickle

import numpy as np
import pandas as pd

from ml.evaluate.metrics import full_report
from ml.experiments import sim_eval
from ml.experiments.common import ROOT
from ml.experiments.sim_data import CACHE, load


def lgb_as_ratings() -> None:
    """The old LightGBM cards restated against the league, to run them in the new engine."""
    with open(CACHE / "eval_lgb.pkl", "rb") as f:
        old = pickle.load(f)
    with open(CACHE / "eval_ratings.pkl", "rb") as f:
        new = pickle.load(f)
    refs = {}
    for k in ("bat", "bowl"):
        refs[k] = np.mean([np.log(s[k]).mean(0) for m in old.values() for s in m.values()], axis=0)
    for mid, sides in old.items():
        rec = new["matches"][mid]
        rec["venue"] = np.zeros(9)  # the ground is inside the LightGBM cards already
        for team, s in sides.items():
            work = [3.0 if r == "pure_bowl" else 2.0 if r == "bowl_allrounder" else 1.0
                    if r == "bat_allrounder" else 0.0 for r in s["role"]]  # fmt: skip
            rec["sides"][team] |= {k: np.log(s[k]) - refs[k] for k in ("bat", "bowl")}
            rec["sides"][team]["per_match"] = 6.0 * np.array(work)
    new["matches"] = {k: v for k, v in new["matches"].items() if k in old}
    with open(CACHE / "eval_lgbnew.pkl", "wb") as f:
        pickle.dump(new, f)


def main() -> None:
    ms = load("2024-01-01", "2026-01-01")
    ids = [m.match_id for m in ms]
    lgb_as_ratings()
    old = pd.read_parquet(CACHE / "old_asof.parquet").set_index("match_id").loc[ids]
    listed = pd.read_parquet(CACHE / "old_listed.parquet").set_index("match_id").loc[ids]
    runs = {
        "old engine (listed order, as first published)": listed,
        "old engine": old,
        "new engine, old LightGBM ball model": sim_eval.run(ms, n_sims=1000, name="lgbnew"),
        "new engine + outcome ratings": sim_eval.run(ms, n_sims=1000),
    }
    y = old["y"].to_numpy()
    out = {}
    for name, d in runs.items():
        p = d["p"].to_numpy()
        for lab, k in (
            ("2024-25", old.year > 0),
            ("2024", old.year == 2024),
            ("2025", old.year == 2025),
        ):
            s = sim_eval.summarise(f"{lab} {name}", y[k], p[k])
            if lab == "2024-25":
                rep = full_report(y, p)
                out[name] = {k2: rep[k2] for k2 in ("n", "accuracy", "accuracy_ci95", "log_loss",
                             "log_loss_ci95", "brier", "ece")}  # fmt: skip
                out[name] |= {"slope": s["slope"], "sd_p": round(s["sd_p"], 4),
                              "minus_old": sim_eval.paired(y, old["p"].to_numpy(), p)}  # fmt: skip
        print("   ", json.dumps(out[name]))
        d.to_parquet(CACHE / f"report_{list(runs).index(name)}.parquet")
    (ROOT / "ml/experiments/results/simulator_v2.json").write_text(json.dumps(out, indent=2) + "\n")


if __name__ == "__main__":
    main()
