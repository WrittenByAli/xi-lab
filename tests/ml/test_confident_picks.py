"""Confident picks: the model names a winner only above a cut-off that was
chosen on validation data, and the committed file records how that choice
did on the 2026 holdout."""

from __future__ import annotations

import json

import pytest

from ml.experiments.confident_picks import at_cutoff, choose, wilson
from ml.models.match import predict as mp


@pytest.fixture
def cutoffs(monkeypatch, tmp_path):
    doc = {
        "models": {
            "t20_male": {
                "pre_toss": {
                    "cutoff": 0.78,
                    "holdout_2026": {"accuracy": 0.8554, "coverage": 0.2387},
                },
                "post_toss": {"cutoff": None},
            }
        }
    }
    f = tmp_path / "confident_picks.json"
    f.write_text(json.dumps(doc))
    monkeypatch.setattr(mp, "CONFIDENT_PICKS_FILE", f)
    mp.confident_cutoffs.cache_clear()
    yield
    mp.confident_cutoffs.cache_clear()


def test_pick_above_cutoff_names_the_favourite(cutoffs):
    assert mp.confident_pick("t20", "male", "pre_toss", 0.80)["pick"] == "team1"
    assert mp.confident_pick("t20", "male", "pre_toss", 0.20)["pick"] == "team2"
    out = mp.confident_pick("t20", "male", "pre_toss", 0.78)
    assert out == {
        "cutoff": 0.78,
        "pick": "team1",
        "holdout_accuracy": 0.8554,
        "holdout_coverage": 0.2387,
    }


def test_below_cutoff_is_too_close_to_call(cutoffs):
    for p in (0.5, 0.6, 0.77, 0.23):
        assert mp.confident_pick("t20", "male", "pre_toss", p)["pick"] is None


def test_no_cutoff_never_picks(cutoffs):
    assert mp.confident_pick("t20", "male", "post_toss", 0.99)["pick"] is None
    assert mp.confident_pick("odi", "male", "pre_toss", 0.99) == {
        "cutoff": None,
        "pick": None,
        "holdout_accuracy": None,
        "holdout_coverage": None,
    }


def test_missing_or_corrupt_file_disables_picks(monkeypatch, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    for f in (tmp_path / "missing.json", bad):
        monkeypatch.setattr(mp, "CONFIDENT_PICKS_FILE", f)
        mp.confident_cutoffs.cache_clear()
        assert mp.confident_pick("t20", "male", "pre_toss", 0.99)["pick"] is None
    mp.confident_cutoffs.cache_clear()


def test_wilson_interval():
    lo, hi = wilson(80, 100)
    assert lo == pytest.approx(0.7112, abs=1e-3) and hi == pytest.approx(0.8667, abs=1e-3)
    assert wilson(0, 0) == (0.0, 1.0)


def test_at_cutoff_counts_only_confident_matches():
    import numpy as np

    y = np.array([1, 0, 1, 0])
    p = np.array([0.9, 0.85, 0.55, 0.4])
    r = at_cutoff(y, p, 0.8)
    assert r["n"] == 2 and r["accuracy"] == 0.5 and r["coverage"] == 0.5


def test_choose_uses_latest_year_lower_bound():
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    rows = []
    for fold in (2023, 2024, 2025):
        p = rng.uniform(0.05, 0.95, 2000)
        y = (rng.uniform(size=2000) < p).astype(float)  # perfectly calibrated
        rows.append(pd.DataFrame({"y": y, "p": p, "fold": fold}))
    res = choose(pd.concat(rows, ignore_index=True))
    assert res["cutoff"] is not None
    latest = res["validation"]["by_year"]["2025"]
    assert latest["n"] >= 30 and latest["accuracy_ci95"][0] >= 0.80


def test_committed_file_matches_rule():
    """The committed cut-offs satisfy their own rule on the recorded validation
    numbers and carry a holdout result (scored once)."""
    doc = json.loads(mp.CONFIDENT_PICKS_FILE.read_text())
    assert "holdout_scored_at" in doc
    tm = doc["models"]["t20_male"]
    for moment in ("pre_toss", "post_toss"):
        e = tm[moment]
        assert e["cutoff"] is not None
        assert e["validation"]["by_year"]["2025"]["accuracy_ci95"][0] >= 0.80
        assert e["holdout_2026"]["n"] > 0
