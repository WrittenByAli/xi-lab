"""RECOMMEND_CANDIDATES and RECOMMEND_SWAP_MATRIX: the full search by default,
a slimmer one when a small host sets them."""

from __future__ import annotations

import pytest

from backend.app import config
from backend.app.routers import recommend


@pytest.fixture(autouse=True)
def _restore():
    yield
    recommend.configure(config.load())


def test_defaults_are_the_full_search(monkeypatch):
    monkeypatch.delenv("RECOMMEND_CANDIDATES", raising=False)
    monkeypatch.delenv("RECOMMEND_SWAP_MATRIX", raising=False)
    s = config.load()
    assert s.recommend_candidates == 0
    assert s.recommend_swap_matrix is True
    recommend.configure(s)
    assert recommend.search.candidates is None  # params.yaml decides
    assert recommend.search.swap_matrix is True


def test_small_host_settings(monkeypatch):
    monkeypatch.setenv("RECOMMEND_CANDIDATES", "8")
    monkeypatch.setenv("RECOMMEND_SWAP_MATRIX", "false")
    recommend.configure(config.load())
    assert recommend.search.candidates == 8
    assert recommend.search.swap_matrix is False


def test_bad_values_fall_back(monkeypatch):
    monkeypatch.setenv("RECOMMEND_CANDIDATES", "lots")
    monkeypatch.setenv("RECOMMEND_SWAP_MATRIX", "")
    s = config.load()
    assert s.recommend_candidates == 0
    assert s.recommend_swap_matrix is True


def test_the_route_passes_the_settings_to_the_selector(monkeypatch):
    seen = {}

    def fake_select_xi(squad, **kw):
        seen.update(kw)
        raise recommend.InfeasibleSelectionError("stop here")

    monkeypatch.setattr(recommend, "select_xi", fake_select_xi)
    monkeypatch.setenv("RECOMMEND_CANDIDATES", "8")
    monkeypatch.setenv("RECOMMEND_SWAP_MATRIX", "false")
    recommend.configure(config.load())
    from backend.app.schemas.models import RecommendRequest

    req = RecommendRequest(
        squad=[
            {
                "player_id": f"p{i}",
                "name": f"P{i}",
                "role": "pure_bat",
                "bat_rating": 50.0,
                "bowl_rating": -50.0,
            }
            for i in range(12)
        ]
    )
    with pytest.raises(recommend.HTTPException):
        recommend.recommend(req)
    assert seen["n_candidates"] == 8
    assert seen["swap_matrix"] is False


def _squad(n):
    return [
        {
            "player_id": f"p{i}",
            "name": f"P{i}",
            "role": "pure_bat",
            "bat_rating": 50.0,
            "bowl_rating": -50.0,
            "is_keeper": i == 0,
        }
        for i in range(n)
    ]


@pytest.mark.parametrize(
    ("swap_env", "opponent", "n", "expect_note"),
    [
        ("false", "Pakistan", 14, True),
        ("true", "Pakistan", 14, False),  # full search: the table is there
        ("false", None, 14, False),  # no opponent, so no swap table either way
        ("false", "Pakistan", 11, False),  # no bench, nothing to swap
    ],
)
def test_a_switched_off_swap_table_is_explained(monkeypatch, swap_env, opponent, n, expect_note):
    # Regression: with RECOMMEND_SWAP_MATRIX=false the XI Builder's swap panel vanished with
    # no reason given.
    from ml.optimize.selector import SelectionResult

    class _Eval:
        def final(self, xi, n_sims):
            return 0.5

    def fake_select_xi(squad, **kw):
        xi = squad[:11]
        return SelectionResult(
            xi=xi,
            win_prob=0.5,
            batting_order=[p.player_id for p in xi],
            bowling_plan={},
            tie_set=[],
            swap_matrix={},
        )

    monkeypatch.setattr(recommend, "select_xi", fake_select_xi)
    monkeypatch.setattr(recommend, "_build_opponent_evaluate_fn", lambda *a: (_Eval(), None))
    monkeypatch.setattr(recommend, "build_player_feature_row", lambda *a: {})
    monkeypatch.setenv("RECOMMEND_SWAP_MATRIX", swap_env)
    recommend.configure(config.load())
    from backend.app.schemas.models import RecommendRequest

    req = RecommendRequest(squad=_squad(n), opponent_team=opponent)
    out = recommend.recommend(req)
    notes = [w for w in out.warnings if w.startswith("Swap suggestions are switched off")]
    assert bool(notes) is expect_note
    if expect_note:
        assert "Pakistan" in notes[0]
