"""Unit + stress tests for ml/models/match/predict.py, on a synthetic artifact."""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "leakage"))
from test_match_features import _synthetic  # noqa: E402

from ml.models.match.artifact import latest_name_map, save_artifact  # noqa: E402
from ml.models.match.features import (  # noqa: E402
    ANTISYMMETRIC,
    POST_TOSS_FEATURES,
    PRE_TOSS_FEATURES,
    FeatureConfig,
    build_features,
)
from ml.models.match.model import fit_spec  # noqa: E402
from ml.models.match.predict import ModelUnavailableError, load_bundle, predict_match  # noqa: E402

LGB_SMALL = {"num_leaves": 4, "min_data_in_leaf": 5, "learning_rate": 0.1}


def _build(tmp: Path, kinds=("logit", "logit"), strong_team=None) -> Path:
    inp = _synthetic(seed=1, n_matches=200, strong_team=strong_team)
    F, state = build_features(inp, FeatureConfig(), return_state=True)
    lab = F[F["y"].notna()]
    specs = {
        "pre_toss": {
            "kind": kinds[0],
            "features": PRE_TOSS_FEATURES,
            "C": 1.0,
            "params": LGB_SMALL,
        },
        "post_toss": {
            "kind": kinds[1],
            "features": POST_TOSS_FEATURES,
            "C": 1.0,
            "params": LGB_SMALL,
        },
    }
    fitted = {m: fit_spec(s, lab, ANTISYMMETRIC) for m, s in specs.items()}
    last_day = int((F["date"].max() - pd.Timestamp("2000-01-01")).days)
    d = tmp / "t20_male"
    save_artifact(
        d,
        fitted,
        specs,
        state,
        last_day,
        latest_name_map(inp["xi"]),
        ANTISYMMETRIC,
        {"version": "test", "format": "t20", "gender": "male"},
    )
    return d


@pytest.fixture(scope="module")
def art(tmp_path_factory):
    return str(_build(tmp_path_factory.mktemp("art")))


@pytest.fixture(scope="module")
def art_lgbm(tmp_path_factory):
    return str(_build(tmp_path_factory.mktemp("artl"), kinds=("lgbm", "lgbm")))


XI1 = [f"T0_p{j}" for j in range(11)]
XI2 = [f"T1_p{j}" for j in range(11)]


def _ok(out):
    p1, p2 = out["team1_win_prob"], out["team2_win_prob"]
    assert math.isfinite(p1) and math.isfinite(p2)
    assert 0 < p1 < 1 and 0 < p2 < 1
    assert p1 + p2 == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize("fixture", ["art", "art_lgbm"])
def test_probabilities_sum_to_one_and_antisymmetric(fixture, request):
    root = request.getfixturevalue(fixture)
    a = predict_match(XI1, XI2, "v1", team1_name="T0", team2_name="T1", artifact_root=root)
    b = predict_match(XI2, XI1, "v1", team1_name="T1", team2_name="T0", artifact_root=root)
    _ok(a)
    _ok(b)
    assert a["team1_win_prob"] == pytest.approx(b["team2_win_prob"], abs=1e-9)
    assert a["moment"] == "pre_toss"


@pytest.mark.parametrize("fixture", ["art", "art_lgbm"])
def test_post_toss_antisymmetric(fixture, request):
    root = request.getfixturevalue(fixture)
    a = predict_match(
        XI1,
        XI2,
        "v1",
        team1_name="T0",
        team2_name="T1",
        toss_winner="team1",
        toss_decision="bat",
        artifact_root=root,
    )
    b = predict_match(
        XI2,
        XI1,
        "v1",
        team1_name="T1",
        team2_name="T0",
        toss_winner="team2",
        toss_decision="bat",
        artifact_root=root,
    )
    assert a["moment"] == "post_toss"
    assert a["team1_win_prob"] == pytest.approx(b["team2_win_prob"], abs=1e-9)


def test_deterministic(art):
    outs = {
        predict_match(XI1, XI2, "v2", team1_name="T0", team2_name="T1", artifact_root=art)[
            "team1_win_prob"
        ]
        for _ in range(5)
    }
    assert len(outs) == 1


def test_unknown_players_teams_venue(art):
    out = predict_match(
        [f"nobody{i}" for i in range(11)],
        XI2,
        "never_seen_ground",
        team1_name="Atlantis XI",
        team2_name="T1",
        artifact_root=art,
    )
    _ok(out)
    assert out["n_unknown_players"] == 11
    joined = " ".join(out["warnings"])
    assert "no match history" in joined and "venue unknown" in joined


def test_missing_team_names_and_venue(art):
    _ok(predict_match(XI1, XI2, None, artifact_root=art))


def test_short_xi_warns(art):
    out = predict_match(XI1[:5], XI2, "v1", artifact_root=art)
    _ok(out)
    assert any("only 5 players" in w for w in out["warnings"])


@pytest.mark.parametrize("bad", [[], None, "T0_p1", [None, "", 3]])
def test_empty_or_invalid_xi_raises(art, bad):
    with pytest.raises(ValueError):
        predict_match(bad, XI2, "v1", artifact_root=art)


def test_junk_entries_dropped(art):
    out = predict_match(XI1 + [None, 7, " ", XI1[0], float("nan")], XI2, "v1", artifact_root=art)
    _ok(out)
    assert any("dropped" in w for w in out["warnings"])


@pytest.mark.parametrize(
    "fmt,gender", [("t10", "male"), ("T20", "male"), ("t20", "x"), (None, "male")]
)
def test_invalid_format_or_gender(art, fmt, gender):
    with pytest.raises(ValueError):
        predict_match(XI1, XI2, "v1", fmt=fmt, gender=gender, artifact_root=art)


def test_partial_toss_falls_back_to_pre_toss(art):
    out = predict_match(XI1, XI2, "v1", toss_winner="team1", artifact_root=art)
    assert out["moment"] == "pre_toss" and any("toss" in w for w in out["warnings"])
    out = predict_match(XI1, XI2, "v1", toss_winner="Bob", toss_decision="bat", artifact_root=art)
    assert out["moment"] == "pre_toss"


def test_same_team_rejected(art):
    with pytest.raises(ValueError):
        predict_match(XI1, XI2, "v1", team1_name="T0", team2_name="T0", artifact_root=art)


def test_extreme_mismatch_stays_finite(art):
    # strongest-history XI vs complete unknowns, in both directions
    _ok(
        predict_match(
            XI1,
            [f"z{i}" for i in range(11)],
            "v1",
            team1_name="T0",
            team2_name="new",
            artifact_root=art,
        )
    )


def test_missing_artifact(tmp_path):
    with pytest.raises(ModelUnavailableError):
        predict_match(XI1, XI2, "v1", artifact_root=str(tmp_path / "nope"))


def test_corrupt_artifact(art, tmp_path):
    d = tmp_path / "corrupt"
    shutil.copytree(art, d)
    (d / "state.json").write_text("{not json")
    load_bundle.cache_clear()
    with pytest.raises(ModelUnavailableError):
        predict_match(XI1, XI2, "v1", artifact_root=str(d))


def test_weights_feature_mismatch_is_detected(art, tmp_path):
    d = tmp_path / "mismatch"
    shutil.copytree(art, d)
    w = json.loads((d / "pre_toss_logit.json").read_text())
    w["coef"] = w["coef"][:-1]
    (d / "pre_toss_logit.json").write_text(json.dumps(w))
    load_bundle.cache_clear()
    with pytest.raises(ModelUnavailableError):
        predict_match(XI1, XI2, "v1", artifact_root=str(d))


def test_nan_state_values_do_not_leak_nan(art, tmp_path):
    d = tmp_path / "nanstate"
    shutil.copytree(art, d)
    s = json.loads((d / "state.json").read_text())
    for k in list(s["p_elo"])[:5]:
        s["p_elo"][k] = float("nan")
    (d / "state.json").write_text(json.dumps(s))
    load_bundle.cache_clear()
    out = predict_match(XI1, XI2, "v1", artifact_root=str(d))
    _ok(out)


def test_class_mapping_stronger_side_favoured(tmp_path):
    """Label mapping: y=1 means team1 won. T0 wins every synthetic match it
    plays, so T0's XI must be favoured in both orientations."""
    root = str(_build(tmp_path, strong_team="T0"))
    xi0 = [f"T0_p{j}" for j in range(11)]
    a = predict_match(xi0, XI2, None, team1_name="T0", team2_name="T1", artifact_root=root)
    b = predict_match(XI2, xi0, None, team1_name="T1", team2_name="T0", artifact_root=root)
    assert a["team1_win_prob"] > 0.6
    assert b["team2_win_prob"] > 0.6
