"""
Backtest the Monte Carlo simulator (the model that actually produces the
app's win probabilities via POST /simulate) against real results.

Sample: a fixed random sample (seed 42) of labelled 2024-2025 T20 men's
matches (validation folds of the audit protocol; the ball model was trained
on <= 2022 and early-stopped on 2023, so 2024-25 is out-of-sample for it).
Holdout (>= 2026) is never touched.

Inputs per match, all as-of the match month (no leakage):
  * official playing XIs (xi order used as batting order),
  * snapshot features from the latest snapshot_month <= match month start
    (deliveries strictly before that date),
  * refreshed as-of ability ratings (role decides the 5 bowlers, as the API does),
  * venue_id and toss decision; the side batting first comes from the toss.

Variants:
  fixed    : engine after the audit fix; chase bowled by the first-batting
             side's top-5 bowlers.
  api_call : exactly what backend/app/routers/simulate.py passes after the
             fix (all 11 of team 1's cards as the chase attack).
  prefix   : the pre-audit engine behaviour (chase bowled by the chasing
             side's own attack), reproduced by passing an empty chase attack.

    python ml/experiments/simulator_backtest.py --n 300 --sims 2000
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

from ml.evaluate.metrics import full_report
from ml.experiments.common import ROOT, record
from ml.models.ball.train import BATTER_SNAPSHOT_FEATURES, BOWLER_SNAPSHOT_FEATURES
from ml.models.match.features import build_match_table, load_inputs
from ml.simulate.cards import CardContext, build_cards
from ml.simulate.engine import MatchContext, simulate_match

SNAP_COLS = BATTER_SNAPSHOT_FEATURES + BOWLER_SNAPSHOT_FEATURES
BOWL_ROLES = ("pure_bowl", "bowl_allrounder", "bat_allrounder")


def _asof_lookup(df: pd.DataFrame, cols: list[str]):
    df = df.sort_values("snapshot_month")
    idx = {}
    for pid, g in df.groupby("player_id", sort=False):
        idx[pid] = (g["snapshot_month"].to_numpy(), g[cols].to_numpy(object))
    return idx


def _get(idx, pid, month, cols):
    rec = idx.get(pid)
    if rec is None:
        return {}
    months, vals = rec
    i = np.searchsorted(months, np.datetime64(month), side="right") - 1
    if i < 0:
        return {}
    return dict(zip(cols, vals[i], strict=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--sims", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    inp = load_inputs("t20", "male")
    mt = build_match_table(inp)
    pool = mt[
        mt["y"].notna()
        & (mt["date"] >= "2024-01-01")
        & (mt["date"] < "2026-01-01")
        & mt["bat_first_from_toss"].notna()
    ]
    sample = pool.sample(n=min(a.n, len(pool)), random_state=a.seed).sort_values("date")

    snaps = pd.read_parquet(ROOT / "data/processed/snapshots/t20/male/snapshots.parquet")
    snap_cols = [c for c in SNAP_COLS + ["bat_hand", "bowl_type"] if c in snaps.columns]
    sidx = _asof_lookup(snaps, snap_cols)
    rat = pd.read_parquet(ROOT / "data/processed/models/ability/male/ratings.parquet")
    rcols = ["bat_rating", "bowl_rating", "role"]
    ridx = _asof_lookup(rat, rcols)
    xi = inp["xi"].sort_values(["match_id", "team", "xi_slot"])
    xi_map = xi.groupby(["match_id", "team"])["player_name"].apply(list).to_dict()

    res = {"fixed": [], "api_call": [], "prefix": []}
    t0 = time.time()
    for m in sample.itertuples(index=False):
        month = m.date.replace(day=1)
        bf = m.bat_first_from_toss
        bs = m.team2 if bf == m.team1 else m.team1
        rows = {}
        for team in (bf, bs):
            rr = []
            for pid in xi_map.get((m.match_id, team), []):
                r = {"player_id": pid, "bat_rating": 0.5, "bowl_rating": -50.0, "role": "pure_bat"}
                r.update({k: v for k, v in _get(ridx, pid, month, rcols).items() if v is not None})
                s = _get(sidx, pid, month, snap_cols)
                for c in snap_cols:
                    v = s.get(c)
                    r[c] = v if v is not None else (np.nan if c in SNAP_COLS else None)
                rr.append(r)
            rows[team] = rr
        ctx = CardContext(
            fmt="t20",
            gender="male",
            venue_id=m.venue_id or "unknown",
            toss_bat_first=(m.toss_decision == "bat"),
        )

        def cards(team, opp):
            opp_avg = (
                pd.DataFrame(rows[opp])[SNAP_COLS]
                .apply(pd.to_numeric, errors="coerce")
                .mean()
                .to_dict()
            )
            bat, bowl = [], []
            for r in rows[team]:
                b1, b2 = build_cards(r, opp_avg, ctx)
                bat.append(b1)
                bowl.append(b2)
            sel = [b for b, r in zip(bowl, rows[team], strict=False) if r["role"] in BOWL_ROLES][:5]
            if len(sel) < 5:
                sel = bowl[:5]
            return bat, bowl, sel

        bat_bf, bowl_bf_all, sel_bf = cards(bf, bs)
        bat_bs, _bowl_bs_all, sel_bs = cards(bs, bf)
        ctx1 = MatchContext(
            batting_order=bat_bf,
            bowling_attack=sel_bs,
            total_overs=20,
            phases=[(0, 5), (6, 15), (16, 19)],
            phase_names=ctx.phase_names,
        )
        y_bf = 1.0 if m.label_winner == bf else 0.0
        sign_t1 = bf == m.team1
        for variant, chase_attack in (("fixed", sel_bf), ("api_call", bowl_bf_all), ("prefix", [])):
            r = simulate_match(ctx1, bat_bs, chase_attack, n_sims=a.sims, crn_seed=0)
            p_bf = r["team1_win_prob"] + 0.5 * r["tie_prob"]
            p_t1 = p_bf if sign_t1 else 1 - p_bf
            res[variant].append(
                {
                    "match_id": m.match_id,
                    "y": m.y,
                    "p": p_t1,
                    "y_bf": y_bf,
                    "p_bf": p_bf,
                    "mean1": r["team1_mean_score"],
                    "mean2": r["team2_mean_score"],
                }
            )
    runtime = time.time() - t0
    out = {
        "n_matches": len(sample),
        "n_sims": a.sims,
        "seed": a.seed,
        "runtime_s": round(runtime, 1),
        "sec_per_match_all_variants": round(runtime / len(sample), 3),
        "variants": {},
    }
    for v, lst in res.items():
        df = pd.DataFrame(lst)
        rep = full_report(df["y"].to_numpy(), df["p"].to_numpy(), n_boot=1000)
        rep["mean_p_bat_first"] = round(float(df["p_bf"].mean()), 4)
        rep["actual_bat_first_win_rate"] = round(float(df["y_bf"].mean()), 4)
        rep["mean_sim_score_bat_first"] = round(float(df["mean1"].mean()), 1)
        rep["mean_sim_score_chase"] = round(float(df["mean2"].mean()), 1)
        out["variants"][v] = rep
        df.to_parquet(ROOT / f"ml/experiments/cache/simulator_preds_{v}.parquet", index=False)
        print(
            v,
            {k: rep.get(k) for k in ("n", "accuracy", "log_loss", "brier", "ece", "accuracy_ci95")},
            "mean p_bf",
            rep["mean_p_bat_first"],
            "actual",
            rep["actual_bat_first_win_rate"],
        )
    (ROOT / "ml/experiments/results").mkdir(parents=True, exist_ok=True)
    (ROOT / "ml/experiments/results/simulator_backtest.json").write_text(json.dumps(out, indent=2))
    for v, rep in out["variants"].items():
        record(
            {
                "id": f"male/simulator/{v}",
                "model": "Monte Carlo simulator",
                "spec": {
                    "variant": v,
                    "n_sims": a.sims,
                    "sample": f"{len(sample)} random 2024-2025 matches, seed {a.seed}",
                },
                "per_fold": {
                    "2024-2025 sample": {k: rep[k] for k in ("n", "accuracy", "log_loss", "brier")}
                },
                "mean_accuracy": rep["accuracy"],
                "mean_log_loss": rep["log_loss"],
                "mean_brier": rep["brier"],
                "runtime_s": round(runtime, 1),
            }
        )
    print(json.dumps({k: out[k] for k in ("n_matches", "runtime_s")}))


if __name__ == "__main__":
    main()
