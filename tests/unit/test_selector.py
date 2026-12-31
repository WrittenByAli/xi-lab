"""Tests for ml/optimize/selector.py: the team objective, composition rules,
batting order, bowling plan and the simulated swap search.

The history behind them: the objective used to add a batting and a bowling score per
player, so all-rounders beat specialists and a batter's few lucky overs made him a
bowler. Front-line bowlers were left out and part-timers were given four overs.
"""

from __future__ import annotations

from itertools import combinations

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


def test_select_xi_finds_the_swap_the_simulator_wants():
    # evaluate_fn rewards one bowler the ratings like least; the search must bring him in.
    def evaluate_fn(xi, n_sims=1000):
        return 0.5 + 0.2 * any(p.player_id == "W6" for p in xi)

    assert "W6" not in {p.player_id for p in select_xi(_squad16()).xi}
    res = select_xi(_squad16(), evaluate_fn=evaluate_fn)
    assert "W6" in {p.player_id for p in res.xi}
    assert len(res.xi) == 11


def test_a_swap_must_win_again_on_fresh_draws():
    """The best of many noisy estimates is flattered by its luck."""

    def evaluate_fn(xi, n_sims=1000):
        return 0.5 + 0.2 * any(p.player_id == "W6" for p in xi)

    evaluate_fn.final = lambda xi, n_sims: 0.5
    res = select_xi(_squad16(), evaluate_fn=evaluate_fn)
    assert "W6" not in {p.player_id for p in res.xi}


def test_simulator_cannot_break_the_composition_rules():
    def evaluate_fn(xi, n_sims=1000):  # wants batters only
        return 0.05 * sum(p.role == "pure_bat" for p in xi)

    xi = select_xi(_squad16(), evaluate_fn=evaluate_fn).xi
    assert sum(p.role == "pure_bowl" for p in xi) >= 5
    assert any(p.is_keeper for p in xi)


def test_select_xi_full_search_by_default():
    calls = []

    def evaluate_fn(xi, n_sims=1000):
        calls.append(n_sims)
        return 0.5

    res = select_xi(_squad16(), evaluate_fn=evaluate_fn)
    assert res.swap_matrix  # 5 bench players, each against the XI
    assert len(calls) > 30


def test_select_xi_slim_search_for_small_hosts():
    """RECOMMEND_CANDIDATES / RECOMMEND_SWAP_MATRIX: fewer swaps per step and no swap
    table, for a host with a fraction of a CPU."""
    calls = []

    def evaluate_fn(xi, n_sims=1000):
        calls.append(n_sims)
        return 0.5 + 0.2 * any(p.player_id == "W6" for p in xi)

    res = select_xi(_squad16(), evaluate_fn=evaluate_fn, n_candidates=8, swap_matrix=False)
    assert res.swap_matrix == {}
    assert len(res.xi) == 11
    # At most max_swaps steps of the XI + 8 swaps + 2 confirmations, and the final XI.
    assert len(calls) <= 5 * (1 + 8 + 2) + 1


def _random_squad(seed: int, n: int = 15) -> list[PlayerOption]:
    rng = np.random.default_rng(seed)
    roles = ["pure_bat", "bat_allrounder", "bowl_allrounder", "pure_bowl", "keeper_bat"]
    squad = []
    for i in range(n):
        bowls = rng.random() < 0.55
        squad.append(
            PlayerOption(
                f"p{i}",
                f"p{i}",
                roles[rng.integers(5)],
                50.0,
                -15.0,
                bool(i == 0 or rng.random() < 0.1),
                bool(rng.random() < 0.3),
                bat_value=float(rng.normal(0.9, 0.25)),
                bowl_value=float(rng.normal(-1.0, 0.1)),
                bat_pos=float(rng.uniform(1, 11)),
                overs=float(rng.uniform(0.5, 4)) if bowls else 0.0,
                trust=float(rng.random()),
            )
        )
    return squad


@pytest.mark.parametrize("seed", range(8))
def test_search_finds_the_same_best_xi_as_enumeration(seed):
    import ml.optimize.selector as sel

    squad = _random_squad(seed)
    objective = sel._Objective(squad, 4)
    every = np.array(list(combinations(range(len(squad)), 11)))
    players = objective.players
    want = {players[i].player_id for i in every[objective(every).argmax()]}
    got = {p.player_id for p in sel.generate_candidate_xis(squad, 1, 4)[0]}
    assert got == want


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


def test_xi_keeps_frontline_bowlers():
    """Regression: '5 bowling options' was satisfied by batting all-rounders,
    and the recommended India XI had no specialist bowler at all."""
    import ml.optimize.selector as sel

    for xi in sel.generate_candidate_xis(_india_like_squad(), 5, 4):
        assert sum(p.role in ("pure_bowl", "bowl_allrounder") for p in xi) >= sel._MIN_FRONTLINE


def test_bowling_plan_gives_frontline_bowlers_overs_first():
    import ml.optimize.selector as sel

    squad = _india_like_squad()
    xi = [squad[0], *squad[1:3], *squad[5:9], *squad[11:15]]
    plan = sel.suggest_bowling_plan(xi, 20, 4)
    assert sum(plan.values()) == 20
    assert all(plan.get(p.player_id, 0) == 4 for p in squad[11:15])


def _with_usage(pid, pos, overs, bowl=-1.0, bat=0.9, **kw) -> PlayerOption:
    return PlayerOption(
        pid,
        pid,
        kw.pop("role", "bat_allrounder"),
        80.0,
        -13.0,
        kw.pop("keeper", False),
        bat_pos=pos,
        overs=overs,
        bat_value=bat,
        bowl_value=bowl,
        trust=0.5,
        **kw,
    )


def _side_with_part_timer() -> list[PlayerOption]:
    return [
        _with_usage("wk", 1, 0.0, keeper=True),
        *[_with_usage(f"bat{i}", 2 + i, 0.0) for i in range(4)],
        # A batter who hardly bowls, with the best bowling figures in the side.
        _with_usage("lucky", 6, 0.1, bowl=-0.4),
        *[_with_usage(f"bowl{i}", 7 + i, 3.6, bat=0.6) for i in range(5)],
    ]


def test_part_timer_gets_no_overs_however_good_his_figures():
    plan = suggest_bowling_plan(_side_with_part_timer(), 20, 4)
    assert "lucky" not in plan
    assert plan == {f"bowl{i}": 4 for i in range(5)}


def test_part_timers_are_not_bowling_options():
    """Regression: a role label made a batter with a few overs a bowling option, and
    specialists were left on the bench for him."""
    squad = _side_with_part_timer()
    squad += [_with_usage(f"part{i}", 5, 0.2, bowl=-0.4, bat=1.1) for i in range(6)]
    xi = {p.player_id for p in generate_candidate_xis(squad, 1)[0]}
    assert {f"bowl{i}" for i in range(5)} <= xi


def test_batting_order_follows_usual_positions():
    from ml.optimize.selector import suggest_batting_order

    xi = _side_with_part_timer()
    assert suggest_batting_order(xi[::-1]) == [p.player_id for p in xi]


def test_plan_has_no_marathon_spell_in_a_test():
    plan = suggest_bowling_plan(_side_with_part_timer(), 90, 90)
    assert sum(plan.values()) == 90
    assert max(plan.values()) <= 23


# ── player values and usage (ml/optimize/player_value.py) ────────────────────

import pandas as pd  # noqa: E402

from ml.optimize.player_value import (  # noqa: E402
    player_matches,
    usage_table,
    value_params,
    value_rates,
)


def _history(n: int = 6):
    """Six matches of one team: X bowls 4 overs in the first five, Y never bowls."""
    days = pd.date_range("2024-01-01", periods=n, freq="10D")
    matches = pd.DataFrame({"match_id": [f"m{i}" for i in range(n)], "date": days})
    rows = []
    for i in range(n):
        rows.append((f"m{i}", "A", "Y", 1.0, None))
        if i < n - 1:  # two rows in one match: one batting, one bowling
            rows.append((f"m{i}", "A", "X", 9.0, None))
            rows.append((f"m{i}", "A", "X", None, 4.0))
    cols = ["match_id", "team", "player_id", "bat_position_actual", "overs_bowled"]
    return pd.DataFrame(rows, columns=cols), matches


def test_usage_counts_each_match_once():
    u = usage_table(player_matches(*_history()))
    assert u.players.at["X", "overs"] == 4.0 and u.players.at["X", "bat_pos"] == 9.0
    assert u.players.at["Y", "overs"] == 0.0
    team = u.team.set_index("player_id")
    assert team.at["Y", "trust"] == pytest.approx(1.0)
    assert 0.7 < team.at["X", "trust"] < 5 / 6  # missed the latest match, which counts most


def test_usage_is_strictly_as_of():
    lineups, matches = _history()
    pm = player_matches(lineups, matches)
    asof = usage_table(pm, asof=matches["date"][3])
    assert asof.players.at["X", "n"] == 3
    pm.loc[pm["date"] >= matches["date"][3], "overs"] = 0.0  # changing the future
    again = usage_table(pm, asof=matches["date"][3])
    pd.testing.assert_frame_equal(asof.players, again.players)


@pytest.mark.parametrize("gender", ["male", "female"])
def test_a_small_sample_is_pulled_to_the_prior(gender):
    """The same excellent economy counts for less over 24 balls than over 1,200."""
    row = {"bowl_share": 1.0, "overs": 3.5, "bat_pos": 9.0}
    few = {**row, "bowl_balls_wtd": 24, "bowl_runs_wtd": 16, "bowl_wkts_wtd": 3}
    many = {**row, "bowl_balls_wtd": 1200, "bowl_runs_wtd": 800, "bowl_wkts_wtd": 150}
    _, (none, small, large) = value_rates(pd.DataFrame([row, few, many]), value_params(gender))
    assert none < small < large
    assert small - none < 0.35 * (large - none)


def test_plan_shows_the_attack_that_was_simulated():
    """The bowling plan and the win chance shown with it must describe the same match."""

    def evaluate_fn(xi, n_sims=1000):
        return 0.5

    evaluate_fn.attack = lambda xi: ["W0", "W1", "W2", "W3", "W4"]
    res = select_xi(_squad16(), evaluate_fn=evaluate_fn, swap_matrix=False)
    assert res.bowling_plan == {f"W{i}": 4 for i in range(5)}
