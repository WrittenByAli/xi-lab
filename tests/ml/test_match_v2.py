"""Leakage, symmetry and train/serve parity tests for the v2 rating features."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "leakage"))
from test_match_features import _synthetic  # noqa: E402

from ml.models.match.artifact import latest_name_map, save_artifact  # noqa: E402
from ml.models.match.features import (  # noqa: E402
    ANTISYMMETRIC,
    PRE_TOSS_FEATURES,
    FeatureConfig,
    build_features,
    build_match_table,
)
from ml.models.match.model import fit_spec  # noqa: E402
from ml.models.match.predict import load_bundle, predict_match  # noqa: E402
from ml.models.match.ratings import (  # noqa: E402
    RATING_FEATURES,
    RatingConfig,
    RatingFitter,
    build_rating_features,
    prepare,
    ridge_cg,
    snapshot_to_dict,
)

CFG = RatingConfig(refit="W", lam_player=50.0, lam_team=20.0)


def _inputs(seed=0, n=160):
    inp = _synthetic(seed, n)
    intl = {"T0", "T1", "T2"}
    m = inp["matches"].set_index("match_id")
    both = m["team1"].isin(intl) & m["team2"].isin(intl)
    inp["info"]["team_type"] = np.where(
        both.reindex(inp["info"]["match_id"]), "international", "club"
    )
    b = inp["balls"]
    g = b.groupby(["match_id", "innings_no"])
    b["legal_balls_before"] = g.cumcount() * 4
    out = b["player_out_id"].notna().astype(int)
    b["wkts_before"] = (out.groupby([b["match_id"], b["innings_no"]]).cumsum() - out).clip(upper=9)
    return inp


def _rat(inp, cfg=CFG, start="2021-01-01"):
    P = prepare(inp, inp["balls"], build_match_table(inp))
    return build_rating_features(P, cfg, start)


def _tab(inp):
    return _rat(inp)[0].set_index("match_id")[RATING_FEATURES]


@pytest.fixture(scope="module")
def base():
    inp = _inputs()
    return inp, _tab(inp)


def test_poisoned_future_does_not_change_past(base):
    inp, R0 = base
    m = inp["matches"]
    cut = m["date"].quantile(0.5).normalize()
    fut = m["date"] >= cut
    p = {k: v.copy() for k, v in inp.items()}
    p["matches"].loc[fut, "winner"] = m.loc[fut, "team2"]
    p["balls"].loc[p["balls"]["match_id"].isin(m.loc[fut, "match_id"]), "runs_batter"] = 6
    R1 = _tab(p)
    past = m.loc[~fut, "match_id"]
    np.testing.assert_allclose(R0.loc[past], R1.loc[past], atol=1e-9)
    late = m.loc[m["date"] > cut + pd.Timedelta(days=20), "match_id"]
    assert not np.allclose(R0.loc[late], R1.loc[late], atol=1e-3)


def test_own_and_same_day_results_are_invisible(base):
    inp, R0 = base
    m = inp["matches"]
    dup = m[m.duplicated("date", keep=False) & (m.index > 40)]
    day = m[m["date"] == dup["date"].iloc[0]]["match_id"]
    p = {k: v.copy() for k, v in inp.items()}
    t = p["matches"]["match_id"] == day.iloc[0]
    p["matches"].loc[t, "winner"] = p["matches"].loc[t, "team2"]
    p["balls"].loc[p["balls"]["match_id"] == day.iloc[0], "runs_batter"] = 6
    np.testing.assert_allclose(R0.loc[day], _tab(p).loc[day], atol=1e-9)


def test_antisymmetric_under_team_swap(base):
    inp, R0 = base
    mid = inp["matches"].iloc[120]["match_id"]
    p = {k: v.copy() for k, v in inp.items()}
    r = p["matches"]["match_id"] == mid
    p["matches"].loc[r, ["team1", "team2"]] = p["matches"].loc[r, ["team2", "team1"]].to_numpy()
    np.testing.assert_allclose(_tab(p).loc[mid], -R0.loc[mid], atol=1e-6)


def test_ridge_cg_matches_direct_solution():
    from scipy import sparse

    rng = np.random.default_rng(0)
    A = rng.normal(size=(60, 12))
    y, w, pen = rng.normal(size=60), rng.random(60), np.full(12, 2.0)
    want = np.linalg.solve(A.T @ (w[:, None] * A) + np.diag(pen), A.T @ (w * y))
    np.testing.assert_allclose(
        ridge_cg(sparse.csr_matrix(A), y, w, pen, tol=1e-12), want, atol=1e-8
    )


def test_opposition_strength_is_adjusted_for():
    """Equal raw scoring against a stingier attack earns the higher rating."""
    rng = np.random.default_rng(3)
    inp = _inputs(3)
    b = inp["balls"]
    b["runs_batter"] = np.where(b["bowler_id"].str.startswith("T5"), 0, rng.integers(0, 4, len(b)))
    b["wicket_kind"] = b["player_out_id"] = None
    b["wkts_before"] = 0
    P = prepare(inp, b, build_match_table(inp))
    s = RatingFitter(P, CFG).fit(inp["matches"]["date"].max() + pd.Timedelta(days=1))
    tot = {t: s["t_bowl"][P.teams.index(t)] for t in P.teams}
    assert max(tot, key=tot.get) == "T5"


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    """Artifact from matches before a Monday, and the training rows of the
    matches played on the first match day of that same week."""
    inp = _inputs(5, 220)
    F, R = build_features(inp, FeatureConfig()), _rat(inp)[0]
    F = F.merge(R, on="match_id")
    F["intl"] = (F["team_type"] == "international").astype(float)
    monday = F["date"].iloc[180].to_period("W").start_time
    old = set(F.loc[F["date"] < monday, "match_id"])
    sub = {k: v[v["match_id"].isin(old)].reset_index(drop=True) for k, v in inp.items()}
    _, state = build_features(sub, FeatureConfig(), return_state=True)
    fitter = RatingFitter(prepare(sub, sub["balls"], build_match_table(sub)), CFG)
    leaf = {"kind": "logit", "features": PRE_TOSS_FEATURES + RATING_FEATURES, "platt": True}
    spec = {"kind": "segmented", "international": leaf, "club": leaf}
    lab = F[F["y"].notna() & F["match_id"].isin(old)]
    fs = fit_spec(spec, lab, ANTISYMMETRIC | set(RATING_FEATURES))
    first = F.loc[F["date"] >= monday, "date"].min()
    d = tmp_path_factory.mktemp("v2")
    save_artifact(
        d,
        {"pre_toss": fs},
        {"pre_toss": spec},
        state,
        int((first - pd.Timestamp("2000-01-01")).days),
        latest_name_map(sub["xi"]),
        ANTISYMMETRIC,
        {"version": "v2-test"},
        ratings=snapshot_to_dict(fitter, monday),
    )
    return inp, F[F["date"] == first], fs, str(d)


def test_train_serve_parity(served):
    inp, rows, fs, d = served
    assert len(rows)
    want = fs.predict_proba(rows)
    xi = inp["xi"].sort_values("xi_slot")
    for (_, r), p in zip(rows.iterrows(), want, strict=True):
        x = {
            t: xi[(xi.match_id == r.match_id) & (xi.team == t)]["player_name"].tolist()
            for t in (r.team1, r.team2)
        }
        kw = dict(venue=r.venue_id, city=r.city, artifact_root=d)
        a, b = x[r.team1], x[r.team2]
        got = predict_match(a, b, team1_name=r.team1, team2_name=r.team2, **kw)
        assert got["team1_win_prob"] == pytest.approx(p, abs=1e-5)
        rev = predict_match(b, a, team1_name=r.team2, team2_name=r.team1, **kw)
        assert rev["team1_win_prob"] == pytest.approx(1 - got["team1_win_prob"], abs=1e-9)


def test_unknown_players_and_teams_are_served(served):
    *_, d = served
    out = predict_match(
        [f"new{i}" for i in range(11)], [f"T1_p{i}" for i in range(11)], artifact_root=d
    )
    assert 0 < out["team1_win_prob"] < 1
    st = load_bundle("t20", "male", d)["ratings"]
    assert st.is_international("T0", "T1") and st.is_international("T0", "never seen")
    assert not st.is_international("T4", "T5") and not st.is_international("x", "y")


def test_snapshot_is_plain_json_and_v1_artifacts_have_no_ratings(served):
    *_, d = served
    doc = json.loads((Path(d) / "ratings.json").read_text())
    assert np.all(np.isfinite([v for p in doc["players"].values() for v in p]))
    from ml.models.match.predict import artifact_dir

    if (artifact_dir("odi", "male") / "metadata.json").exists():
        assert load_bundle("odi", "male")["ratings"] is None
