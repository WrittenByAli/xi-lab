"""Fit the constants behind ml/optimize/player_value.py, on matches up to 2023.

1. The run value of a wicket: from a table of expected further runs by (over,
   wickets down), the average drop when a wicket falls.
2. Balls faced by batting position (0 when the innings ends first).
3. For each rate (runs and wickets per ball, batting and bowling): how far a
   player's own record is trusted against a prior that depends on how he is
   used. For a snapshot month, predict the next 6 months:
       rate = (n * own + n0 * prior(usage)) / (n + n0)
   prior is linear in usage; n0 comes from a grid, the prior's weights from
   ball-weighted least squares.

Snapshot months from 2012 to mid-2023 are used, so no outcome after 2023-12-31
enters a constant. The 2024-25 correlations printed at the end are a report.

    python -m ml.experiments.xi_fit --gender male
"""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from ml.experiments.common import ROOT
from ml.experiments.xi_data import load
from ml.models.match.features import BOWLER_WICKETS
from ml.optimize.player_value import (
    PARAMS_FILE,
    SNAPSHOT_COLUMNS,
    bat_design,
    bowl_design,
    phase_offset,
    player_matches,
    usage_table,
    value_rates,
)

GRID = (15, 30, 60, 90, 120, 180, 250, 350, 500, 700, 1000, 1500, 2500)
END = pd.Timestamp("2024-01-01")


def load_balls(gender: str, matches: pd.DataFrame) -> pd.DataFrame:
    cols = ["match_id", "innings_no", "over", "batter_id", "bowler_id", "runs_batter"]
    cols += ["runs_extras", "is_wide", "is_noball", "is_legal", "wicket_kind", "player_out_id"]
    cols += ["score_before", "wkts_before"]
    b = pd.read_parquet(ROOT / f"data/interim/t20/{gender}/balls.parquet", columns=cols)
    b = b[b["match_id"].isin(matches["match_id"]) & (b["innings_no"] <= 2)]
    b["date"] = b["match_id"].map(matches.set_index("match_id")["date"])
    b["bowler_runs"] = b["runs_batter"] + np.where(
        b["is_wide"] | b["is_noball"], b["runs_extras"], 0
    )
    b["bowler_wkt"] = b["wicket_kind"].isin(BOWLER_WICKETS)
    b["is_out"] = b["player_out_id"].notna()
    b["phase"] = np.select([b["over"] <= 5, b["over"] <= 15], ["powerplay", "middle"], "death")
    return b


def wicket_cost(b: pd.DataFrame) -> float:
    b = b[(b["date"] < END) & (b["innings_no"] == 1)].copy()
    total = (
        (b["score_before"] + b["runs_batter"] + b["runs_extras"])
        .groupby(b["match_id"])
        .transform("max")
    )
    b["further"] = total - b["score_before"]
    table = b.groupby(["over", "wkts_before"])["further"].mean()
    w = b[b["player_out_id"].notna() & (b["wkts_before"] < 9)]
    key = pd.MultiIndex.from_arrays([w["over"], w["wkts_before"]])
    after = pd.MultiIndex.from_arrays([w["over"], w["wkts_before"] + 1])
    drop = table.reindex(key).to_numpy() - table.reindex(after).to_numpy()
    return float(np.nanmean(drop))


def balls_by_position(b: pd.DataFrame, lineups: pd.DataFrame, matches: pd.DataFrame) -> list[float]:
    m = matches[
        (matches["date"] < END) & (matches["date"] >= "2015-01-01") & ~matches["is_reduced"]
    ]
    faced = (
        b[b["match_id"].isin(m["match_id"]) & ~b["is_wide"]]
        .groupby(["match_id", "batter_id"])
        .size()
    )
    pos = lineups.dropna(subset=["bat_position_actual"])
    pos = pos[pos["match_id"].isin(m["match_id"])]
    n_inn = pos[pos["bat_position_actual"] == 1].shape[0]
    pos = pos.merge(
        faced.rename("balls").reset_index(),
        left_on=["match_id", "player_id"],
        right_on=["match_id", "batter_id"],
        how="left",
    )
    return [
        round(float(x), 2)
        for x in pos.groupby("bat_position_actual")["balls"].sum().reindex(range(1, 12)) / n_inn
    ]


def phase_offsets(b: pd.DataFrame) -> dict:
    """How far each phase's per-ball rate sits from the all-phase rate, so that a
    death bowler is not marked down for bowling at the death."""
    b = b[(b["date"] < END) & (b["date"] >= "2015-01-01")]
    out = {}
    for name, rows, col in (
        ("bat_runs", b[~b["is_wide"]], "runs_batter"),
        ("bat_outs", b[~b["is_wide"]], "is_out"),
        ("bowl_runs", b, "bowler_runs"),
        ("bowl_wkts", b, "bowler_wkt"),
    ):
        den = "is_legal" if name.startswith("bowl") else None
        num = rows.groupby("phase")[col].sum()
        n = rows.groupby("phase")[den].sum() if den else rows.groupby("phase").size()
        out[name] = {k: round(float(num[k] / n[k] - num.sum() / n.sum()), 4) for k in num.index}
    return out


def training_rows(gender, m, lineups, b, starts, off) -> pd.DataFrame:
    snap = pd.read_parquet(
        ROOT / f"data/processed/snapshots/t20/{gender}/snapshots.parquet",
        columns=["player_id", "snapshot_month", *SNAPSHOT_COLUMNS],
        filters=[("snapshot_month", "in", list(starts))],
    )
    rat = pd.read_parquet(
        ROOT / f"data/processed/models/ability/{gender}/ratings_t20.parquet",
        columns=["player_id", "snapshot_month", "bat_rating", "bowl_rating"],
        filters=[("snapshot_month", "in", list(starts))],
    )
    snap = snap.merge(rat, on=["player_id", "snapshot_month"], how="left")
    pm = player_matches(lineups, m)
    legal = b["is_legal"].to_numpy(float)
    b = b.assign(
        a_bat_runs=b["runs_batter"] - b["phase"].map(off["bat_runs"]),
        a_bat_outs=b["is_out"] - b["phase"].map(off["bat_outs"]),
        a_bowl_runs=b["bowler_runs"] - legal * b["phase"].map(off["bowl_runs"]),
        a_bowl_wkts=b["bowler_wkt"] - legal * b["phase"].map(off["bowl_wkts"]),
    )
    out = []
    for t in starts:
        u = usage_table(pm, asof=t).players
        fut = b[(b["date"] >= t) & (b["date"] < t + pd.DateOffset(months=6))]
        bat = (
            fut[~fut["is_wide"]]
            .groupby("batter_id")
            .agg(
                f_bat_balls=("runs_batter", "size"),
                f_bat_runs=("a_bat_runs", "sum"),
                f_bat_outs=("a_bat_outs", "sum"),
            )
        )
        bowl = fut.groupby("bowler_id").agg(
            f_bowl_balls=("is_legal", "sum"),
            f_bowl_runs=("a_bowl_runs", "sum"),
            f_bowl_wkts=("a_bowl_wkts", "sum"),
        )
        r = (
            snap[snap["snapshot_month"] == t]
            .set_index("player_id")
            .join(u, how="inner")
            .join(bat)
            .join(bowl)
        )
        out.append(r.reset_index())
    d = pd.concat(out, ignore_index=True)
    fc = [c for c in d.columns if c.startswith("f_")]
    d[fc] = d[fc].fillna(0)
    return d


def fit_rate(d, off, own_n, own_s, fut_n, fut_s, design) -> dict:
    d = d[d[fut_n] >= 12]
    n = d[own_n].fillna(0).to_numpy(float)
    own = np.where(
        n > 0,
        (d[own_s].fillna(0) - phase_offset(d, own_n.split("_")[0], off)) / np.maximum(n, 1e-9),
        0.0,
    )
    y = (d[fut_s] / d[fut_n]).to_numpy(float)
    X = design(d)
    w = d[fut_n].to_numpy(float)
    best: dict = {}
    for n0 in GRID:
        a = n / (n + n0)
        Z = X * (1 - a)[:, None]
        t = y - a * own
        beta = np.linalg.solve(
            (Z * w[:, None]).T @ Z + 1e-6 * np.eye(X.shape[1]), (Z * w[:, None]).T @ t
        )
        err = float(np.average((t - Z @ beta) ** 2, weights=w))
        if not best or err < best["err"]:
            best = {"n0": n0, "beta": [round(float(x), 6) for x in beta], "err": err}
    base = float(np.average((y - np.average(y, weights=w)) ** 2, weights=w))
    best["r2"] = round(1 - best.pop("err") / base, 4)
    best["n"] = len(d)
    return best


def corr(x, y, w):
    ok = np.isfinite(x) & np.isfinite(y)
    x, y, w = x[ok], y[ok], w[ok]
    x, y = x - np.average(x, weights=w), y - np.average(y, weights=w)
    return float(np.sum(w * x * y) / np.sqrt(np.sum(w * x * x) * np.sum(w * y * y)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gender", default="male")
    a = ap.parse_args()
    m, lineups, _ = load(a.gender)
    b = load_balls(a.gender, m)
    c = wicket_cost(b)
    res = {
        "wicket_runs": round(c, 2),
        "balls_by_position": balls_by_position(b, lineups, m),
        "phase_offsets": phase_offsets(b),
    }
    starts = pd.date_range("2012-01-01", "2023-07-01", freq="6MS")
    d = training_rows(a.gender, m, lineups, b, starts, res["phase_offsets"])
    res["bat_runs"] = fit_rate(
        d,
        res["phase_offsets"]["bat_runs"],
        "bat_balls_wtd",
        "bat_runs_wtd",
        "f_bat_balls",
        "f_bat_runs",
        bat_design,
    )
    res["bat_outs"] = fit_rate(
        d,
        res["phase_offsets"]["bat_outs"],
        "bat_balls_wtd",
        "bat_wkts_wtd",
        "f_bat_balls",
        "f_bat_outs",
        bat_design,
    )
    res["bowl_runs"] = fit_rate(
        d,
        res["phase_offsets"]["bowl_runs"],
        "bowl_balls_wtd",
        "bowl_runs_wtd",
        "f_bowl_balls",
        "f_bowl_runs",
        bowl_design,
    )
    res["bowl_wkts"] = fit_rate(
        d,
        res["phase_offsets"]["bowl_wkts"],
        "bowl_balls_wtd",
        "bowl_wkts_wtd",
        "f_bowl_balls",
        "f_bowl_wkts",
        bowl_design,
    )
    print(json.dumps(res, indent=1))
    doc = json.loads(PARAMS_FILE.read_text(encoding="utf-8")) if PARAMS_FILE.exists() else {}
    doc[a.gender] = res
    PARAMS_FILE.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")

    for label, st in (
        ("fit window", starts),
        ("2024-25 (report)", pd.date_range("2024-01-01", "2025-07-01", freq="6MS")),
    ):
        r = (
            d
            if label == "fit window"
            else training_rows(a.gender, m, lineups, b, st, res["phase_offsets"])
        )
        v_bat, v_bowl = value_rates(r, res)
        fb = r["f_bat_runs"] / r["f_bat_balls"].clip(lower=1) - c * r["f_bat_outs"] / r[
            "f_bat_balls"
        ].clip(lower=1)
        fw = -(
            r["f_bowl_runs"] / r["f_bowl_balls"].clip(lower=1)
            - c * r["f_bowl_wkts"] / r["f_bowl_balls"].clip(lower=1)
        )
        for nm, new, old, fut, w in (
            ("bat", v_bat, r["bat_rating"], fb, r["f_bat_balls"]),
            ("bowl", v_bowl, r["bowl_rating"], fw, r["f_bowl_balls"]),
        ):
            k = (w >= 12).to_numpy()
            f, wt = fut.to_numpy(float)[k], w.to_numpy(float)[k]
            c_new = corr(np.asarray(new, float)[k], f, wt)
            c_old = corr(old.to_numpy(float)[k], f, wt)
            print(
                f"{label} {nm} n={k.sum()} correlation with the next 6 months: "
                f"new {c_new:.3f}, rating {c_old:.3f}"
            )


if __name__ == "__main__":
    main()
