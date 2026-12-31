"""Matches marked as not learnt from must leave no trace in any other feature."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_match_v2 import CFG, _inputs  # noqa: E402

from ml.models.match.features import POST_TOSS_FEATURES, build_features, build_match_table
from ml.models.match.ratings import RATING_FEATURES, build_rating_features, prepare


def _tables(inp, hidden):
    F = build_features(inp, no_update=hidden).set_index("match_id")[POST_TOSS_FEATURES]
    mt = build_match_table(inp)
    P = prepare(inp, inp["balls"], mt)
    learn = ~mt["match_id"].isin(hidden).to_numpy()
    R, _ = build_rating_features(P, CFG, "2021-01-01", learn=learn)
    return F, R.set_index("match_id")[RATING_FEATURES]


def test_hidden_matches_are_featurised_but_never_learnt_from():
    inp = _inputs(7)
    ids = inp["matches"]["match_id"]
    hidden = frozenset(ids[::4])
    F0, R0 = _tables(inp, hidden)
    assert set(hidden) <= set(F0.index) and set(hidden) <= set(R0.index)
    p = {k: v.copy() for k, v in inp.items()}
    h = p["matches"]["match_id"].isin(hidden)
    p["matches"].loc[h, "winner"] = p["matches"].loc[h, "team2"]
    p["balls"].loc[p["balls"]["match_id"].isin(hidden), "runs_batter"] = 6
    F1, R1 = _tables(p, hidden)
    np.testing.assert_array_equal(F0.to_numpy(), F1.to_numpy())
    np.testing.assert_allclose(R0, R1, atol=1e-9)
    # the same poison is visible when those matches are learnt from
    F2, R2 = _tables(p, frozenset())
    assert not np.allclose(F0, F2) and not np.allclose(R0, R2, atol=1e-3)
