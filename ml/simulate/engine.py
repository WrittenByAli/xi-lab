"""
Vectorized Monte Carlo T20 innings simulator with Common Random Numbers (CRN).

Simulates ball-by-ball outcomes using pre-computed outcome probability
vectors from the ball model, with optional posterior sampling from the
ability model for uncertainty propagation.

Key design:
  - Fully vectorized across N simulations (no Python per-ball loop)
  - CRN: all scenario comparisons share the same random draws, reducing
    variance of win-probability differences by 3-5x
  - Supports both 1st innings (no target) and 2nd innings (chasing target)
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

OUTCOME_CLASSES = ["dot", "1", "2", "3", "4", "6", "wicket", "wide", "noball"]
OUTCOME_RUNS = np.array([0, 1, 2, 3, 4, 6, 0, 1, 1], dtype=np.int32)
OUTCOME_IS_WICKET = np.array([0, 0, 0, 0, 0, 0, 1, 0, 0], dtype=np.int32)
OUTCOME_IS_LEGAL = np.array([1, 1, 1, 1, 1, 1, 1, 0, 0], dtype=np.int32)


@dataclass
class BattingCard:
    """One batter's ability profile for simulation."""

    player_id: str
    probs_by_phase: dict[str, np.ndarray]  # phase -> (9,) outcome probs


@dataclass
class BowlingCard:
    """One bowler's ability profile for simulation."""

    player_id: str
    probs_by_phase: dict[str, np.ndarray]
    max_overs: int = 4


@dataclass
class MatchContext:
    """Context for a single innings simulation."""

    batting_order: list[BattingCard]
    bowling_attack: list[BowlingCard]
    total_overs: int = 20
    target: int | np.ndarray | None = None  # None for 1st innings; a (n_sims,)
    # array lets a chase target vary per simulation (each sim chases whatever
    # the 1st innings scored in that same sim) without an n_sims-times Python
    # loop calling simulate_innings one simulation at a time.
    phases: list[tuple[int, int]] = field(default_factory=lambda: [(0, 5), (6, 14), (15, 19)])
    phase_names: list[str] = field(default_factory=lambda: ["powerplay", "middle", "death"])


@dataclass
class SimResult:
    """Result of simulating N innings."""

    scores: np.ndarray  # (N,) final scores
    wickets: np.ndarray  # (N,) final wickets
    balls_faced: np.ndarray  # (N,) legal balls used
    chased: np.ndarray | None  # (N,) bool, None if 1st innings


def _get_phase(over: int, phases: list[tuple[int, int]], phase_names: list[str]) -> str:
    for (lo, hi), name in zip(phases, phase_names, strict=False):
        if lo <= over <= hi:
            return name
    return phase_names[-1]


def _assign_bowlers(
    attack: list[BowlingCard],
    total_overs: int,
) -> list[int]:
    """Simple round-robin bowling assignment for each over."""
    assignments = []
    overs_bowled = [0] * len(attack)
    for over_idx in range(total_overs):
        for i in range(len(attack)):
            bowler_idx = (over_idx + i) % len(attack)
            if overs_bowled[bowler_idx] < attack[bowler_idx].max_overs:
                assignments.append(bowler_idx)
                overs_bowled[bowler_idx] += 1
                break
        else:
            assignments.append(0)
    return assignments


_UNIFORM9 = np.ones(9) / 9


def simulate_innings(
    ctx: MatchContext,
    n_sims: int = 10000,
    rng: np.random.Generator | None = None,
) -> SimResult:
    """
    Simulate n_sims independent innings.

    Uses vectorized operations: at each ball, all N sims advance together
    via numpy array ops over the whole (n_sims,) state, not a per-sim
    Python loop. (An earlier version of this function claimed that in its
    docstring but actually looped over every sim at every delivery —
    e.g. ~3.4M scalar Python iterations for a 10,000-sim ODI evaluation —
    which was the main reason recommend/simulate/backtest/publish were all
    slow. This version does the same math as array ops instead: gathering
    each sim's current batter's probability row, blending, and sampling
    from the row-wise CDF all at once.) The outcome for each sim is
    sampled from the combined batter×bowler probability vector using
    pre-drawn uniform random numbers (CRN).
    """
    if rng is None:
        rng = np.random.default_rng()

    max_legal_balls = ctx.total_overs * 6
    max_deliveries = max_legal_balls + 40  # buffer for extras

    scores = np.zeros(n_sims, dtype=np.int32)
    wickets = np.zeros(n_sims, dtype=np.int32)
    legal_balls = np.zeros(n_sims, dtype=np.int32)
    active = np.ones(n_sims, dtype=bool)

    chased = np.zeros(n_sims, dtype=bool) if ctx.target is not None else None
    target_per_sim = (
        ctx.target if isinstance(ctx.target, np.ndarray) else None
    )  # None means "use the scalar ctx.target directly" (or no target at all)

    batter_idx = np.zeros(n_sims, dtype=np.int32)
    max_batters = len(ctx.batting_order)

    bowler_assignments = _assign_bowlers(ctx.bowling_attack, ctx.total_overs)

    uniforms = rng.random((max_deliveries, n_sims))

    for delivery in range(max_deliveries):
        if not active.any():
            break

        # Sims that take a ball this delivery — captured before any state
        # change below, so every update this iteration is gated on the
        # same set (matches what the old per-sim loop's `if not active:
        # continue` guard did for each sim individually).
        acted = active

        current_over = np.minimum(legal_balls // 6, ctx.total_overs - 1)
        representative_over = int(np.median(current_over[acted]))
        phase_name = _get_phase(representative_over, ctx.phases, ctx.phase_names)

        bowler_idx = bowler_assignments[min(representative_over, len(bowler_assignments) - 1)]
        bowler = ctx.bowling_attack[bowler_idx]
        bowl_probs = bowler.probs_by_phase.get(
            phase_name, bowler.probs_by_phase.get("middle", _UNIFORM9)
        )

        # Every possible batter's probs for this phase, gathered once
        # (max_batters is ~11, not n_sims) and then indexed per-sim by
        # whichever batter that sim currently has at the crease.
        bat_probs_by_slot = np.stack(
            [
                b.probs_by_phase.get(phase_name, b.probs_by_phase.get("middle", _UNIFORM9))
                for b in ctx.batting_order
            ]
        )
        safe_batter_idx = np.minimum(batter_idx, max_batters - 1)
        bat_probs = bat_probs_by_slot[safe_batter_idx]  # (n_sims, 9)

        combined = 0.5 * bat_probs + 0.5 * bowl_probs
        combined = np.maximum(combined, 1e-8)
        combined /= combined.sum(axis=1, keepdims=True)

        cumprobs = np.cumsum(combined, axis=1)
        # Row-wise equivalent of np.searchsorted(cumprobs[i], u[i]) for
        # every sim at once: searchsorted's left-insertion index equals
        # the count of CDF entries strictly below u (a standard identity
        # for sorted arrays), which vectorizes as a broadcast compare+sum.
        outcome_idx = np.sum(cumprobs < uniforms[delivery][:, None], axis=1)
        outcome_idx = np.minimum(outcome_idx, 8)

        runs = OUTCOME_RUNS[outcome_idx]
        is_wicket = OUTCOME_IS_WICKET[outcome_idx].astype(bool)
        is_legal = OUTCOME_IS_LEGAL[outcome_idx].astype(bool)

        scores += np.where(acted, runs, 0)
        legal_balls += np.where(acted & is_legal, 1, 0)
        wickets += np.where(acted & is_wicket, 1, 0)
        batter_idx += np.where(acted & is_wicket, 1, 0)

        active = acted & (batter_idx < max_batters) & (legal_balls < max_legal_balls)

        if ctx.target is not None and chased is not None:
            sim_target = target_per_sim if target_per_sim is not None else ctx.target
            reached = acted & (scores >= sim_target)
            chased |= reached
            active &= ~reached

    return SimResult(
        scores=scores,
        wickets=wickets,
        balls_faced=legal_balls,
        chased=chased,
    )


def simulate_match(
    team1_ctx: MatchContext,
    team2_batting: list[BattingCard],
    team2_bowling: list[BowlingCard],
    n_sims: int = 10000,
    crn_seed: int = 0,
) -> dict:
    """
    Simulate a full T20 match: team1 bats first, team2 chases.

    team1_ctx.bowling_attack is TEAM 2's attack (it bowls the 1st innings);
    `team2_bowling` is TEAM 1's attack, used for the chase.

    Returns win probabilities and score distributions.
    """
    rng = np.random.default_rng(crn_seed)

    inn1 = simulate_innings(team1_ctx, n_sims=n_sims, rng=rng)

    # Each sim's target is whatever that same sim's 1st innings scored, so the
    # whole chase batch runs as ONE call with a per-sim target array — not
    # n_sims individual single-simulation calls (same total ball-processing
    # work either way, but this drops the n_sims-times Python/object-creation
    # overhead of a fresh MatchContext + rng + simulate_innings() call each).
    targets = inn1.scores.astype(np.int64) + 1
    # Team 1 bowls the chase. This used to pass team1_ctx.bowling_attack —
    # which is TEAM 2's attack (it bowled the 1st innings) — so team 2
    # chased against its own bowlers and team 1's bowling never mattered.
    ctx2 = MatchContext(
        batting_order=team2_batting,
        bowling_attack=team2_bowling if team2_bowling else team1_ctx.bowling_attack,
        total_overs=team1_ctx.total_overs,
        target=targets,
        phases=team1_ctx.phases,
        phase_names=team1_ctx.phase_names,
    )
    rng2 = np.random.default_rng(crn_seed + 1)
    inn2 = simulate_innings(ctx2, n_sims=n_sims, rng=rng2)
    team2_scores = inn2.scores
    team2_wickets = inn2.wickets

    win2 = int(np.sum(team2_scores >= targets))
    win1 = int(np.sum(team2_scores < targets - 1))
    ties = n_sims - win1 - win2

    return {
        "team1_win_prob": win1 / n_sims,
        "team2_win_prob": win2 / n_sims,
        "tie_prob": ties / n_sims,
        "team1_scores": inn1.scores,
        "team2_scores": team2_scores,
        "team1_mean_score": float(inn1.scores.mean()),
        "team2_mean_score": float(team2_scores.mean()),
        "team1_wickets_mean": float(inn1.wickets.mean()),
        "team2_wickets_mean": float(team2_wickets.mean()),
    }
