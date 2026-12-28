"""Tests for ml/optimize/selector.py's ILP candidate generation.

Regression coverage for a real bug found while using the live-prediction
pipeline: the ILP objective summed raw bat_rating + bowl_rating, which
are not on comparable scales (bat ~0-170, bowl ~-10 to -110, less
negative being better). That let batting all-rounders' modest bowling
numerically outweigh genuine strike bowlers' weak batting, and concretely
dropped Bumrah and Shami from a recommended India ODI XI. Fixed by
normalizing both to [0,1] before combining (ml.optimize.selector._norm_bat
/_norm_bowl, mirroring ml.simulate.cards's functions of the same name).
"""

from __future__ import annotations

from ml.optimize.selector import PlayerOption, _norm_bat, _norm_bowl, generate_candidate_xis


class TestNormBowl:
    def test_elite_bowler_ranks_above_non_bowler(self):
        # Bumrah-ish rating vs a specialist batter's "never bowls" prior.
        assert _norm_bowl(-12.1) > _norm_bowl(-73.0)

    def test_increases_as_raw_increases(self):
        # Less negative must always normalize higher (better).
        assert _norm_bowl(-11.5) > _norm_bowl(-14.0) > _norm_bowl(-18.0)

    def test_spread_comparable_to_batting(self):
        # Regression: on the old (raw + 50) / 40 scale the active players'
        # 5th-95th percentile bowling range (-18.5..-11.7) spanned 0.17
        # while batting (49..94) spanned 0.6, so bowling hardly counted.
        bowl_spread = _norm_bowl(-11.7) - _norm_bowl(-18.5)
        bat_spread = _norm_bat(94.4) - _norm_bat(49.0)
        assert bowl_spread > 0.75 * bat_spread

    def test_unrated_placeholder_is_zero(self):
        assert _norm_bowl(-50.0) == 0.0

    def test_clipped_to_unit_interval(self):
        assert _norm_bowl(-5.0) == 1.0
        assert _norm_bowl(-200.0) == 0.0


def _batter(pid: str, bat: float) -> PlayerOption:
    return PlayerOption(
        player_id=pid,
        name=pid,
        role="pure_bat",
        bat_rating=bat,
        bowl_rating=-50.0,
        is_keeper=False,
    )


def _bowler(pid: str, bowl: float) -> PlayerOption:
    return PlayerOption(
        player_id=pid,
        name=pid,
        role="pure_bowl",
        bat_rating=50.0,
        bowl_rating=bowl,
        is_keeper=False,
    )


def _keeper(pid: str, bat: float) -> PlayerOption:
    return PlayerOption(
        player_id=pid,
        name=pid,
        role="keeper_bat",
        bat_rating=bat,
        bowl_rating=-50.0,
        is_keeper=True,
    )


class TestGenerateCandidateXis:
    def test_does_not_systematically_drop_elite_specialist_bowlers(self):
        # 6 strong batters, 1 keeper, 2 elite specialist bowlers (Bumrah/
        # Shami-ish ratings), 2 weak bench bowlers. Every optimal-ish XI
        # needs the 2 elite bowlers to meet the "5 bowling options"
        # constraint sensibly — if the objective still favored raw
        # bat+bowl sums, the weak-batting elite bowlers would lose out to
        # padding the XI with extra specialist batters instead.
        squad = [
            _keeper("K1", 90.0),
            *[_batter(f"B{i}", 85.0 + i) for i in range(6)],
            _bowler("Elite1", -12.0),
            _bowler("Elite2", -13.0),
            _bowler("Weak1", -60.0),
            _bowler("Weak2", -65.0),
        ]

        candidates = generate_candidate_xis(squad, n_candidates=10, max_overseas=11)
        assert candidates, "expected at least one feasible XI"

        best = candidates[0]
        best_ids = {p.player_id for p in best}
        assert "Elite1" in best_ids
        assert "Elite2" in best_ids


class TestNormBat:
    def test_increases_with_rating(self):
        assert _norm_bat(100.0) > _norm_bat(50.0) > _norm_bat(20.0)


# ── Regressions added in the backend audit ───────────────────────────────────

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from ml.optimize.selector import (  # noqa: E402
    InfeasibleSelectionError,
    select_xi,
    suggest_bowling_plan,
)


def _squad16() -> list[PlayerOption]:
    return [
        _keeper("K1", 80.0),
        _keeper("K2", 60.0),
        *[_batter(f"B{i}", 60.0 + 3 * i) for i in range(7)],
        *[_bowler(f"W{i}", -12.0 - 3 * i) for i in range(7)],
    ]


class TestCandidateGeneration:
    def test_candidates_are_distinct_and_valid(self):
        cands = generate_candidate_xis(_squad16(), n_candidates=30, max_overseas=4)
        keys = [frozenset(p.player_id for p in c) for c in cands]
        assert len(keys) == len(set(keys)) == 30
        for c in cands:
            assert len(c) == 11
            assert any(p.is_keeper for p in c)
            assert sum(p.role == "pure_bowl" for p in c) >= 5

    def test_stops_when_squad_is_exhausted(self):
        squad = _squad16()[:12]  # only C(12, 11) = 12 possible XIs, fewer feasible
        cands = generate_candidate_xis(squad, n_candidates=30, max_overseas=11)
        assert 1 <= len(cands) <= 12

    def test_duplicate_ids_rejected(self):
        squad = _squad16()
        squad[1] = squad[0]
        with pytest.raises(InfeasibleSelectionError):
            generate_candidate_xis(squad)

    def test_overseas_infeasible_raises(self):
        squad = [PlayerOption(**{**vars(p), "is_overseas": True}) for p in _squad16()[:12]]
        with pytest.raises(InfeasibleSelectionError):
            select_xi(squad, max_overseas=4)

    def test_no_keeper_still_yields_ilp_candidates(self):
        squad = [p for p in _squad16() if not p.is_keeper]
        cands = generate_candidate_xis(squad, n_candidates=5)
        assert len(cands) == 5 and all(len(c) == 11 for c in cands)


class TestBowlingPlan:
    @pytest.mark.parametrize("overs,cap", [(20, 4), (50, 10)])
    def test_plan_fills_the_innings(self, overs, cap):
        xi = generate_candidate_xis(_squad16(), n_candidates=1)[0]
        plan = suggest_bowling_plan(xi, overs, cap)
        assert sum(plan.values()) == overs
        assert max(plan.values()) <= cap

    def test_too_few_specialists_tops_up(self):
        xi = [
            _keeper("K", 70.0),
            *[_batter(f"B{i}", 60.0) for i in range(7)],
            *[_bowler(f"W{i}", -15.0) for i in range(3)],
        ]
        plan = suggest_bowling_plan(xi, 20, 4)
        assert sum(plan.values()) == 20


def test_select_xi_racing_picks_the_best_candidate():
    # evaluate_fn rewards one specific bowler; the optimiser must find an XI with him.
    def evaluate_fn(xi, n_sims=1000):
        return 0.5 + 0.1 * any(p.player_id == "W6" for p in xi)

    res = select_xi(_squad16(), evaluate_fn=evaluate_fn)
    assert "W6" in {p.player_id for p in res.xi}
    assert len(res.xi) == 11


def test_select_xi_full_search_by_default():
    calls = []

    def evaluate_fn(xi, n_sims=1000):
        calls.append(n_sims)
        return 0.5

    res = select_xi(_squad16(), evaluate_fn=evaluate_fn)
    assert res.swap_matrix  # 5 bench players, each against the XI
    assert len(calls) > 30


def test_select_xi_slim_search_for_small_hosts():
    """RECOMMEND_CANDIDATES / RECOMMEND_SWAP_MATRIX: fewer candidates raced and
    no swap table, for a host with a fraction of a CPU."""
    calls = []

    def evaluate_fn(xi, n_sims=1000):
        calls.append(n_sims)
        return 0.5 + 0.1 * any(p.player_id == "W6" for p in xi)

    res = select_xi(_squad16(), evaluate_fn=evaluate_fn, n_candidates=8, swap_matrix=False)
    assert res.swap_matrix == {}
    assert len(res.xi) == 11
    assert "W6" in {p.player_id for p in res.xi}
    # 8 candidates halve over the racing rounds: 8 + 4 + 2 (+ the last pair).
    assert len(calls) <= 8 + 4 + 2 + 2


def test_enumeration_matches_ilp(monkeypatch):
    """The in-process enumeration (squads <= 22) must return exactly the
    ILP's k-best XIs; it exists only because CBC subprocesses are slow."""
    pytest.importorskip("pulp")
    import ml.optimize.selector as sel

    rng = np.random.default_rng(3)
    roles = ["pure_bat", "bat_allrounder", "bowl_allrounder", "pure_bowl", "keeper_bat"]
    squad = [
        PlayerOption(
            f"p{i}",
            f"p{i}",
            roles[rng.integers(5)],
            float(rng.uniform(10, 150)),
            float(rng.uniform(-90, -8)),
            bool(i == 0 or rng.random() < 0.1),
            bool(rng.random() < 0.3),
        )
        for i in range(15)
    ]
    enum = [frozenset(p.player_id for p in c) for c in sel.generate_candidate_xis(squad, 12, 4)]
    monkeypatch.setattr(sel, "_ENUMERATE_MAX_SQUAD", 0)
    ilp = [frozenset(p.player_id for p in c) for c in sel.generate_candidate_xis(squad, 12, 4)]
    assert enum == ilp


def _india_like_squad() -> list[PlayerOption]:
    """Ratings on the scale the refreshed ability model produces: every
    player's bowl_rating sits in a narrow band (-12 to -18), so the rating
    objective alone prefers batting all-rounders over front-line bowlers."""
    squad = [PlayerOption("K", "K", "keeper_bat", 110.0, -16.5, True)]
    squad += [PlayerOption(f"B{i}", f"B{i}", "pure_bat", 105.0 + i, -17.0, False) for i in range(4)]
    squad += [
        PlayerOption(f"A{i}", f"A{i}", "bat_allrounder", 100.0 + i, -12.5, False) for i in range(6)
    ]
    squad += [
        PlayerOption(f"F{i}", f"F{i}", "pure_bowl", 50.0 + i, -12.8 + 0.1 * i, False)
        for i in range(5)
    ]
    return squad


@pytest.mark.parametrize("enumerate_", [True, False])
def test_xi_keeps_frontline_bowlers(monkeypatch, enumerate_):
    """Regression: '5 bowling options' was satisfied by batting all-rounders,
    and the recommended India XI had no specialist bowler at all."""
    import ml.optimize.selector as sel

    if not enumerate_:
        pytest.importorskip("pulp")
        monkeypatch.setattr(sel, "_ENUMERATE_MAX_SQUAD", 0)
    for xi in sel.generate_candidate_xis(_india_like_squad(), 5, 4):
        assert sum(p.role in ("pure_bowl", "bowl_allrounder") for p in xi) >= sel._MIN_FRONTLINE


def test_bowling_plan_gives_frontline_bowlers_overs_first():
    import ml.optimize.selector as sel

    squad = _india_like_squad()
    xi = [squad[0], *squad[1:3], *squad[5:9], *squad[11:15]]
    plan = sel.suggest_bowling_plan(xi, 20, 4)
    assert sum(plan.values()) == 20
    assert all(plan.get(p.player_id, 0) == 4 for p in squad[11:15])
