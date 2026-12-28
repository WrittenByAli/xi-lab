"""_latest_by_player_file must return exactly what _latest_by_player(pd.read_parquet(...))
returned: the same players, in the same order, with the same rows and types, while
never holding the whole table in memory."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from backend.app.services import artifacts
from backend.app.services.artifacts import _latest_by_player, _latest_by_player_file


def _old(path, fmt=None):
    df = pd.read_parquet(path)
    if fmt is not None and "format" in df.columns:
        df = df[df["format"].astype(str).str.lower() == fmt]
    return _latest_by_player(df)


def _same(old: dict, new: dict) -> None:
    assert list(old) == list(new)
    for pid in old:
        assert list(old[pid]) == list(new[pid]), pid
        for col, a in old[pid].items():
            b = new[pid][col]
            assert type(a) is type(b), (pid, col)
            if isinstance(a, float) and math.isnan(a):
                assert math.isnan(b), (pid, col)
            else:
                assert a == b, (pid, col)


def _frame(n: int = 400, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    months = pd.date_range("2024-01-01", periods=6, freq="MS")
    return pd.DataFrame(
        {
            "snapshot_month": rng.choice(months, n),
            "format": rng.choice(["t20", "T20", "odi"], n),
            "player_id": rng.choice([f"p{i:03d}" for i in range(40)], n),
            "bat_rating": rng.normal(size=n),
            "bowl_rating": np.where(rng.random(n) < 0.2, np.nan, rng.normal(size=n)),
            "bat_hand": rng.choice(["R", "L"], n),
            "is_keeper": rng.random(n) < 0.1,
            "balls": rng.integers(0, 500, n),
        }
    )


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_matches_the_whole_frame_version(tmp_path, seed):
    path = tmp_path / "s.parquet"
    _frame(seed=seed).to_parquet(path)
    _same(_old(path), _latest_by_player_file(path))


@pytest.mark.parametrize("fmt", ["t20", "odi", "test"])
def test_format_filter_matches(tmp_path, fmt):
    path = tmp_path / "r.parquet"
    _frame(seed=3).to_parquet(path)
    _same(_old(path, fmt), _latest_by_player_file(path, fmt))


def test_a_tie_keeps_the_first_row_with_the_latest_month(tmp_path):
    path = tmp_path / "t.parquet"
    pd.DataFrame(
        {
            "player_id": ["a", "b", "a", "a"],
            "snapshot_month": pd.to_datetime(
                ["2024-02-01", "2024-01-01", "2024-03-01", "2024-03-01"]
            ),
            "value": [1.0, 2.0, 3.0, 4.0],
        }
    ).to_parquet(path)
    got = _latest_by_player_file(path)
    assert list(got) == ["a", "b"]
    assert got["a"]["value"] == 3.0
    _same(_old(path), got)


def test_missing_months_fall_back_to_idxmax(tmp_path):
    path = tmp_path / "n.parquet"
    pd.DataFrame(
        {
            "player_id": ["a", "a", "b"],
            "snapshot_month": pd.to_datetime(["2024-02-01", None, "2024-01-01"]),
            "value": [1.0, 2.0, 3.0],
        }
    ).to_parquet(path)
    _same(_old(path), _latest_by_player_file(path))


def test_no_matching_rows_is_empty(tmp_path):
    path = tmp_path / "e.parquet"
    _frame().to_parquet(path)
    assert _latest_by_player_file(path, "test") == {}


def test_a_saved_index_is_not_a_column(tmp_path):
    path = tmp_path / "i.parquet"
    _frame(seed=4).set_index(pd.Index(range(1000, 1400), name="row")).to_parquet(path)
    new = _latest_by_player_file(path)
    assert "row" not in next(iter(new.values()))
    old = {k: {c: v for c, v in r.items()} for k, r in _old(path).items()}
    _same(old, new)


def test_wide_tables_are_read_in_slices(tmp_path, monkeypatch):
    path = tmp_path / "w.parquet"
    df = _frame(seed=5)
    for i in range(20):
        df[f"extra_{i}"] = np.arange(len(df)) * i
    df.to_parquet(path)
    monkeypatch.setattr(artifacts, "_LATEST_COLUMN_SLICE", 3)
    _same(_old(path), _latest_by_player_file(path))
