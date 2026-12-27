"""
Phase-2 data audit for the match-outcome dataset.

Prints a JSON report and writes it to ml/experiments/results/data_audit_{fmt}_{gender}.json.

    python ml/experiments/data_audit.py --gender male
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "ml" / "experiments" / "results"


def audit(fmt: str = "t20", gender: str = "male") -> dict:
    base = ROOT / "data" / "interim" / fmt / gender
    m = pd.read_parquet(base / "matches.parquet")
    info = pd.read_parquet(base / "match_info.parquet")
    xi = pd.read_parquet(base / "playing_xi.parquet")
    lu = pd.read_parquet(base / "lineups.parquet")
    inn = pd.read_parquet(base / "innings.parquet")
    m["date"] = pd.to_datetime(m["date"])
    rep: dict = {"format": fmt, "gender": gender, "n_matches": len(m)}

    rep["date_range"] = [str(m["date"].min().date()), str(m["date"].max().date())]
    rep["matches_per_year"] = m["date"].dt.year.value_counts().sort_index().to_dict()
    rep["dup_match_id"] = int(m["match_id"].duplicated().sum())
    rep["result_type_counts"] = m["result_type"].value_counts().to_dict()

    # Ties / super overs: parse.py checks `"tie" in outcome` (a dict key that
    # Cricsheet never uses), so ties are labelled result_type="normal" with
    # winner=NaN. Cricsheet stores them as outcome.result == "tie", with the
    # super-over winner (if any) in outcome.eliminator.
    j = m.merge(
        info[["match_id", "outcome_result", "eliminator", "method", "team_type", "cricsheet_file"]],
        on="match_id",
        how="left",
    )
    rep["info_join_missing"] = int(j["cricsheet_file"].isna().sum())
    rep["outcome_result_counts"] = j["outcome_result"].fillna("<winner>").value_counts().to_dict()
    rep["normal_with_null_winner"] = int(((j.result_type == "normal") & j.winner.isna()).sum())
    rep["ties"] = int((j["outcome_result"] == "tie").sum())
    rep["ties_with_eliminator"] = int(
        ((j["outcome_result"] == "tie") & j["eliminator"].notna()).sum()
    )
    rep["method_counts"] = j["method"].fillna("<none>").value_counts().to_dict()
    rep["is_reduced_flag_true"] = int(m["is_reduced"].sum())
    rep["result_type_dls"] = int((m["result_type"] == "dls").sum())

    # Original backtest label: actual = winner == team1 -> a tie is a team2 "win".
    normal = j[j.result_type == "normal"]
    rep["original_label_ties_counted_as_team2_win"] = int(normal["winner"].isna().sum())

    # Duplicates on (date, team1, team2) and on unordered pair
    key = ["date", "team1", "team2"]
    d = m[m.duplicated(key, keep=False)].sort_values(key)
    rep["dup_date_team1_team2_rows"] = int(len(d))
    pair = m.assign(a=np.minimum(m.team1, m.team2), b=np.maximum(m.team1, m.team2))
    dp = pair[pair.duplicated(["date", "a", "b"], keep=False)]
    rep["dup_date_unordered_pair_rows"] = int(len(dp))
    # Are they true duplicates (identical ball-by-ball totals) or double headers?
    tot = inn[~inn.is_super_over].pivot_table(
        index="match_id", columns="innings_no", values="total_runs", aggfunc="first"
    )
    tot.columns = [f"inn{c}" for c in tot.columns]
    dpt = dp.merge(
        tot[["inn1", "inn2"]] if "inn2" in tot else tot,
        left_on="match_id",
        right_index=True,
        how="left",
    )
    groups = dpt.groupby(["date", "a", "b"])
    same_scores = 0
    diff_scores = 0
    examples = []
    for _, g in groups:
        sig = g[["inn1", "inn2", "venue_id"]].apply(lambda r: "|".join(map(str, r)), axis=1)
        if sig.duplicated().any():
            same_scores += 1
            examples.append(
                g[["match_id", "date", "team1", "team2", "venue_id", "inn1", "inn2", "competition"]]
                .astype(str)
                .to_dict("records")
            )
        else:
            diff_scores += 1
    rep["dup_pair_groups_identical_scores_venue"] = same_scores
    rep["dup_pair_groups_different_scores"] = diff_scores
    rep["true_duplicate_examples"] = examples[:5]
    # duplicates among competition/venue
    rep["dup_pair_competitions"] = dp["competition"].value_counts().head(10).to_dict()

    # Lineups (post-match batted/bowled) vs official XI
    xi_n = xi.groupby(["match_id", "team"]).size()
    lu_n = lu.groupby(["match_id", "team"]).size()
    rep["official_xi_size_counts"] = xi_n.value_counts().sort_index().to_dict()
    rep["lineups_size_counts"] = lu_n.value_counts().sort_index().head(15).to_dict()
    rep["matches_without_official_xi"] = int(len(set(m.match_id) - set(xi.match_id)))
    # Does the *post-match* lineup size predict the result? (leakage evidence)
    lu_sz = lu_n.rename("n").reset_index()
    nm = normal[normal.winner.notna()][["match_id", "team1", "team2", "winner"]]
    a = nm.merge(lu_sz.rename(columns={"team": "team1", "n": "n1"}), on=["match_id", "team1"])
    a = a.merge(lu_sz.rename(columns={"team": "team2", "n": "n2"}), on=["match_id", "team2"])
    y = (a.winner == a.team1).astype(int)
    pred = np.where(a.n1 < a.n2, 1, np.where(a.n1 > a.n2, 0, -1))
    ok = pred >= 0
    rep["lineup_size_leak_accuracy"] = float((pred[ok] == y[ok]).mean())
    rep["lineup_size_leak_coverage"] = float(ok.mean())

    # Player identity consistency (names vs registry ids)
    xr = xi.dropna(subset=["registry_id"])
    rep["xi_missing_registry_id"] = int(xi["registry_id"].isna().sum())
    names_per_id = xr.groupby("registry_id")["player_name"].nunique()
    ids_per_name = xr.groupby("player_name")["registry_id"].nunique()
    rep["registry_ids_with_multiple_names"] = int((names_per_id > 1).sum())
    rep["names_with_multiple_registry_ids"] = int((ids_per_name > 1).sum())
    rep["names_with_multiple_ids_examples"] = ids_per_name[ids_per_name > 1].head(10).to_dict()
    # Lineup names absent from the official XI of the same match/team
    lk = lu.merge(
        xi,
        left_on=["match_id", "team", "player_id"],
        right_on=["match_id", "team", "player_name"],
        how="left",
        indicator=True,
    )
    rep["lineup_rows_not_in_official_xi"] = int((lk["_merge"] == "left_only").sum())

    # Label balance and orientation
    lab = normal[normal.winner.notna()]
    rep["team1_win_rate"] = float((lab.winner == lab.team1).mean())
    rep["toss_winner_win_rate"] = float((lab.winner == lab.toss_winner).mean())
    rep["team1_is_toss_winner_rate"] = float((lab.team1 == lab.toss_winner).mean())
    bat1 = inn[(inn.innings_no == 1)][["match_id", "batting_team"]]
    lb = lab.merge(bat1, on="match_id")
    rep["bat_first_win_rate"] = float((lb.winner == lb.batting_team).mean())
    rep["team1_bats_first_rate"] = float((lb.team1 == lb.batting_team).mean())

    # Missing values
    rep["missing_values_matches"] = {c: int(v) for c, v in m.isna().sum().items() if v}
    rep["team_type_counts"] = j["team_type"].fillna("<none>").value_counts().to_dict()
    rep["is_international_vs_team_type"] = pd.crosstab(
        j.is_international, j.team_type.fillna("none")
    ).to_dict()
    rep["future_dated_matches_after_2026_12_27"] = int((m.date > "2026-12-27").sum())
    rep["n_teams"] = int(pd.concat([m.team1, m.team2]).nunique())
    rep["n_venues"] = int(m.venue_id.nunique())
    return rep


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="t20")
    ap.add_argument("--gender", default="male")
    a = ap.parse_args()
    r = audit(a.format, a.gender)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"data_audit_{a.format}_{a.gender}.json").write_text(
        json.dumps(r, indent=2, default=str)
    )
    print(json.dumps(r, indent=2, default=str))
