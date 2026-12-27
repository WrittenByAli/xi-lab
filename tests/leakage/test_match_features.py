"""Leakage tests for the walk-forward match features (ml/models/match/features.py).

Synthetic league: 6 teams, fixed squads, ~120 matches over ~2 years,
including same-day double headers, ties and no-results.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.models.match.features import (
    POST_TOSS_FEATURES,
    FeatureConfig,
    build_features,
    build_match_table,
)


def _synthetic(
    seed: int = 0, n_matches: int = 120, strong_team: str | None = None
) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    teams = [f"T{i}" for i in range(6)]
    squads = {t: [f"{t}_p{j}" for j in range(13)] for t in teams}
    start = pd.Timestamp("2021-01-01")
    m_rows, i_rows, x_rows, b_rows, inn_rows = [], [], [], [], []
    day = 0
    for k in range(n_matches):
        day += int(rng.integers(0, 3))  # 0 -> same-day match
        date = start + pd.Timedelta(days=day)
        a, b = rng.choice(teams, 2, replace=False)
        mid = f"m{k:04d}"
        toss = a if rng.random() < 0.5 else b
        dec = "bat" if rng.random() < 0.5 else "field"
        bf = toss if dec == "bat" else (b if toss == a else a)
        r = rng.random()
        if r < 0.04:
            winner, res, elim = None, "no result", None
        elif r < 0.08:
            winner, res, elim = None, "tie", (a if rng.random() < 0.5 else b)
        else:
            winner, res, elim = (a if rng.random() < 0.5 else b), None, None
            if strong_team in (a, b):
                winner = strong_team
        m_rows.append(
            dict(
                match_id=mid,
                date=date,
                season="x",
                competition="Syn",
                league_id="syn",
                format="t20",
                is_international=False,
                venue_id=f"v{k % 4}",
                team1=a,
                team2=b,
                toss_winner=toss,
                toss_decision=dec,
                winner=winner,
                result_type="no_result" if res == "no result" else "normal",
                is_reduced=False,
                has_super_over=res == "tie",
            )
        )
        i_rows.append(
            dict(
                match_id=mid,
                team_type="club",
                city=f"c{k % 3}",
                outcome_result=res,
                eliminator=elim,
                method=None,
                event_name="Syn",
            )
        )
        for t in (a, b):
            for s, p in enumerate(rng.choice(squads[t], 11, replace=False)):
                x_rows.append(
                    dict(match_id=mid, team=t, player_name=p, registry_id=None, xi_slot=s)
                )
        for inn, (bat, bowl) in enumerate(
            ((bf, b if bf == a else a), (b if bf == a else a, bf)), start=1
        ):
            inn_rows.append(
                dict(
                    match_id=mid,
                    innings_no=inn,
                    batting_team=bat,
                    bowling_team=bowl,
                    target_runs=None,
                    is_super_over=False,
                    total_runs=0,
                    total_wickets=0,
                    total_legal_balls=0,
                )
            )
            for ball in range(30):
                b_rows.append(
                    dict(
                        match_id=mid,
                        innings_no=inn,
                        batter_id=squads[bat][ball % 7],
                        bowler_id=squads[bowl][7 + ball % 5],
                        runs_batter=int(rng.integers(0, 7)),
                        runs_extras=0,
                        is_wide=False,
                        is_noball=False,
                        is_legal=True,
                        wicket_kind="bowled" if rng.random() < 0.05 else None,
                        player_out_id=None,
                    )
                )
    balls = pd.DataFrame(b_rows)
    mk = balls["wicket_kind"].notna()
    balls.loc[mk, "player_out_id"] = balls.loc[mk, "batter_id"]
    return {
        "matches": pd.DataFrame(m_rows),
        "info": pd.DataFrame(i_rows),
        "xi": pd.DataFrame(x_rows),
        "balls": balls,
        "innings": pd.DataFrame(inn_rows),
    }


def _feat(inp):
    return build_features(inp, FeatureConfig()).set_index("match_id")[POST_TOSS_FEATURES]


@pytest.fixture(scope="module")
def base():
    inp = _synthetic()
    return inp, _feat(inp)


def test_poison_future_results_do_not_change_past_features(base):
    inp, F0 = base
    cutoff = inp["matches"]["date"].quantile(0.5).normalize()
    poisoned = {k: v.copy() for k, v in inp.items()}
    m = poisoned["matches"]
    fut = m["date"] >= cutoff
    # flip every future winner and inflate every future delivery
    m.loc[fut, "winner"] = np.where(
        m.loc[fut, "winner"] == m.loc[fut, "team1"], m.loc[fut, "team2"], m.loc[fut, "team1"]
    )
    fut_ids = set(m.loc[fut, "match_id"])
    bmask = poisoned["balls"]["match_id"].isin(fut_ids)
    poisoned["balls"].loc[bmask, "runs_batter"] = 6
    F1 = _feat(poisoned)
    past = m.loc[~fut, "match_id"]
    pd.testing.assert_frame_equal(F0.loc[past], F1.loc[past])
    # and the poison does reach the future (the test is not vacuous)
    later = m.loc[m["date"] > cutoff + pd.Timedelta(days=10), "match_id"]
    assert not np.allclose(F0.loc[later].to_numpy(), F1.loc[later].to_numpy())


def test_match_result_does_not_affect_its_own_features(base):
    inp, F0 = base
    target = inp["matches"].iloc[60]["match_id"]
    p = {k: v.copy() for k, v in inp.items()}
    row = p["matches"]["match_id"] == target
    p["matches"].loc[row, "winner"] = p["matches"].loc[row, "team2"].values
    p["balls"].loc[p["balls"]["match_id"] == target, "runs_batter"] = 0
    F1 = _feat(p)
    pd.testing.assert_series_equal(F0.loc[target], F1.loc[target])


def test_same_day_matches_do_not_see_each_other(base):
    inp, F0 = base
    m = inp["matches"]
    dup_days = m[m.duplicated("date", keep=False)]
    assert len(dup_days) >= 2, "synthetic data must contain a double header"
    day = dup_days["date"].iloc[0]
    same = m[m["date"] == day]["match_id"].tolist()
    p = {k: v.copy() for k, v in inp.items()}
    r0 = p["matches"]["match_id"] == same[0]
    p["matches"].loc[r0, "winner"] = np.where(
        p["matches"].loc[r0, "winner"] == p["matches"].loc[r0, "team1"],
        p["matches"].loc[r0, "team2"],
        p["matches"].loc[r0, "team1"],
    )
    F1 = _feat(p)
    for mid in same[1:]:
        pd.testing.assert_series_equal(F0.loc[mid], F1.loc[mid])


def test_features_are_antisymmetric_under_team_swap(base):
    inp, F0 = base
    target = inp["matches"].iloc[80]["match_id"]
    p = {k: v.copy() for k, v in inp.items()}
    r = p["matches"]["match_id"] == target
    t1, t2 = p["matches"].loc[r, "team1"].values[0], p["matches"].loc[r, "team2"].values[0]
    p["matches"].loc[r, "team1"] = t2
    p["matches"].loc[r, "team2"] = t1
    F1 = _feat(p)
    np.testing.assert_allclose(
        F1.loc[target].to_numpy(float), -F0.loc[target].to_numpy(float), atol=1e-9
    )


def test_labels_ties_and_no_results():
    inp = _synthetic()
    mt = build_match_table(inp).set_index("match_id")
    info = inp["info"].set_index("match_id")
    ties = info.index[info["outcome_result"] == "tie"]
    nr = info.index[info["outcome_result"] == "no result"]
    assert len(ties) and len(nr)
    for mid in ties:  # super-over winner is the label
        exp = 1.0 if info.loc[mid, "eliminator"] == mt.loc[mid, "team1"] else 0.0
        assert mt.loc[mid, "y"] == exp
    assert mt.loc[nr, "y"].isna().all()


def test_bat_first_comes_from_toss_not_innings():
    inp = _synthetic()
    p = {k: v.copy() for k, v in inp.items()}
    p["innings"]["batting_team"] = "corrupted"  # innings table must not drive the feature
    a = build_features(inp).set_index("match_id")["bat_first_a"]
    b = build_features(p).set_index("match_id")["bat_first_a"]
    pd.testing.assert_series_equal(a, b)
