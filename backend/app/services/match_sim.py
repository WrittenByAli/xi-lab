"""Full-match Monte Carlo used by the API routers.

Why this exists instead of calling ``ml.simulate.engine.simulate_match``
directly: ``simulate_match(team1_ctx, team2_batting, team2_bowling, ...)``
never reads its ``team2_bowling`` argument. Its 2nd-innings context reuses
``team1_ctx.bowling_attack`` (the attack that bowled at team1), so the
chasing side bats against *its own* bowlers and the first-batting side's
bowlers never affect the result. Every router that passed "the attack that
bowls at team2" there had it silently ignored, which made /simulate,
/compare and opponent-aware /recommend blind to the user's bowling.

This module builds both innings from ``simulate_innings`` (the engine's
vectorized primitive) with the correct attack on each side, keeps the same
common-random-number seeding scheme (innings 1 on ``seed``, innings 2 on
``seed + 1``), and honours the toss:

- ``team1_bats_first=True``  -> team1 bats first, team2 chases.
- ``team1_bats_first=False`` -> team2 bats first, team1 chases.
- ``team1_bats_first=None``  -> toss undecided: half the simulations each
  way (the batting order is unknown, so neither side gets it for free).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from ml.simulate.engine import BattingCard, BowlingCard, MatchContext, simulate_innings


@dataclass
class Side:
    batting: list[BattingCard]
    bowling: list[BowlingCard]


def _one_order(
    first: Side,
    second: Side,
    *,
    total_overs: int,
    phases: list,
    phase_names: list[str],
    n_sims: int,
    seed: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (first_scores, second_scores) for n_sims matches where `first`
    bats first against `second`'s attack and `second` chases against
    `first`'s attack."""
    inn1 = simulate_innings(
        MatchContext(
            batting_order=first.batting,
            bowling_attack=second.bowling,
            total_overs=total_overs,
            phases=phases,
            phase_names=phase_names,
        ),
        n_sims=n_sims,
        rng=np.random.default_rng(seed),
    )
    targets = inn1.scores.astype(np.int64) + 1
    inn2 = simulate_innings(
        MatchContext(
            batting_order=second.batting,
            bowling_attack=first.bowling,
            total_overs=total_overs,
            target=targets,
            phases=phases,
            phase_names=phase_names,
        ),
        n_sims=n_sims,
        rng=np.random.default_rng(seed + 1),
    )
    return inn1.scores, inn2.scores


def simulate_fixture(
    team1: Side,
    team2: Side,
    *,
    total_overs: int,
    phases: list,
    phase_names: list[str],
    n_sims: int,
    seed: int = 0,
    team1_bats_first: bool | None = True,
) -> dict:
    """Simulate team1 vs team2 and report results from team1's point of view.

    Returns team1/team2/tie probabilities (summing to 1), each side's score
    array, and ``team1_points``: a per-simulation array of 1 (team1 win),
    0.5 (tie) or 0 (loss) for paired comparisons. A chasing side's score
    stops when the target is reached, as in the real game.
    """
    if n_sims < 1:
        raise ValueError("n_sims must be >= 1")
    kw: dict[str, Any] = {"total_overs": total_overs, "phases": phases, "phase_names": phase_names}

    t1_parts, t2_parts = [], []
    if team1_bats_first is None:
        n_first = (n_sims + 1) // 2
        n_second = n_sims - n_first
        s1, s2 = _one_order(team1, team2, n_sims=n_first, seed=seed, **kw)
        t1_parts.append(s1)
        t2_parts.append(s2)
        if n_second:
            b2, b1 = _one_order(team2, team1, n_sims=n_second, seed=seed + 2, **kw)
            t1_parts.append(b1)
            t2_parts.append(b2)
    elif team1_bats_first:
        s1, s2 = _one_order(team1, team2, n_sims=n_sims, seed=seed, **kw)
        t1_parts.append(s1)
        t2_parts.append(s2)
    else:
        b2, b1 = _one_order(team2, team1, n_sims=n_sims, seed=seed, **kw)
        t1_parts.append(b1)
        t2_parts.append(b2)

    t1_scores = np.concatenate(t1_parts)
    t2_scores = np.concatenate(t2_parts)
    points = np.where(t1_scores > t2_scores, 1.0, np.where(t1_scores == t2_scores, 0.5, 0.0))

    n = len(points)
    win1 = int(np.sum(t1_scores > t2_scores))
    win2 = int(np.sum(t2_scores > t1_scores))
    ties = n - win1 - win2
    return {
        "team1_win_prob": win1 / n,
        "team2_win_prob": win2 / n,
        "tie_prob": ties / n,
        "team1_scores": t1_scores,
        "team2_scores": t2_scores,
        "team1_points": points,
    }


def toss_to_team1_bats_first(toss_decision: str | None) -> bool | None:
    """The UI's toss control is phrased from team1's (the user's side's)
    point of view: "bat" = team1 bats first, "bowl" = team1 bowls first,
    None = undecided."""
    if toss_decision == "bat":
        return True
    if toss_decision == "bowl":
        return False
    return None


def batting_first_label(team1_bats_first: bool | None) -> Literal["team1", "team2", "both"]:
    if team1_bats_first is None:
        return "both"
    return "team1" if team1_bats_first else "team2"
