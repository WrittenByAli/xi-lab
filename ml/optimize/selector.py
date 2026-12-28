"""
XI selection via Integer Linear Programming (ILP) + racing search.

Given a squad of ~15-20 players, finds the best XI that maximizes
expected win probability subject to team composition constraints.

Constraints:
  - Exactly 11 players
  - At least 1 keeper
  - At least 5 bowling options (players who bowl)
  - At least 5 specialist batters in top 7
  - Max 4 overseas (if applicable)

Racing search (successive halving):
  Start with ILP_N_CANDIDATES top XIs, simulate RACING_INITIAL_SIMS each,
  halve the field each round, doubling sims per round, until ≤2 remain.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

try:
    import pulp
except ImportError:
    pulp = None

import yaml

ROOT = Path(__file__).resolve().parents[2]
PARAMS = yaml.safe_load((ROOT / "params.yaml").read_text())


# _norm_bat mirrors ml.simulate.cards's function of the same name;
# _norm_bowl no longer does (see the audit note above it). They are
# duplicated rather than imported because cards.py pulls in LightGBM.
#
# bat_rating and bowl_rating are not on comparable scales (bat ~0-170,
# bowl ~-8 to -110, LESS negative being better — bowl_rating is
# -(shrunk economy + shrunk strike rate)/2, so an elite bowler's low
# econ/strike-rate keeps it small in magnitude, while a non-bowler
# shrunk toward their role group's poor-emergency-over prior lands much
# more negative). An ILP objective over the raw sum is dominated by
# bat_rating — it credits a batting all-rounder's modest bowling more
# than it credits a genuine strike bowler's weak batting hurts them, and
# in practice dropped Bumrah, Shami and the specialist opener entirely
# from a recommended India ODI XI against a real, strong Australian
# attack. Normalizing both to [0,1] before combining is the same fix
# already applied where ratings feed the simulator (see git history:
# "normalize ratings to [0,1] in simulator and compare card builders")
# — this was the one place it was missed, and cards.py's own version of
# _norm_bowl had the sign backwards until the same pass that added this
# comment (see ml.simulate.cards._norm_bowl for the full derivation).
def _norm_bat(raw: float) -> float:
    return float(np.clip((raw - 25) / 75, 0, 1))


# Audit (2026-12): the comment above assumed non-bowlers land at -50 to
# -110. They don't: shrinkage pulls everyone toward their role's prior, and
# among players active in the last 24 months the 5th-95th percentile of
# bowl_rating is -18.5 to -11.7 (men) and -20.8 to -11.1 (women), with pure
# batters at about -17.5. On the old (raw + 50) / 40 scale that whole range
# became 0.77-0.96, while batting spans about 0.3-0.9, so bowling barely moved the
# objective and the recommended India XI left out Bumrah and Varun
# Chakravarthy. The selector now maps -20 -> 0 and -11 -> 1, which gives
# both disciplines a similar spread. Unrated players (-50) still map to 0.
# ml.simulate.cards keeps its own scale: the simulator was backtested with
# it, and changing it would need a new simulator backtest.
def _norm_bowl(raw: float) -> float:
    return float(np.clip((raw + 20) / 9, 0, 1))


@dataclass
class PlayerOption:
    """A player available for selection."""

    player_id: str
    name: str
    role: str  # pure_bat, bat_allrounder, bowl_allrounder, pure_bowl, keeper_bat
    bat_rating: float
    bowl_rating: float
    is_keeper: bool
    is_overseas: bool = False
    bat_hand: str = "R"
    bowl_type: str = "none"


@dataclass
class SelectionResult:
    """Output of the selection optimizer."""

    xi: list[PlayerOption]
    win_prob: float
    batting_order: list[str]
    bowling_plan: dict[str, int]  # player_id -> overs
    tie_set: list[list[str]]  # alternative XIs within CI
    swap_matrix: dict[str, dict[str, float]]  # in -> {out -> delta_wp}


class InfeasibleSelectionError(ValueError):
    """No valid XI exists for this squad under the requested constraints."""


_BOWLING_ROLES = ("bowl_allrounder", "pure_bowl", "bat_allrounder")
_FRONTLINE_ROLES = ("bowl_allrounder", "pure_bowl")
_MIN_FRONTLINE = int(PARAMS.get("optimizer", {}).get("min_frontline_bowlers", 4))


def _check_squad(squad: list[PlayerOption], max_overseas: int) -> None:
    ids = [p.player_id for p in squad]
    if len(set(ids)) != len(ids):
        raise InfeasibleSelectionError("The squad lists the same player more than once.")
    if len(squad) < 11:
        raise InfeasibleSelectionError("The squad needs at least 11 players.")
    if max_overseas < 0:
        raise InfeasibleSelectionError("max_overseas cannot be negative.")
    locals_ = sum(1 for p in squad if not p.is_overseas)
    if locals_ + max_overseas < 11:
        raise InfeasibleSelectionError(
            f"Only {locals_} non-overseas players and at most {max_overseas} overseas "
            "players allowed: an XI of 11 is impossible."
        )


def generate_candidate_xis(
    squad: list[PlayerOption],
    n_candidates: int = 30,
    max_overseas: int = 4,
) -> list[list[PlayerOption]]:
    """
    Generate up to n_candidates distinct XIs with an ILP: the k-best XIs by
    normalized rating, each solve adding a "no-good" cut that excludes every
    XI already found (sum of its x_i <= 10). Small random noise on the
    objective breaks exact ties.

    The earlier version re-solved the same ILP with noise only, up to
    3 x n_candidates times, and discarded duplicates; for a 15-18 player
    squad most solves returned an XI it already had, so a single /recommend
    spent ~90 CBC subprocess launches (~3 s) to find a handful of
    candidates. The cut guarantees a new XI per solve and stops as soon as
    no further XI exists.

    Composition constraints: exactly 11; at least one keeper (when the squad
    has one); at least 5 bowling options (or as many as the squad has), of
    which at least `min_frontline_bowlers` (params.yaml) are front-line
    bowlers (or as many as the squad has); at most `max_overseas` overseas.
    """
    _check_squad(squad, max_overseas)

    n = len(squad)
    has_keeper = any(p.is_keeper for p in squad)
    n_bowling = sum(1 for p in squad if p.role in _BOWLING_ROLES)
    min_bowlers = min(5, n_bowling)
    n_frontline = sum(1 for p in squad if p.role in _FRONTLINE_ROLES)
    min_frontline = min(_MIN_FRONTLINE, n_frontline, min_bowlers)

    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.01, n)
    weights = [
        _norm_bat(p.bat_rating) + _norm_bowl(p.bowl_rating) + noise[i] for i, p in enumerate(squad)
    ]

    if n <= _ENUMERATE_MAX_SQUAD:
        return _enumerate_k_best(
            squad, weights, n_candidates, max_overseas, has_keeper, min_bowlers, min_frontline
        )
    if pulp is None:
        return [_greedy_select(squad, max_overseas)]

    prob = pulp.LpProblem("xi_select", pulp.LpMaximize)
    x = {i: pulp.LpVariable(f"x_{i}", cat="Binary") for i in range(n)}
    prob += pulp.lpSum(x[i] * weights[i] for i in range(n))
    prob += pulp.lpSum(x[i] for i in range(n)) == 11
    if has_keeper:
        prob += pulp.lpSum(x[i] for i in range(n) if squad[i].is_keeper) >= 1
    if min_bowlers:
        prob += pulp.lpSum(x[i] for i in range(n) if squad[i].role in _BOWLING_ROLES) >= min_bowlers
    if min_frontline:
        prob += (
            pulp.lpSum(x[i] for i in range(n) if squad[i].role in _FRONTLINE_ROLES) >= min_frontline
        )
    prob += pulp.lpSum(x[i] for i in range(n) if squad[i].is_overseas) <= max_overseas

    candidates: list[list[PlayerOption]] = []
    for _ in range(n_candidates):
        prob.solve(pulp.PULP_CBC_CMD(msg=0))
        if prob.status != pulp.constants.LpStatusOptimal:
            break
        chosen = [i for i in range(n) if (x[i].varValue or 0) > 0.5]
        if len(chosen) != 11:
            break
        candidates.append([squad[i] for i in chosen])
        prob += pulp.lpSum(x[i] for i in chosen) <= 10

    if not candidates:
        candidates.append(_greedy_select(squad, max_overseas))

    return candidates


# Up to C(22, 11) = 705,432 subsets, enumerating every XI in-process is exact
# and much faster than launching a CBC subprocess per candidate (~30-100 ms
# each on Windows). Larger squads use the ILP.
_ENUMERATE_MAX_SQUAD = 22


def _enumerate_k_best(
    squad: list[PlayerOption],
    weights: list[float],
    k: int,
    max_overseas: int,
    has_keeper: bool,
    min_bowlers: int,
    min_frontline: int = 0,
) -> list[list[PlayerOption]]:
    """Exact k-best feasible XIs by objective (same result as the ILP with
    no-good cuts, up to ties)."""
    from itertools import combinations

    n = len(squad)
    idx = np.fromiter(
        (i for combo in combinations(range(n), 11) for i in combo), dtype=np.int16
    ).reshape(-1, 11)
    keeper = np.array([p.is_keeper for p in squad])
    bowler = np.array([p.role in _BOWLING_ROLES for p in squad])
    frontline = np.array([p.role in _FRONTLINE_ROLES for p in squad])
    overseas = np.array([p.is_overseas for p in squad])
    ok = overseas[idx].sum(axis=1) <= max_overseas
    if has_keeper:
        ok &= keeper[idx].any(axis=1)
    if min_bowlers:
        ok &= bowler[idx].sum(axis=1) >= min_bowlers
    if min_frontline:
        ok &= frontline[idx].sum(axis=1) >= min_frontline
    idx = idx[ok]
    if len(idx) == 0:
        return [_greedy_select(squad, max_overseas)]
    score = np.asarray(weights)[idx].sum(axis=1)
    top = np.argsort(-score, kind="stable")[:k]
    return [[squad[i] for i in idx[t]] for t in top]


def _greedy_select(
    squad: list[PlayerOption],
    max_overseas: int = 4,
) -> list[PlayerOption]:
    """Fallback greedy selection when PuLP is unavailable."""
    keepers = [p for p in squad if p.is_keeper]
    bowlers = [p for p in squad if p.role in ("pure_bowl", "bowl_allrounder")]
    batters = [p for p in squad if p.role in ("pure_bat", "bat_allrounder", "keeper_bat")]

    selected = []
    selected_ids = set()

    if keepers:
        k = max(keepers, key=lambda p: p.bat_rating)
        selected.append(k)
        selected_ids.add(k.player_id)

    for p in sorted(bowlers, key=lambda p: p.bowl_rating, reverse=True):
        if p.player_id not in selected_ids and len(selected) < 11:
            overseas_count = sum(1 for s in selected if s.is_overseas)
            if not p.is_overseas or overseas_count < max_overseas:
                selected.append(p)
                selected_ids.add(p.player_id)
                if len([s for s in selected if s.role in ("pure_bowl", "bowl_allrounder")]) >= 5:
                    break

    for p in sorted(batters, key=lambda p: p.bat_rating, reverse=True):
        if p.player_id not in selected_ids and len(selected) < 11:
            overseas_count = sum(1 for s in selected if s.is_overseas)
            if not p.is_overseas or overseas_count < max_overseas:
                selected.append(p)
                selected_ids.add(p.player_id)

    remaining = sorted(
        [p for p in squad if p.player_id not in selected_ids],
        key=lambda p: _norm_bat(p.bat_rating) + _norm_bowl(p.bowl_rating),
        reverse=True,
    )
    for p in remaining:
        if len(selected) >= 11:
            break
        overseas_count = sum(1 for s in selected if s.is_overseas)
        if not p.is_overseas or overseas_count < max_overseas:
            selected.append(p)
            selected_ids.add(p.player_id)

    return selected[:11]


def suggest_batting_order(xi: list[PlayerOption]) -> list[str]:
    """Suggest a batting order based on role and rating."""
    [p for p in xi if p.is_keeper]
    openers = sorted(
        [p for p in xi if p.role in ("pure_bat", "keeper_bat", "bat_allrounder")],
        key=lambda p: p.bat_rating,
        reverse=True,
    )[:2]

    middle = sorted(
        [
            p
            for p in xi
            if p not in openers and p.role in ("pure_bat", "bat_allrounder", "keeper_bat")
        ],
        key=lambda p: p.bat_rating,
        reverse=True,
    )

    lower = sorted(
        [p for p in xi if p not in openers and p not in middle],
        key=lambda p: p.bat_rating,
        reverse=True,
    )

    order = openers + middle + lower
    seen = set()
    deduped = []
    for p in order:
        if p.player_id not in seen:
            deduped.append(p.player_id)
            seen.add(p.player_id)

    for p in xi:
        if p.player_id not in seen:
            deduped.append(p.player_id)
            seen.add(p.player_id)

    return deduped


def suggest_bowling_plan(
    xi: list[PlayerOption], total_overs: int = 20, max_per_bowler: int | None = None
) -> dict[str, int]:
    """Allocate overs to bowlers (format-aware: pass the format's overs and
    per-bowler cap; defaults are T20's 20 and 4)."""
    bowlers = [p for p in xi if p.role in _BOWLING_ROLES]
    if len(bowlers) < 5:
        # Too few specialist options to bowl the full quota at the
        # per-bowler cap: top up with the best remaining bowlers by rating.
        rest = sorted(
            (p for p in xi if p not in bowlers), key=lambda p: p.bowl_rating, reverse=True
        )
        bowlers = bowlers + rest[: 5 - len(bowlers)]

    # Front-line bowlers take the overs first; part-timers (batting
    # all-rounders) only fill what is left, each group by rating.
    bowlers = sorted(
        bowlers, key=lambda p: (p.role in _FRONTLINE_ROLES, p.bowl_rating), reverse=True
    )
    if max_per_bowler is None:
        max_per_bowler = max(1, total_overs // 5)  # 4 in T20, 10 in ODI

    plan = {}
    remaining = total_overs
    for b in bowlers:
        overs = min(max_per_bowler, remaining)
        if overs > 0:
            plan[b.player_id] = overs
            remaining -= overs
        if remaining <= 0:
            break

    if remaining > 0:
        for b in bowlers:
            if remaining <= 0:
                break
            extra = min(remaining, max_per_bowler - plan.get(b.player_id, 0))
            if extra > 0:
                plan[b.player_id] = plan.get(b.player_id, 0) + extra
                remaining -= extra

    return plan


def racing_search(
    candidates: list[list[PlayerOption]],
    evaluate_fn,
    initial_sims: int = 1000,
    rounds: int = 4,
    alpha: float = 0.05,
) -> tuple[list[PlayerOption], float, list[list[str]]]:
    """
    Successive halving: evaluate candidates, eliminate bottom half each round,
    doubling simulation budget. Returns best XI, its WP, and tie set.

    evaluate_fn(xi, n_sims) -> float (win probability)
    """
    active = list(range(len(candidates)))
    sims = initial_sims
    scores = {}

    for _rnd in range(rounds):
        if len(active) <= 2:
            break

        for idx in active:
            wp = evaluate_fn(candidates[idx], sims)
            scores[idx] = wp

        active.sort(key=lambda i: scores[i], reverse=True)
        half = max(2, len(active) // 2)
        active = active[:half]
        sims *= 2

    for idx in active:
        scores[idx] = evaluate_fn(candidates[idx], sims)

    best_idx = max(active, key=lambda i: scores[i])
    best_xi = candidates[best_idx]
    best_wp = scores[best_idx]

    sorted_active = sorted(active, key=lambda i: scores[i], reverse=True)
    tie_set = []
    if len(sorted_active) > 1:
        best_score = scores[sorted_active[0]]
        for idx in sorted_active[1:]:
            if abs(scores[idx] - best_score) < alpha:
                tie_set.append([p.player_id for p in candidates[idx]])

    return best_xi, best_wp, tie_set


def compute_swap_matrix(
    xi: list[PlayerOption],
    bench: list[PlayerOption],
    evaluate_fn,
    n_sims: int = 2000,
) -> dict[str, dict[str, float]]:
    """For each bench player, compute delta WP if swapped in for each XI player."""
    base_wp = evaluate_fn(xi, n_sims)
    matrix: dict[str, dict[str, float]] = {}

    for bench_p in bench:
        matrix[bench_p.player_id] = {}
        for i, xi_p in enumerate(xi):
            trial_xi = list(xi)
            trial_xi[i] = bench_p
            trial_wp = evaluate_fn(trial_xi, n_sims)
            matrix[bench_p.player_id][xi_p.player_id] = round(trial_wp - base_wp, 4)

    return matrix


def select_xi(
    squad: list[PlayerOption],
    evaluate_fn=None,
    max_overseas: int = 4,
    total_overs: int = 20,
    max_overs_per_bowler: int | None = None,
    n_candidates: int | None = None,
    swap_matrix: bool = True,
) -> SelectionResult:
    """
    Full selection pipeline: ILP candidates → racing search → batting/bowling plans.

    evaluate_fn(xi: list[PlayerOption], n_sims: int) -> float
    If None, uses a simple rating-sum heuristic.

    n_candidates: how many ILP candidates the racing search compares (default
    params.yaml's optimizer.ilp_n_candidates). swap_matrix=False skips the
    (bench x XI) swap table, which costs more simulations than the search
    itself; the result then has an empty swap_matrix.
    """
    opt_params = PARAMS["optimizer"]

    if evaluate_fn is None:

        def evaluate_fn(xi, n_sims=1000):
            # Normalized average player quality in [0,1] — not a real win
            # probability (there's no opponent to simulate against here),
            # but it's reported to callers as `win_prob`, so it needs to
            # stay in a plausible probability range rather than the old
            # raw bat+bowl sum (unbounded, typically 40-150).
            return sum(_norm_bat(p.bat_rating) + _norm_bowl(p.bowl_rating) for p in xi) / (
                2 * len(xi)
            )

    candidates = generate_candidate_xis(
        squad,
        n_candidates=n_candidates or opt_params["ilp_n_candidates"],
        max_overseas=max_overseas,
    )

    if len(candidates) == 1:
        best_xi = candidates[0]
        best_wp = evaluate_fn(best_xi, 1000)
        tie_set: list[list[str]] = []
    else:
        best_xi, best_wp, tie_set = racing_search(
            candidates,
            evaluate_fn,
            initial_sims=opt_params["racing_initial_sims"],
            rounds=opt_params["racing_rounds"],
            alpha=opt_params["tie_set_alpha"],
        )

    if len(best_xi) != 11:
        raise InfeasibleSelectionError(
            f"Could not build a valid XI from this squad (best effort had {len(best_xi)} players)."
        )

    bench = [p for p in squad if p.player_id not in {x.player_id for x in best_xi}]

    return SelectionResult(
        xi=best_xi,
        win_prob=best_wp,
        batting_order=suggest_batting_order(best_xi),
        bowling_plan=suggest_bowling_plan(best_xi, total_overs, max_overs_per_bowler),
        tie_set=tie_set,
        swap_matrix=compute_swap_matrix(best_xi, bench, evaluate_fn)
        if bench and swap_matrix
        else {},
    )
