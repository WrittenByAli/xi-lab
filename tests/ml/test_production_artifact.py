"""Smoke/stress tests against the real production match-model artifacts (skipped if absent)."""

from __future__ import annotations

import json
import math
import time

import pytest

from ml.models.match.predict import artifact_dir, load_bundle, predict_match

COMBOS = [("t20", "male"), ("t20", "female"), ("odi", "male"), ("odi", "female")]


def _available(fmt, gender):
    return (artifact_dir(fmt, gender) / "metadata.json").exists()


@pytest.mark.parametrize("fmt,gender", COMBOS)
def test_artifact_predicts(fmt, gender):
    if not _available(fmt, gender):
        pytest.skip("artifact not built")
    load_bundle.cache_clear()
    b = load_bundle(fmt, gender)
    names = list(b["name_map"])[:22]
    a = predict_match(names[:11], names[11:22], None, fmt=fmt, gender=gender)
    r = predict_match(names[11:22], names[:11], None, fmt=fmt, gender=gender)
    assert math.isfinite(a["team1_win_prob"])
    assert a["team1_win_prob"] + a["team2_win_prob"] == pytest.approx(1.0, abs=1e-12)
    assert a["team1_win_prob"] == pytest.approx(r["team2_win_prob"], abs=1e-9)


@pytest.mark.parametrize("gender", ["male", "female"])
def test_published_2026_scores_belong_to_a_model_that_never_saw_2026(gender):
    """The served model may be a refit that includes 2026 (train_final_v2.py --refresh), but
    then it must say so, and the published scores must name the earlier version instead."""
    if not _available("t20", gender):
        pytest.skip("artifact not built")
    served = json.loads((artifact_dir("t20", gender) / "metadata.json").read_text())
    assert set(served["models"]) == {"pre_toss", "post_toss"}
    scores = artifact_dir("t20", gender).parents[2] / "metrics" / f"backtest_t20_{gender}.json"
    if not scores.exists():
        pytest.skip("metrics not built")
    scored = json.loads(scores.read_text())
    assert scored["training_window"][1] < "2026-01-01"
    if served["training_window"][1] < "2026-01-01":
        assert scored["model_version"] == served["version"]
    else:
        assert served["refreshed"] is True
        assert scored["model_version"] != served["version"]


def test_latency_under_50ms():
    if not _available("t20", "male"):
        pytest.skip("artifact not built")
    load_bundle("t20", "male")
    xi = [f"x{i}" for i in range(11)]
    t0 = time.perf_counter()
    for _ in range(50):
        predict_match(
            xi, [f"y{i}" for i in range(11)], "unknown", toss_winner="team1", toss_decision="bat"
        )
    assert (time.perf_counter() - t0) / 50 < 0.05
