"""Do simulated innings look like real ones? First innings of full-length matches.

python ml/experiments/sim_realism.py --start 2023-01-01 --end 2024-01-01
"""

# ruff: noqa: N812

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from ml.experiments import sim_eval as S
from ml.experiments.common import ROOT
from ml.experiments.sim_data import load
from ml.simulate import engine as E

PHASE = np.array([0] * 6 + [1] * 10 + [2] * 4)


def simulated(matches, n_sims: int = 200) -> dict:
    balls, outcomes, scores, wkts = np.zeros(11), np.zeros((20, 9)), [], []
    for m in matches:
        rec = S._DATA["matches"][m.match_id]
        a, b = rec["sides"][m.first], rec["sides"][m.second]
        bat = [E.BattingCard("", p) for p in S.cards(a["bat"][:11], rec["venue"])]
        ctx = E.MatchContext(bat, S.attack_of(b, S.cards(b["bowl"]), 0.25, 5), 20,
                             None, S.PHASES, S.NAMES)  # fmt: skip
        r = E.simulate_innings(
            ctx, n_sims, np.random.default_rng(0), E.draw_days(n_sims, 0)[0], track=True
        )
        balls += np.asarray(r.batter_balls)
        outcomes += np.asarray(r.over_outcomes)
        scores.append(r.scores)
        wkts.append(r.wickets)
    return _table(balls / len(matches), outcomes, np.concatenate(scores), np.concatenate(wkts))


def real(matches) -> dict:
    b = pd.read_parquet(ROOT / "data/interim/t20/male/balls.parquet")
    b = b[(b["innings_no"] == 1) & b["match_id"].isin({m.match_id for m in matches})]
    b = b[b["over"] < 20].assign(tot=b["runs_batter"] + b["runs_extras"])
    out = b.groupby(["over", "outcome_class"]).size().unstack(fill_value=0)
    g = b.groupby("match_id")
    order = pd.concat(
        [b[["match_id", "delivery_seq", "over", "batter_id"]],
         b[["match_id", "delivery_seq", "over", "non_striker_id"]]
         .rename(columns={"non_striker_id": "batter_id"}).assign(second=1)]
    ).fillna({"second": 0})  # fmt: skip
    order = order.sort_values(["match_id", "over", "delivery_seq", "second"], kind="stable")
    order = order.drop_duplicates(["match_id", "batter_id"])
    pos = order.groupby("match_id").cumcount().rename("pos")
    order = pd.concat([order[["match_id", "batter_id"]], pos], axis=1)
    f = b[~b["is_wide"]].merge(order, on=["match_id", "batter_id"])
    balls = np.bincount(np.minimum(f["pos"], 10), minlength=11) / b["match_id"].nunique()
    wk = b[b["outcome_class"] == "wicket"].groupby("match_id").size().reindex(g.size().index)
    return _table(balls, out[E.OUTCOME_CLASSES].to_numpy(float), g["tot"].sum().to_numpy(),
                  wk.fillna(0).to_numpy())  # fmt: skip


def _table(balls, outcomes, scores, wkts) -> dict:
    d = {"score mean": scores.mean(), "score sd": scores.std(), "wickets mean": wkts.mean(),
         "wickets sd": wkts.std()}  # fmt: skip
    for i, name in enumerate(S.NAMES):
        o = outcomes[i == PHASE].sum(0)
        o = o / o.sum()
        d[f"{name} wicket %"] = 100 * o[6]
        d[f"{name} four+six %"] = 100 * (o[4] + o[5])
        d[f"{name} dot %"] = 100 * o[0]
    for lo, hi in ((0, 2), (2, 4), (4, 7), (7, 11)):
        d[f"balls faced, positions {lo + 1}-{hi}"] = balls[lo:hi].sum()
    return {k: round(float(v), 2) for k, v in d.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default="2024-01-01")
    a = ap.parse_args()
    full = pd.read_parquet(ROOT / "data/interim/t20/male/matches.parquet")
    full = set(full.loc[~full["is_reduced"], "match_id"])
    ms = [m for m in load(a.start, a.end) if m.match_id in full]
    S._init({})
    r, s = real(ms), simulated(ms)
    print(f"{len(ms)} matches {a.start} to {a.end}")
    for k in r:
        print(f"{k:34s} real {r[k]:7.2f}  sim {s[k]:7.2f}")
    out = ROOT / "ml/experiments/results/sim_realism.json"
    done = json.loads(out.read_text()) if out.exists() else {}
    done[f"{a.start}..{a.end}"] = {"n": len(ms), "real": r, "simulated": s}
    out.write_text(json.dumps(done, indent=2) + "\n")
