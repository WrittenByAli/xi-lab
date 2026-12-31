"""The engine plays cricket: strike, wickets, the bowling plan, and who gets picked to bowl.

Each test pins down something the earlier engine got wrong.
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from backend.app.services.sim_setup import pick_attack
from ml.simulate import engine
from ml.simulate.engine import (
    LEAGUE_PROBS,
    BattingCard,
    BowlingCard,
    MatchContext,
    bowling_value,
    draw_days,
    plan_overs,
    simulate_innings,
    simulate_match,
)

PHASES = [(0, 5), (6, 15), (16, 19)]
NAMES = ["powerplay", "middle", "death"]
DOT, ONE, FOUR, SIX, WICKET = 0, 1, 4, 5, 6


def _shift(**by_phase) -> dict[str, np.ndarray]:
    """League rates with some outcomes scaled: _shift(all={WICKET: 1.5}, death={SIX: 0.5})."""
    out = {}
    for name in NAMES:
        p = LEAGUE_PROBS[name].copy()
        for k, v in {**by_phase.get("all", {}), **by_phase.get(name, {})}.items():
            p[k] *= v
        out[name] = p / p.sum()
    return out


def _bat(n: int = 11, **kw) -> list[BattingCard]:
    return [BattingCard(f"bat{i}", _shift(**kw)) for i in range(n)]


def _bowl(name: str = "bowl", max_overs: int = 4, workload=None, **kw) -> BowlingCard:
    return BowlingCard(name, _shift(**kw), max_overs, workload)


def _ctx(batting=None, attack=None, target=None) -> MatchContext:
    return MatchContext(
        batting or _bat(), attack or [_bowl(f"b{i}") for i in range(5)], 20, target, PHASES, NAMES
    )


def _run(ctx, n=4000, **kw):
    return simulate_innings(ctx, n_sims=n, rng=np.random.default_rng(5), **kw)


def _only(outcome: int) -> dict[str, np.ndarray]:
    p = np.zeros(9)
    p[outcome] = 1.0
    return {n: p for n in NAMES}


def test_innings_ends_at_ten_wickets():
    out = [BattingCard(f"{i}", _only(WICKET)) for i in range(11)]
    r = _run(_ctx(out), n=50)
    assert (r.wickets == 10).all()
    assert (r.balls_faced == 10).all()


def test_both_openers_bat():
    r = _run(_ctx(), track=True)
    faced = r.batter_balls
    assert faced[1] == pytest.approx(faced[0], rel=0.15)
    assert faced[0] > faced[5] > faced[10] > 0


def test_singles_rotate_the_strike():
    """Six singles an over: the batters swap every ball, and again between overs."""
    r = _run(_ctx([BattingCard(f"{i}", _only(ONE)) for i in range(11)]), n=200, track=True)
    assert (r.scores >= 120).all()
    assert r.batter_balls[:2].sum() >= 119
    assert r.batter_balls[0] == pytest.approx(r.batter_balls[1], abs=8)


def test_fours_do_not_rotate_the_strike_until_the_over_ends():
    r = _run(_ctx([BattingCard(f"{i}", _only(FOUR)) for i in range(11)]), n=50, track=True)
    assert r.batter_balls[0] == pytest.approx(60, abs=2)


def test_average_v_average_plays_at_the_league_rate():
    """Ratios multiply, so two average cards must give the league's own rates back."""
    r = _run(_ctx())
    assert 140 < r.scores.mean() < 185
    assert 5 < r.wickets.mean() < 8.5


def test_batter_and_bowler_effects_are_not_halved():
    """A bowler with 1.5 times the wicket rate takes nearly 1.5 times the wickets
    (a little fewer: rates are renormalised). Averaging the two vectors gave at most 1.25."""
    n = 6000
    base = _run(_ctx(), n=n)
    strong = _run(_ctx(attack=[_bowl(f"b{i}", all={WICKET: 1.5}) for i in range(5)]), n=n)
    per_ball = [r.wickets.sum() / r.balls_faced.sum() for r in (base, strong)]
    assert 1.29 < per_ball[1] / per_ball[0] < 1.65


def test_plan_respects_quotas_and_never_bowls_two_overs_running():
    rng = np.random.default_rng(0)
    for n in (5, 6, 7):
        for _ in range(10):
            attack = [
                _bowl(f"{i}", all={WICKET: rng.uniform(0.6, 1.6), SIX: rng.uniform(0.6, 1.6)})
                for i in range(n)
            ]
            plan = plan_overs(attack, 20, PHASES, NAMES)
            assert len(plan) == 20
            assert max(np.bincount(plan)) <= 4
            assert all(a != b for a, b in zip(plan, plan[1:], strict=False))


def test_plan_covers_fifty_overs_and_a_short_attack():
    odi = [_bowl(f"{i}", max_overs=10) for i in range(5)]
    assert len(plan_overs(odi, 50, [(0, 9), (10, 39), (40, 49)], NAMES)) == 50
    assert len(plan_overs([_bowl("only")], 20, PHASES, NAMES)) == 20


def test_death_specialist_bowls_at_the_death():
    attack = [_bowl(f"{i}") for i in range(4)] + [
        _bowl("death", death={SIX: 0.5, FOUR: 0.6}, powerplay={SIX: 1.6, FOUR: 1.4})
    ]
    plan = plan_overs(attack, 20, PHASES, NAMES)
    assert sum(plan[o] == 4 for o in range(16, 20)) == 2  # the most without consecutive overs
    assert all(plan[o] != 4 for o in range(6))


def test_bowling_value_orders_bowlers():
    good, bad = _bowl(all={WICKET: 1.3, SIX: 0.8}), _bowl(all={WICKET: 0.8, SIX: 1.3})
    assert bowling_value(good, "middle") > bowling_value(_bowl(), "middle") == pytest.approx(0)
    assert bowling_value(bad, "middle") < 0


def _players(roles):
    return [{"player_id": f"p{i}", "role": r, "bowl_rating": -15.0} for i, r in enumerate(roles)]


def test_attack_is_the_best_five_not_the_first_five():
    roles = ["bat_allrounder"] * 5 + ["pure_bowl"] * 5 + ["pure_bat"]
    cards = [_bowl(f"p{i}", all={WICKET: 0.9}, workload=4.0) for i in range(5)]
    cards += [_bowl(f"p{i}", all={WICKET: 1.2}, workload=22.0) for i in range(5, 10)]
    cards += [_bowl("p10", workload=0.0)]
    picked = {c.player_id for c in pick_attack(cards, _players(roles))}
    assert picked == {f"p{i}" for i in range(5, 10)}


def test_attack_does_not_depend_on_list_order():
    roles = ["bat_allrounder", "pure_bowl", "bowl_allrounder"] * 3 + ["pure_bat", "keeper_bat"]
    rng = np.random.default_rng(1)
    cards = [
        _bowl(f"p{i}", all={WICKET: rng.uniform(0.7, 1.4)}, workload=rng.uniform(5, 22))
        for i in range(11)
    ]
    players = _players(roles)
    want = [c.player_id for c in pick_attack(cards, players)]
    for _ in range(5):
        o = rng.permutation(11)
        got = pick_attack([cards[i] for i in o], [players[i] for i in o])
        assert [c.player_id for c in got] == want


def test_a_batter_bowls_only_when_there_is_no_one_else():
    roles = ["pure_bat"] * 7 + ["pure_bowl"] * 4
    cards = [_bowl(f"p{i}", all={WICKET: 1.5}) for i in range(7)]
    cards += [_bowl(f"p{i}", all={WICKET: 0.8}) for i in range(7, 11)]
    picked = [c.player_id for c in pick_attack(cards, _players(roles))]
    assert set(picked[:4]) == {f"p{i}" for i in range(7, 11)}


def test_better_player_raises_win_probability_on_the_same_draws():
    """One better batter, or one better bowler, helps; and the paired difference is far less
    noisy than either estimate."""
    bat, attack = _bat(), [_bowl(f"b{i}") for i in range(5)]
    ctx = _ctx(bat, attack)
    better_bat = [BattingCard("star", _shift(all={SIX: 1.5, WICKET: 0.8})), *bat[1:]]
    better_bowl = [_bowl("star", all={WICKET: 1.4, SIX: 0.7}), *attack[1:]]
    for seed in range(3):
        base = simulate_match(ctx, bat, attack, n_sims=4000, crn_seed=seed)["team1_win_prob"]
        up_bat = simulate_match(_ctx(better_bat, attack), bat, attack, n_sims=4000, crn_seed=seed)
        up_bowl = simulate_match(ctx, bat, better_bowl, n_sims=4000, crn_seed=seed)
        assert 0.01 < up_bat["team1_win_prob"] - base < 0.15
        assert 0.01 < up_bowl["team1_win_prob"] - base < 0.15


def test_days_are_reproducible_and_a_good_day_scores_more():
    a, b = draw_days(100, 3), draw_days(100, 3)
    np.testing.assert_array_equal(a[0], b[0])
    good, bad = (_run(_ctx(), day=np.full(4000, z)).scores.mean() for z in (0.1, -0.1))
    assert good > bad + 5


def test_ten_thousand_simulations_are_quick():
    """The live server has a fraction of a CPU. Generous bound: CI machines vary."""
    ctx = _ctx()
    simulate_match(ctx, _bat(), ctx.bowling_attack, n_sims=100)
    t = time.perf_counter()
    simulate_match(ctx, _bat(), ctx.bowling_attack, n_sims=10000)
    assert time.perf_counter() - t < 3


def test_situation_table_is_sane():
    s = engine.load_situation()
    assert s is not None
    assert s.first.shape == s.second.shape == (20, 10, 9)
    assert s.chase.shape == (3, len(s.rate_edges) + 1, 9)
    assert all(np.isfinite(x).all() and (x > 0).all() for x in (s.first, s.second, s.chase))
    # After the powerplay, chasing a steep rate means more sixes than cruising.
    assert (s.chase[1:, -1, SIX] > s.chase[1:, 0, SIX]).all()
