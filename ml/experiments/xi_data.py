"""As-of squads for the XI-selection experiments (xi_fit.py, xi_validate.py).

One row per (match, team, squad player): the squad is every player seen in the
team's line-ups in the 12 months before the match, exactly what
GET /teams/{team}/squad would have returned that day. Everything is as-of:

* usage (who bowled, how much, where they batted) from matches dated strictly
  before the match;
* snapshot and rating rows of the match's own month, which aggregate only
  deliveries before that month started.

`selected`, `overs_real` and `slot_real` come from the match itself and are the
ground truth, never an input. Matches from 2026 on are the holdout and are
refused.

    python -m ml.experiments.xi_data --gender male
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from ml.experiments.common import HOLDOUT_START, ROOT
from ml.optimize.player_value import SNAPSHOT_COLUMNS, player_matches, usage_table

OUT = ROOT / "data" / "processed" / "_experimental" / "xi"
RATING_COLS = ["role", "bat_rating", "bowl_rating"]


def load(gender: str):
    base = ROOT / "data" / "interim" / "t20" / gender
    m = pd.read_parquet(base / "matches.parquet")
    m["date"] = pd.to_datetime(m["date"])
    m = m[m["date"] < HOLDOUT_START]
    lineups = pd.read_parquet(base / "lineups.parquet")
    lineups = lineups[lineups["match_id"].isin(m["match_id"])]
    xi = pd.read_parquet(base / "playing_xi.parquet")
    xi = xi[xi["match_id"].isin(m["match_id"])]
    return m, lineups, xi


def build(gender: str, start: str = "2021-01-01") -> pd.DataFrame:
    m, lineups, xi = load(gender)
    real = {
        k: dict(zip(g["player_name"], g["xi_slot"], strict=True))
        for k, g in xi.groupby(["match_id", "team"])
    }
    bowl = lineups.dropna(subset=["overs_bowled"])
    overs = {
        k: dict(zip(g["player_id"], g["overs_bowled"], strict=True))
        for k, g in bowl.groupby(["match_id", "team"])
    }
    todo = m[(m["date"] >= start) & ~m["is_reduced"]].sort_values("date")
    pm = player_matches(lineups, m)
    parts = []
    for date, day in todo.groupby("date"):
        usage = usage_table(pm, asof=date)
        for row in day.itertuples(index=False):
            for team in (row.team1, row.team2):
                xi_now = real.get((row.match_id, team), {})
                squad = usage.team_squad(team)
                if len(xi_now) < 11 or len(squad) < 11 or squad["team_matches"].iloc[0] < 5:
                    continue
                squad["in_squad"] = True
                # The real XI's newcomers to the team: used to value the XI that
                # played, never offered to the selector.
                new = sorted(set(xi_now) - set(squad["player_id"]))
                if new:
                    extra = usage.players.reindex(new).rename_axis("player_id").reset_index()
                    extra = extra.assign(in_squad=False, trust=0.0, matches=0, days_since=999)
                    squad = pd.concat([squad, extra], ignore_index=True)
                    squad["in_squad"] = squad["in_squad"].astype(bool)
                    squad["team_matches"] = squad["team_matches"].iloc[0]
                squad["match_id"] = row.match_id
                squad["date"] = date
                squad["team"] = team
                squad["intl"] = bool(row.is_international)
                squad["selected"] = squad["player_id"].isin(xi_now)
                squad["slot_real"] = squad["player_id"].map(xi_now)
                ov = overs.get((row.match_id, team), {})
                squad["overs_real"] = squad["player_id"].map(ov).fillna(0.0)
                squad["won"] = (
                    np.nan if not isinstance(row.winner, str) else float(row.winner == team)
                )
                parts.append(squad)
    panel = pd.concat(parts, ignore_index=True)
    panel["month"] = panel["date"].dt.to_period("M").dt.to_timestamp()
    ids = panel["player_id"].unique()
    snap = pd.read_parquet(
        ROOT / f"data/processed/snapshots/t20/{gender}/snapshots.parquet",
        columns=["player_id", "snapshot_month", "is_keeper", *SNAPSHOT_COLUMNS],
        filters=[("snapshot_month", ">=", panel["month"].min())],
    )
    rat = pd.read_parquet(
        ROOT / f"data/processed/models/ability/{gender}/ratings_t20.parquet",
        columns=["player_id", "snapshot_month", *RATING_COLS],
        filters=[("snapshot_month", ">=", panel["month"].min())],
    )
    for extra in (snap[snap.player_id.isin(ids)], rat[rat.player_id.isin(ids)]):
        extra = extra.rename(columns={"snapshot_month": "month"})
        assert not extra.duplicated(["player_id", "month"]).any()
        panel = panel.merge(extra, on=["player_id", "month"], how="left")
    panel["is_keeper"] = panel["is_keeper"].fillna(False).astype(bool)
    return panel


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gender", default="male")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    p = build(a.gender)
    p.to_parquet(OUT / f"panel_{a.gender}.parquet", index=False)
    t = p.drop_duplicates(["match_id", "team"])
    print(len(p), "rows", len(t), "team-matches", t.groupby([t.date.dt.year, "intl"]).size())
    print("snapshot coverage", p["bat_balls_wtd"].notna().mean(), p.isna().mean().to_string())
