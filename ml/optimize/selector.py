"""
XI selection: a team-level objective in runs, then a simulator check.

Given a squad (up to 30 players), the objective of an XI is

    batting   net runs per ball x balls a batter in that position usually faces
    bowling   net runs per ball x the 20 overs, given to the genuine bowlers
    trust     a small bonus for the players the team has been picking

Every rate comes from ml/optimize/player_value.py, already shrunk by sample size, so
a part-timer's few good overs count for little. A player is a genuine bowling option
because he bowls in real matches, not because of a role label.

Composition: 11 players, a keeper when the squad has one, at least 5 front-line
bowlers (2+ overs a match), at least 6 recognised batters, at most `max_overseas`
overseas. A squad that cannot meet a rule gets as close to it as it can.

With an opponent, single bench swaps are then tried in the simulator against that
opponent, and kept only when a second, independent set of simulations agrees.

A spin- or seam-friendly pitch adds what it is worth, in runs, to each bowler it suits.
That decides the starting XI and which swaps are tried. The simulator plays on the same
pitch, so the swaps themselves are judged without it.
"""

from __future__ import annotations

import heapq
import time
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path

import numpy as np
import yaml

from ml.optimize.player_value import value_params
from ml.simulate.pitch import runs_saved

ROOT = Path(__file__).resolve().parents[2]
PARAMS = yaml.safe_load((ROOT / "params.yaml").read_text())


# Ratings on a 0-1 scale, for players this server has no history for and for the
# "rating_score" shown when there is no opponent. bat_rating runs about 25-100.
def _norm_bat(raw: float) -> float:
    return float(np.clip((raw - 25) / 75, 0, 1))


# bowl_rating is -(shrunk economy + shrunk strike rate)/2: less negative is better, and
# among active players the 5th-95th percentile is -18.5 to -11.7 (men). An unrated
# player's -50 maps to 0.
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
    # From ml/optimize/player_value.py; None falls back to the role and ratings.
    bat_value: float | None = None  # net runs per ball faced
    bowl_value: float | None = None  # net runs per ball bowled
    bat_pos: float | None = None  # usual batting position
    overs: float | None = None  # overs per match, over matches played
    trust: float | None = None  # share of the team's recent matches played, 0-1


@dataclass
class SelectionResult:
    """Output of the selection optimizer."""

    xi: list[PlayerOption]
    win_prob: float
    batting_order: list[str]
    bowling_plan: dict[str, int]  # player_id -> overs
    tie_set: list[list[str]]  # near-equal alternative XIs
    swap_matrix: dict[str, dict[str, float]]  # in -> {out -> delta_wp}
    # (bench player, the XI player who would make way), closest to selection first
    near_misses: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class SwapValue:
    """What the optimiser counts for a swap beside the simulation, as win chance."""

    record: float  # the players' batting and bowling records
    selection: float  # how often the team has been picking them
    short_of: str | None = None  # a composition rule it breaks, as in "4 batters, not 6"


class InfeasibleSelectionError(ValueError):
    """No valid XI exists for this squad under the requested constraints."""


_OPT = PARAMS["optimizer"]
_MIN_BOWLERS = 5
_MIN_FRONTLINE = int(_OPT["min_frontline_bowlers"])
_MIN_BATTERS = int(_OPT["min_batters"])
_TRUST_RUNS = float(_OPT["trust_runs"])
_WIN_PER_RUN = float(_OPT["win_per_run"])
_MIN_GAIN = float(_OPT["min_gain"])
# Alternatives this close to the XI (win chance) are listed as near-equal.
_CLOSE = 0.01

# What a role implies when there is no line-up history: (batting position, overs per
# T20 match).
_ROLE_USAGE = {
    "pure_bat": (3.5, 0.0),
    "keeper_bat": (4.5, 0.0),
    "bat_allrounder": (5.5, 1.4),
    "bowl_allrounder": (7.5, 3.0),
    "pure_bowl": (10.0, 3.6),
}
_ROLE_DEFAULT = (6.0, 0.0)
# Overs per T20 match, on average, that make a player a bowling option / front-line.
_OPTION_OVERS = 1.0
_FRONTLINE_OVERS = 2.0
_LAST_BATTER_POS = 7.0
# (overs per match at least, share of the per-bowler cap he can be asked to bowl)
_QUOTA = ((3.0, 1.0), (2.0, 0.75), (1.0, 0.5), (0.5, 0.25))
# How much an over of usual workload counts against net runs per ball when overs are
# handed out: captains give them to their regular bowlers.
_WORKLOAD_WEIGHT = 0.1
# Balls faced per innings by batting position (0 when not needed), T20 men up to 2023.
_SLOT_BALLS = np.array(value_params("male")["balls_by_position"])
# An over nobody in the XI normally bowls costs this much more per ball.
_FILL_IN_VALUE = -1.5


def _bat_pos(p: PlayerOption) -> float:
    if p.bat_pos is not None:
        return p.bat_pos
    return _ROLE_USAGE.get(p.role, _ROLE_DEFAULT)[0]


def _overs(p: PlayerOption, total_overs: int = 20) -> float:
    """Overs per match on the T20 scale."""
    if p.overs is not None:
        return p.overs * 20 / total_overs
    return _ROLE_USAGE.get(p.role, _ROLE_DEFAULT)[1]


def _bat_value(p: PlayerOption) -> float:
    return p.bat_value if p.bat_value is not None else 0.75 + 0.3 * _norm_bat(p.bat_rating)


def _bowl_value(p: PlayerOption) -> float:
    return p.bowl_value if p.bowl_value is not None else -1.15 + 0.3 * _norm_bowl(p.bowl_rating)


def _on_pitch(squad: list[PlayerOption], pitch_condition: str | None) -> list[PlayerOption]:
    """The squad with each bowler's value on this pitch. Presets that suit every bowler
    alike change no one's place, so only the two that favour a bowling type count."""
    if pitch_condition not in ("spin_friendly", "seam_friendly"):
        return squad
    wicket = value_params("male")["wicket_runs"]
    return [
        replace(p, bowl_value=_bowl_value(p) + runs_saved(pitch_condition, p.bowl_type, wicket))
        for p in squad
    ]


def _bowler_cap(total_overs: int, max_per_bowler: int | None) -> int:
    """Overs one bowler may bowl: the format's limit, and never more than a quarter of
    the innings (Tests have no limit, but no one bowls all day)."""
    return max(1, min(max_per_bowler or total_overs // 5, -(-total_overs // 4)))


def _quota(p: PlayerOption, total_overs: int, cap: int) -> int:
    """The most overs this player can sensibly be asked to bowl."""
    usual = _overs(p, total_overs)
    share = next((s for lo, s in _QUOTA if usual >= lo), 0.0)
    return int(np.ceil(share * cap))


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


class _Objective:
    """The value of many XIs at once. An XI is a sorted row of positions in
    `self.players`, which is in batting order."""

    def __init__(self, squad, max_overseas, total_overs=20, cap=None, trust_runs=None):
        self.players = sorted(squad, key=_batting_key)
        ps = self.players
        self.total_overs = total_overs
        self.max_overseas = max_overseas
        cap = _bowler_cap(total_overs, cap)
        self.slot_balls = _SLOT_BALLS * total_overs / 20
        self.bat = np.array([_bat_value(p) for p in ps])
        self.bonus = np.array([p.trust or 0.0 for p in ps]) * (
            _TRUST_RUNS if trust_runs is None else trust_runs
        )
        # Bowlers in the order they are given overs.
        self.bowl_order = np.array(sorted(range(len(ps)), key=lambda i: _bowling_key(ps[i])))
        self.bowl_rank = np.argsort(self.bowl_order)
        self.bowl = np.array([_bowl_value(p) for p in ps])
        self.quota = np.array([_quota(p, total_overs, cap) for p in ps])
        # (flag per player, how many the XI needs): relaxed to what the squad has.
        overs = np.array([_overs(p, total_overs) for p in ps])
        rules = (
            ("wicketkeepers", np.array([p.is_keeper for p in ps]), 1),
            # When the squad is short of the next.
            ("bowlers", overs >= _OPTION_OVERS, _MIN_BOWLERS),
            ("front-line bowlers", overs >= _FRONTLINE_OVERS, _MIN_FRONTLINE),
            ("batters", np.array([_bat_pos(p) for p in ps]) <= _LAST_BATTER_POS, _MIN_BATTERS),
        )
        self.rules = [(name, flag, min(need, int(flag.sum()))) for name, flag, need in rules]
        self.overseas = np.array([p.is_overseas for p in ps])

    def record(self, xis: np.ndarray) -> np.ndarray:
        """Batting and bowling runs, for XIs with their players in ascending order."""
        value = self.bat[xis] @ self.slot_balls
        by_rank = self.bowl_order[np.sort(self.bowl_rank[xis], axis=1)]
        done = np.cumsum(self.quota[by_rank], axis=1)
        before = done - self.quota[by_rank]
        overs = np.clip(self.total_overs - before, 0, self.quota[by_rank])
        value += 6 * (overs * self.bowl[by_rank]).sum(axis=1)
        return value + 6 * _FILL_IN_VALUE * np.maximum(self.total_overs - done[:, -1], 0)

    def __call__(self, xis: np.ndarray) -> np.ndarray:
        xis = np.sort(xis, axis=1)
        value = self.record(xis) + self.bonus[xis].sum(axis=1)
        for _, flag, need in self.rules:
            value -= 1e3 * np.maximum(need - flag[xis].sum(axis=1), 0)
        value -= 1e6 * np.maximum(self.overseas[xis].sum(axis=1) - self.max_overseas, 0)
        return value

    def swaps(self, xi: np.ndarray, k: int = 1) -> np.ndarray:
        """Every XI that differs from `xi` in exactly k players."""
        bench = np.setdiff1d(np.arange(len(self.players)), xi)
        outs = list(combinations(range(11), k))
        ins = list(combinations(bench, k))
        rows = np.tile(xi, (len(outs) * len(ins), 1))
        r = np.arange(len(rows))
        for j in range(k):
            rows[r, np.repeat([o[j] for o in outs], len(ins))] = np.tile(
                [i[j] for i in ins], len(outs)
            )
        return rows

    def climb(self, xi: np.ndarray) -> tuple[np.ndarray, float]:
        """Best single swap until none helps, then best double swap, and repeat."""
        best = float(self(xi[None])[0])
        k = 1
        while k <= min(2, len(self.players) - 11):
            rows = self.swaps(xi, k)
            v = self(rows)
            i = int(v.argmax())
            if v[i] > best + 1e-9:
                xi, best, k = rows[i], float(v[i]), 1
            else:
                k += 1
        return np.sort(xi), best


def generate_candidate_xis(
    squad: list[PlayerOption],
    n_candidates: int = 30,
    max_overseas: int = 4,
    total_overs: int = 20,
    max_per_bowler: int | None = None,
) -> list[list[PlayerOption]]:
    """The best XI by the objective, then the next best reachable by swaps, best
    first and all distinct, each in batting order.

    Exact enumeration is impossible for the squads used here (30 choose 11 is 55
    million). Climbing by single and double swaps from several starts finds the same
    XI as enumeration on squads small enough to check (tests/unit/test_selector.py).
    """
    _check_squad(squad, max_overseas)
    obj = _Objective(squad, max_overseas, total_overs, max_per_bowler)
    n = len(squad)
    rng = np.random.default_rng(42)
    starts = [np.argsort(-obj.bat)[:11], np.argsort(-obj.bowl)[:11], np.argsort(-obj.bonus)[:11]]
    starts += [rng.permutation(n)[:11] for _ in range(3)]
    best, _ = max((obj.climb(s) for s in starts), key=lambda t: t[1])

    # Best-first walk over single swaps.
    seen = {tuple(best)}
    heap = [(-float(obj(best[None])[0]), tuple(best))]
    found: list[tuple] = []
    while heap and len(found) < n_candidates:
        _, xi = heapq.heappop(heap)
        found.append(xi)
        if len(found) == n_candidates or n == 11:
            break
        rows = np.sort(obj.swaps(np.array(xi)), axis=1)
        v = obj(rows)
        for i in np.argsort(-v, kind="stable")[:n_candidates]:
            key = tuple(rows[i])
            if key not in seen and v[i] > -1e5:
                seen.add(key)
                heapq.heappush(heap, (-float(v[i]), key))
    return [[obj.players[i] for i in xi] for xi in found]


def _batting_key(p: PlayerOption) -> tuple:
    return (_bat_pos(p), -_bat_value(p), p.player_id)


def _bowling_key(p: PlayerOption) -> tuple:
    return (-_bowl_value(p) - _WORKLOAD_WEIGHT * _overs(p), p.player_id)


def suggest_batting_order(xi: list[PlayerOption]) -> list[str]:
    """Players in the positions they usually bat; better batter first on a tie."""
    return [p.player_id for p in sorted(xi, key=_batting_key)]


def swap_in(xi: list[PlayerOption], player_out: str, newcomer: PlayerOption) -> list[PlayerOption]:
    """An XI in batting order with one player swapped. The newcomer bats where he usually
    does, as in every XI the optimiser weighs; the others stay in their order."""
    rest = [p for p in xi if p.player_id != player_out]
    place = sum(_batting_key(p) < _batting_key(newcomer) for p in rest)
    return [*rest[:place], newcomer, *rest[place:]]


def swap_value(
    squad: list[PlayerOption],
    xi: list[str],
    player_out: str,
    player_in: str,
    total_overs: int = 20,
    max_overs_per_bowler: int | None = None,
) -> SwapValue:
    """Why the optimiser may not make a swap that the simulator likes, or the reverse.

    Its score for an XI is the simulated win chance plus the objective's runs at
    `win_per_run`. This is the second part of the change, split in two.
    """
    objective = _Objective(squad, 11, total_overs, max_overs_per_bowler)
    index = {p.player_id: i for i, p in enumerate(objective.players)}
    now = np.sort([index[i] for i in xi])
    then = np.sort([index[player_in if i == player_out else i] for i in xi])
    short_of = next(
        (
            f"{int(flag[then].sum())} {name}, not {need}"
            for name, flag, need in objective.rules
            if flag[then].sum() < min(need, flag[now].sum())
        ),
        None,
    )
    before, after = objective.record(np.array([now, then]))
    bonus = objective.bonus
    return SwapValue(
        record=_WIN_PER_RUN * float(after - before),
        selection=_WIN_PER_RUN * float(bonus[then].sum() - bonus[now].sum()),
        short_of=short_of,
    )


def suggest_bowling_plan(
    xi: list[PlayerOption],
    total_overs: int = 20,
    max_per_bowler: int | None = None,
    attack: list[str] | None = None,
) -> dict[str, int]:
    """Overs per bowler. Genuine bowlers bowl up to the overs they usually bowl, best
    first; anyone else bowls only when those overs run out.

    `attack` (player ids, best first) is the attack the simulator bowled with. Those
    bowlers then bowl their full quota, as they did in the simulated matches, so the plan
    shown is the one behind the win chance."""
    cap = _bowler_cap(total_overs, max_per_bowler)  # 4 in T20, 10 in ODI
    order = sorted(xi, key=_bowling_key)
    plan: dict[str, int] = {}
    left = total_overs
    by_id = {p.player_id: p for p in xi}
    spells = [(p, _quota(p, total_overs, cap)) for p in order]
    if attack is not None:
        spells = [(by_id[i], cap) for i in attack]
    for p, quota in spells:
        overs = min(quota, left)
        if overs > 0:
            plan[p.player_id] = overs
            left -= overs
    if left > 0:  # not enough genuine overs: whoever bowls most goes past his usual
        for p in sorted(xi, key=lambda p: (-_overs(p, total_overs), *_bowling_key(p))):
            extra = min(cap - plan.get(p.player_id, 0), left)
            if extra > 0:
                plan[p.player_id] = plan.get(p.player_id, 0) + extra
                left -= extra
    return plan


def refine_by_simulation(
    start: list[PlayerOption],
    evaluate_fn,
    objective: _Objective,
    n_trials: int = 30,
    likely: _Objective | None = None,
) -> tuple[list[PlayerOption], list[list[PlayerOption]], list[tuple[str, str]]]:
    """Improve `start` one bench swap at a time against a simulated opponent.

    Each step simulates the `n_trials` swaps that `likely` (the objective on this pitch;
    default the objective itself) likes best, at most two per incoming player, so the bench
    gets a hearing. They meet the same draws as the current XI, and are scored by

        win chance + win_per_run x objective

    The simulator knows the opponent and the pitch; the objective carries what it does
    not, such as whom the selectors trust. The best of many noisy estimates is
    flattered by its luck, so the winner must win again, by `min_gain`, on fresh draws
    (evaluate_fn.final) before the swap is made. Steps stop when it does not, or after
    `search_seconds` on a slow host.

    Returns the XI, the close alternatives met in the last step, and for each bench player
    whom the rules let in, the XI player to make way, closest to selection first: those
    simulated in the last step, then the rest as `likely` ranks them.
    """
    confirm = getattr(evaluate_fn, "final", evaluate_fn)
    likely = likely or objective
    index = {p.player_id: i for i, p in enumerate(objective.players)}

    def row(xi) -> np.ndarray:
        return np.sort([index[p.player_id] for p in xi])

    def players(r) -> list[PlayerOption]:
        return [objective.players[i] for i in r]

    def change(r, xi) -> tuple[str, str]:
        """The player a swap brings in, and the one who makes way."""
        incoming, outgoing = players([np.setdiff1d(r, xi)[0], np.setdiff1d(xi, r)[0]])
        return incoming.player_id, outgoing.player_id

    def score(rows, sim, n) -> np.ndarray:
        wp = np.array([sim(players(r), n) for r in rows])
        return wp + _WIN_PER_RUN * objective(np.array(rows))

    xi, close = row(start), []
    missed: dict[str, str] = {}
    stop_at = time.monotonic() + float(_OPT["search_seconds"])
    for _ in range(int(_OPT["max_swaps"])):
        if time.monotonic() > stop_at:
            break
        swaps = objective.swaps(xi)
        value = likely(swaps)
        here = float(likely(xi[None])[0])
        trials: list = []
        used = dict.fromkeys(range(len(index)), 0)
        for i in np.argsort(-value, kind="stable"):
            if len(trials) == n_trials or value[i] < here - 100:  # breaks a composition rule
                break
            incoming = int(np.setdiff1d(swaps[i], xi)[0])
            if used[incoming] < 2:
                used[incoming] += 1
                trials.append(np.sort(swaps[i]))
        if not trials:
            break
        total = score([xi, *trials], evaluate_fn, _OPT["search_sims"])
        order = np.argsort(-total[1:], kind="stable")
        close = [players(trials[i]) for i in order if total[1 + i] > total[0] - _CLOSE][:5]
        missed = {}
        for i in order:
            missed.setdefault(*change(trials[i], xi))
        best = trials[order[0]]
        if total[1 + order[0]] <= total[0] + _MIN_GAIN:
            break
        old, new = score([xi, best], confirm, _OPT["confirm_sims"])
        if new <= old + _MIN_GAIN:
            break
        xi = best
        close, missed = [], {}
    swaps = objective.swaps(xi)
    value = likely(swaps)
    allowed = value > float(likely(xi[None])[0]) - 100  # the others break a composition rule
    for i in np.argsort(-value, kind="stable"):
        if allowed[i]:
            missed.setdefault(*change(swaps[i], xi))
    return players(xi), close, list(missed.items())


def compute_swap_matrix(
    xi: list[PlayerOption],
    bench: list[PlayerOption],
    evaluate_fn,
    n_sims: int = 400,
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
    pitch_condition: str | None = None,
) -> SelectionResult:
    """
    The best XI by the objective, improved against the opponent when there is one.

    evaluate_fn(xi: list[PlayerOption], n_sims: int) -> float, the chance of beating
    the opponent. None means no opponent: win_prob is then a 0-1 rating score. It may
    carry `final` (the same on fresh draws) and `attack` (the bowlers it bowled with).

    n_candidates: how many swaps each search step simulates (default params.yaml's
    optimizer.n_trials). swap_matrix=False skips the (bench x XI) swap table, which
    costs more simulations than the search itself; the result then has an empty
    swap_matrix.

    pitch_condition: the preset evaluate_fn simulates (ml/simulate/pitch.py).
    """
    _check_squad(squad, max_overseas)
    n_trials = n_candidates or int(_OPT["n_trials"])
    objective = _Objective(squad, max_overseas, total_overs, max_overs_per_bowler)
    suited = _on_pitch(squad, pitch_condition)
    likely = _Objective(suited, max_overseas, total_overs, max_overs_per_bowler)
    candidates = generate_candidate_xis(
        suited, 1 if evaluate_fn else 4, max_overseas, total_overs, max_overs_per_bowler
    )
    missed: list[tuple[str, str]] = []
    if evaluate_fn is None:

        def evaluate_fn(xi, n_sims=1000):
            # Average normalised rating: there is no opponent to simulate, and callers
            # report this as `win_prob` of kind "rating_score".
            return sum(_norm_bat(p.bat_rating) + _norm_bowl(p.bowl_rating) for p in xi) / (
                2 * len(xi)
            )

        best_xi, close = candidates[0], candidates[1:]
    else:
        best_xi, close, missed = refine_by_simulation(
            candidates[0], evaluate_fn, objective, n_trials, likely
        )

    attack = getattr(evaluate_fn, "attack", None)
    chosen = {p.player_id for p in best_xi}
    bench = [p for p in squad if p.player_id not in chosen]
    return SelectionResult(
        xi=best_xi,
        win_prob=evaluate_fn(best_xi, _OPT["search_sims"]),
        batting_order=suggest_batting_order(best_xi),
        bowling_plan=suggest_bowling_plan(
            best_xi, total_overs, max_overs_per_bowler, attack(best_xi) if attack else None
        ),
        tie_set=[[p.player_id for p in xi] for xi in close],
        swap_matrix=compute_swap_matrix(best_xi, bench, evaluate_fn)
        if bench and swap_matrix
        else {},
        near_misses=missed,
    )
