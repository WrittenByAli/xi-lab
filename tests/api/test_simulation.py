"""Simulation correctness: probabilities, determinism, toss, bowling.

Uses the real T20 men's model (skipped when absent) plus synthetic cards
for engine-level checks that need controlled inputs.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from backend.app.services.match_sim import Side, simulate_fixture
from ml.simulate.engine import BattingCard, BowlingCard, MatchContext, simulate_match
from tests.api.conftest import requires_model

PHASES = ["powerplay", "middle", "death"]
KW = {"total_overs": 20, "phases": [[0, 5], [6, 15], [16, 19]], "phase_names": PHASES}


def _bat(pid, probs):
    return BattingCard(pid, {p: np.array(probs, dtype=float) for p in PHASES})


def _bowl(pid, probs):
    return BowlingCard(pid, {p: np.array(probs, dtype=float) for p in PHASES})


AVERAGE_BAT = [0.35, 0.30, 0.08, 0.01, 0.12, 0.06, 0.05, 0.02, 0.01]
STRONG_BOWL = [0.60, 0.20, 0.02, 0.00, 0.04, 0.01, 0.13, 0.00, 0.00]
WEAK_BOWL = [0.10, 0.20, 0.10, 0.01, 0.30, 0.20, 0.01, 0.05, 0.03]


def _side(prefix, bowl_probs):
    return Side(
        batting=[_bat(f"{prefix}b{i}", AVERAGE_BAT) for i in range(11)],
        bowling=[_bowl(f"{prefix}w{i}", bowl_probs) for i in range(5)],
    )


# ── engine-level regressions ─────────────────────────────────────────────────


def test_engine_simulate_match_uses_team2_bowling():
    """ml.simulate.engine.simulate_match used to ignore team2_bowling (the
    chase reused team1_ctx.bowling_attack, so the side batting second faced
    its own bowlers). Found in this audit; fixed in the engine by the ML
    owner. The API itself uses services/match_sim.py (which also handles
    the toss), but publish/backtest paths still call the engine directly."""
    bat = [_bat(f"b{i}", AVERAGE_BAT) for i in range(11)]
    ctx = MatchContext(batting_order=bat, bowling_attack=[_bowl("g", STRONG_BOWL)] * 5)
    strong = simulate_match(ctx, bat, [_bowl("s", STRONG_BOWL)] * 5, n_sims=2000)
    weak = simulate_match(ctx, bat, [_bowl("w", WEAK_BOWL)] * 5, n_sims=2000)
    assert weak["team2_mean_score"] > strong["team2_mean_score"]


def test_fixture_uses_each_sides_own_attack():
    """Team1's bowling must affect team2's score (regression for the engine
    bug above, which /simulate, /compare and /recommend all inherited)."""
    # Team2 bowls weakly, so team1 posts a big total and the chase is not cut short.
    t2 = _side("t2", WEAK_BOWL)
    strong = simulate_fixture(_side("a", STRONG_BOWL), t2, n_sims=3000, **KW)
    weak = simulate_fixture(_side("a", WEAK_BOWL), t2, n_sims=3000, **KW)
    assert weak["team2_scores"].mean() > strong["team2_scores"].mean() + 10
    assert strong["team1_win_prob"] > weak["team1_win_prob"]


def test_fixture_probabilities_sum_to_one_and_are_finite():
    for order in (True, False, None):
        r = simulate_fixture(
            _side("a", STRONG_BOWL), _side("b", WEAK_BOWL), n_sims=501, team1_bats_first=order, **KW
        )
        probs = [r["team1_win_prob"], r["team2_win_prob"], r["tie_prob"]]
        assert all(math.isfinite(p) and 0 <= p <= 1 for p in probs)
        assert sum(probs) == pytest.approx(1.0, abs=1e-12)
        assert len(r["team1_scores"]) == len(r["team2_scores"]) == 501
        assert r["team1_points"].mean() == pytest.approx(r["team1_win_prob"] + 0.5 * r["tie_prob"])


def test_fixture_toss_order_is_respected():
    """When team1 bats first its innings is never truncated by a chase; when
    it bats second, it stops once the target is passed (score <= target+5),
    so whoever chases has the 'chase' score shape."""
    a, b = _side("a", WEAK_BOWL), _side("b", WEAK_BOWL)
    first = simulate_fixture(a, b, n_sims=2000, team1_bats_first=True, **KW)
    second = simulate_fixture(a, b, n_sims=2000, team1_bats_first=False, **KW)
    # The chasing side wins => it finished at most 6 runs past the other score.
    t2_won = first["team2_scores"] > first["team1_scores"]
    assert np.all(first["team2_scores"][t2_won] - first["team1_scores"][t2_won] <= 6)
    t1_won = second["team1_scores"] > second["team2_scores"]
    assert np.all(second["team1_scores"][t1_won] - second["team2_scores"][t1_won] <= 6)
    # And the orders are genuinely different simulations.
    assert not np.array_equal(first["team1_scores"], second["team1_scores"])


def test_fixture_is_deterministic_for_a_seed():
    a, b = _side("a", STRONG_BOWL), _side("b", WEAK_BOWL)
    r1 = simulate_fixture(a, b, n_sims=300, seed=7, team1_bats_first=None, **KW)
    r2 = simulate_fixture(a, b, n_sims=300, seed=7, team1_bats_first=None, **KW)
    r3 = simulate_fixture(a, b, n_sims=300, seed=8, team1_bats_first=None, **KW)
    assert np.array_equal(r1["team1_scores"], r2["team1_scores"])
    assert np.array_equal(r1["team2_scores"], r2["team2_scores"])
    assert not np.array_equal(r1["team1_scores"], r3["team1_scores"])


def test_identical_sides_are_symmetric_when_toss_undecided():
    a, b = _side("a", STRONG_BOWL), _side("b", STRONG_BOWL)
    r = simulate_fixture(a, b, n_sims=6000, team1_bats_first=None, **KW)
    assert abs(r["team1_win_prob"] - r["team2_win_prob"]) < 0.05


# ── API level (real model) ───────────────────────────────────────────────────


def _xi(squad):
    return squad[:11]


@requires_model
def test_simulate_real_teams_properties(client, real_squads):
    (_, s1), (_, s2) = real_squads
    body = {"team1": _xi(s1), "team2": _xi(s2), "n_sims": 1000}
    r = client.post("/simulate", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    total = d["team1_win_prob"] + d["team2_win_prob"] + d["tie_prob"]
    assert total == pytest.approx(1.0, abs=2e-4)  # each value rounded to 4 dp
    for side in ("team1_scores", "team2_scores"):
        dist = d[side]
        assert all(math.isfinite(v) for v in dist.values())
        assert 0 <= dist["q10"] <= dist["median"] <= dist["q90"] <= 400
        assert dist["std"] >= 0
    assert d["batting_first"] == "both"
    assert d["n_sims"] == 1000


@requires_model
def test_simulate_is_deterministic_and_seedable(client, real_squads):
    (_, s1), (_, s2) = real_squads
    body = {"team1": _xi(s1), "team2": _xi(s2), "n_sims": 400}
    a = client.post("/simulate", json=body).json()
    b = client.post("/simulate", json=body).json()
    assert a == b
    c = client.post("/simulate", json={**body, "seed": 12345}).json()
    assert c["team1_scores"] != a["team1_scores"]


@requires_model
def test_simulate_toss_decision_changes_who_bats_first(client, real_squads):
    """Regression: toss_decision used to only tweak a model feature; team1
    always batted first, so "bowl first" was never simulated."""
    (_, s1), (_, s2) = real_squads
    base = {"team1": _xi(s1), "team2": _xi(s2), "n_sims": 1000}
    bat = client.post("/simulate", json={**base, "toss_decision": "bat"}).json()
    bowl = client.post("/simulate", json={**base, "toss_decision": "bowl"}).json()
    assert bat["batting_first"] == "team1"
    assert bowl["batting_first"] == "team2"
    # Batting second, team1's innings is cut short when it wins the chase,
    # so its score distribution must change.
    assert bat["team1_scores"] != bowl["team1_scores"]


@requires_model
def test_simulate_team1_bowling_matters(client, real_squads):
    """Regression for the engine bug: replacing team1's bowlers with
    non-bowling batters must raise team2's expected score."""
    (_, s1), (_, s2) = real_squads
    by_bowling = sorted(s1, key=lambda p: p["bowl_rating"], reverse=True)
    if len(by_bowling) < 16:
        pytest.skip("squad too small")
    # Same six batters; the other five are the squad's best vs worst bowlers,
    # all marked as bowling options so they make up the attack.
    worst5 = [dict(p, role="pure_bowl") for p in by_bowling[-5:]]
    best5 = [dict(p, role="pure_bowl") for p in by_bowling[:5]]
    core = [dict(p, role="pure_bat") for p in by_bowling[5:11]]
    with_bowlers, without = core + best5, core + worst5
    # Team1 bowls first, so team2's innings is never cut short by reaching a target.
    body = {"team2": _xi(s2), "n_sims": 2000, "toss_decision": "bowl"}
    r1 = client.post("/simulate", json={**body, "team1": with_bowlers}).json()
    r2 = client.post("/simulate", json={**body, "team1": without}).json()
    assert r2["team2_scores"]["mean"] > r1["team2_scores"]["mean"]


@requires_model
def test_compare_identical_variants_have_zero_delta(client, real_squads):
    (_, s1), (_, s2) = real_squads
    body = {"team1_a": _xi(s1), "team1_b": _xi(s1), "opponent": _xi(s2), "n_sims": 500}
    d = client.post("/compare", json=body).json()
    assert d["delta_wp"] == 0.0
    assert d["ci_lower"] == d["ci_upper"] == 0.0
    assert d["team_a_wp"] == d["team_b_wp"]


@requires_model
def test_compare_delta_equals_wp_difference(client, real_squads):
    """Regression: delta counted ties as losses while the WPs counted them
    as half a win, so delta != team_a_wp - team_b_wp."""
    (_, s1), (_, s2) = real_squads
    body = {"team1_a": _xi(s1), "team1_b": s1[1:12], "opponent": _xi(s2), "n_sims": 1000}
    d = client.post("/compare", json=body).json()
    assert d["delta_wp"] == pytest.approx(d["team_a_wp"] - d["team_b_wp"], abs=2e-4)
    assert d["ci_lower"] <= d["delta_wp"] <= d["ci_upper"]
    assert -1 <= d["delta_wp"] <= 1
