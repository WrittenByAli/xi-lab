"""
Vectorized Monte Carlo limited-overs match simulator with Common Random Numbers (CRN).

Every simulation of an innings advances one delivery at a time, all together, as array
operations. What the simulator models:

  - two batters at the crease, who swap ends on odd runs and at the end of each over; the
    innings ends when ten wickets are down, not when all eleven batters are out;
  - each ball's outcome from the batter on strike AND the bowler: both are ratios to the
    league rate, and the ratios multiply (log-linear, "odds ratio" combination). Averaging
    the two probability vectors, as this module used to, halved every player's effect;
  - league rates that depend on the over, the wickets down and, in a chase, the required
    rate (T20 only, `Situation`; other formats use one rate per phase);
  - a bowling plan: no one bowls two overs running, and each over goes to the bowler best
    suited to that phase within his quota (`plan_overs`);
  - the day: conditions shared by both innings and a good or bad day per batting side, so
    totals spread as widely as real ones do.

CRN: the same seed gives the same draws, so two XIs are compared on the same luck.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

OUTCOME_CLASSES = ["dot", "1", "2", "3", "4", "6", "wicket", "wide", "noball"]
OUTCOME_RUNS = np.array([0, 1, 2, 3, 4, 6, 0, 1, 1], dtype=np.int32)
OUTCOME_IS_WICKET = np.array([0, 0, 0, 0, 0, 0, 1, 0, 0], dtype=np.int32)
OUTCOME_IS_LEGAL = np.array([1, 1, 1, 1, 1, 1, 1, 0, 0], dtype=np.int32)

# What a delivery can do: the nine outcomes, with byes and leg-byes, overthrown wides and
# runs hit off no-balls split out, ordered from worst to best for the batting side. The order
# matters: a uniform draw near 1 is a good ball for the batters whoever they are, so the
# "day" is a tilt of the draws and two XIs on the same draws have closely matched luck.
# Splits are from T20 men's matches 2015-2022, rare values merged into their neighbours.
# (outcome class, share of that class, runs, runs the batters ran)
_EVENTS = [
    ("wicket", 1.0, 0, 0),
    ("dot", 0.9405, 0, 0),
    ("dot", 0.0530, 1, 1),
    ("1", 1.0, 1, 1),
    ("wide", 0.957, 1, 0),
    ("noball", 0.279, 1, 0),
    ("2", 1.0, 2, 2),
    ("noball", 0.367, 2, 1),
    ("3", 1.0, 3, 3),
    ("noball", 0.144, 3, 2),
    ("4", 1.0, 4, 0),
    ("dot", 0.0065, 4, 0),
    ("wide", 0.043, 5, 0),
    ("noball", 0.210, 5, 0),
    ("6", 1.0, 6, 0),
]
_EV_CLASS = np.array([OUTCOME_CLASSES.index(e[0]) for e in _EVENTS])
_EV_SHARE = np.array([e[1] for e in _EVENTS])
_EV_RUNS = np.array([e[2] for e in _EVENTS] + [6], dtype=np.int64)
_EV_CROSS = np.array([e[3] % 2 == 1 for e in _EVENTS] + [False])
_EV_WICKET = np.array([e[0] == "wicket" for e in _EVENTS] + [False])
_EV_LEGAL = np.array([e[0] not in ("wide", "noball") for e in _EVENTS] + [True])
_EV_FACED = np.array([e[0] != "wide" for e in _EVENTS] + [True])

# League outcome rates per phase (T20 men's, 2015-2022, both innings): what a card's probabilities are ratios to.
LEAGUE_PROBS = {
    "powerplay": np.array(
        [0.41646, 0.27014, 0.04738, 0.00586, 0.14207, 0.03619, 0.04330, 0.03448, 0.00412]
    ),
    "middle": np.array(
        [0.27978, 0.44190, 0.07191, 0.00333, 0.08073, 0.04354, 0.04780, 0.02762, 0.00339]
    ),
    "death": np.array(
        [0.21690, 0.35945, 0.09994, 0.00413, 0.10711, 0.07220, 0.09101, 0.04100, 0.00826]
    ),
}

# Runs a wicket costs the batting side, by phase (regression of runs still to come on wickets
# down, T20 men's 2015-2022). Used only to judge which bowler suits which over.
_WICKET_COST = {"powerplay": 9.6, "middle": 5.6, "death": 1.5}

# Spread of the day: standard deviations of the tilt shared by both innings, and of each
# batting side's own. Set on 2021-2023: 0.06 makes first-innings totals miss their forecast by
# as much as real ones do (35 runs). A spread per side made win probabilities worse.
DAY_SHARED_SD = 0.06
DAY_SIDE_SD = 0.0

SITUATION_PATH = Path(__file__).with_name("situation_t20.json")


@dataclass
class BattingCard:
    """One batter against a league-average bowler: phase -> (9,) outcome probabilities."""

    player_id: str
    probs_by_phase: dict[str, np.ndarray]


@dataclass
class BowlingCard:
    """One bowler against a league-average batter: phase -> (9,) outcome probabilities."""

    player_id: str
    probs_by_phase: dict[str, np.ndarray]
    max_overs: int = 4
    # Balls he bowls per match, when known: tells a front-line bowler from a part-timer.
    workload: float | None = None


@dataclass
class Situation:
    """League outcome rates relative to the phase average, as multipliers."""

    first: np.ndarray  # (overs, 10 wickets, 9)
    second: np.ndarray  # (overs, 10 wickets, 9)
    chase: np.ndarray  # (3 phases, len(rate_edges) + 1, 9), second innings only
    rate_edges: np.ndarray


@lru_cache(maxsize=1)
def load_situation() -> Situation | None:
    """The fitted T20 league rates (written by ml/models/ball/build_ratings.py)."""
    if not SITUATION_PATH.exists():
        return None
    d = json.loads(SITUATION_PATH.read_text())
    return Situation(
        *(np.asarray(d[k], dtype=float) for k in ("first", "second", "chase", "rate_edges"))
    )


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
    phases: list[tuple[int, int]] = field(default_factory=lambda: [(0, 5), (6, 15), (16, 19)])
    phase_names: list[str] = field(default_factory=lambda: ["powerplay", "middle", "death"])


@dataclass
class SimResult:
    """Result of simulating N innings."""

    scores: np.ndarray  # (N,) final scores
    wickets: np.ndarray  # (N,) final wickets
    balls_faced: np.ndarray  # (N,) legal balls used
    chased: np.ndarray | None  # (N,) bool, None if 1st innings
    # Only with track=True, for checking the engine against real matches:
    batter_balls: np.ndarray | None = None  # (order,) mean balls faced by batting position
    over_outcomes: np.ndarray | None = None  # (overs, 9) mean count of each outcome class


def _get_phase(over: int, phases: list[tuple[int, int]], phase_names: list[str]) -> str:
    for (lo, hi), name in zip(phases, phase_names, strict=False):
        if lo <= over <= hi:
            return name
    return phase_names[-1]


def _phase_bucket(over: int, phases: list[tuple[int, int]]) -> str:
    """The league phase an over falls in: first phase, last phase, or in between."""
    if over <= phases[0][1]:
        return "powerplay"
    return "death" if over >= phases[-1][0] else "middle"


def _ratio(card, phase_name: str, bucket: str) -> np.ndarray:
    """A card's outcome probabilities as multiples of the league's."""
    league = LEAGUE_PROBS[bucket]
    probs = card.probs_by_phase.get(phase_name, card.probs_by_phase.get("middle", league))
    return np.maximum(np.asarray(probs, dtype=float), 1e-8) / league


def bowling_value(card: BowlingCard, phase_name: str, bucket: str | None = None) -> float:
    """Runs a bowler saves per ball against average batters, counting wickets, compared with
    the league average in that phase."""
    b = bucket or (phase_name if phase_name in LEAGUE_PROBS else "middle")
    league = LEAGUE_PROBS[b]
    p = card.probs_by_phase.get(phase_name, card.probs_by_phase.get("middle", league))
    cost = OUTCOME_RUNS - _WICKET_COST[b] * OUTCOME_IS_WICKET
    return float(np.dot(league - np.asarray(p, dtype=float), cost))


def plan_overs(
    attack: list[BowlingCard],
    total_overs: int,
    phases: list[tuple[int, int]],
    phase_names: list[str],
) -> list[int]:
    """Which bowler bowls each over.

    Overs are shared out up to each bowler's quota, best bowlers first, then moved between
    bowlers wherever that saves runs, never giving anyone two overs running.
    """
    n = len(attack)
    names = [_get_phase(o, phases, phase_names) for o in range(total_overs)]
    buckets = [_phase_bucket(o, phases) for o in range(total_overs)]
    value = {
        (nm, bk): [bowling_value(c, nm, bk) for c in attack]
        for nm, bk in set(zip(names, buckets, strict=True))
    }
    worth = [value[k] for k in zip(names, buckets, strict=True)]
    overall = [sum(w[i] for w in worth) for i in range(n)]

    quota, left = [0] * n, total_overs
    for i in sorted(range(n), key=lambda i: (-overall[i], i)):
        quota[i] = min(attack[i].max_overs, left)
        left -= quota[i]
    if left:  # too few bowlers for the overs: share the rest out rather than fail
        for k in range(left):
            quota[k % n] += 1

    plan: list[int] = []
    for _ in range(total_overs):
        ok = [i for i in range(n) if quota[i] and (not plan or i != plan[-1])]
        i = max(ok or [i for i in range(n) if quota[i]], key=lambda i: (quota[i], -i))
        plan.append(i)
        quota[i] -= 1

    def clash(o: int) -> bool:
        return (o > 0 and plan[o] == plan[o - 1]) or (
            o + 1 < total_overs and plan[o] == plan[o + 1]
        )

    improved = True
    while improved:
        improved = False
        for a in range(total_overs):
            for b in range(a + 1, total_overs):
                i, j = plan[a], plan[b]
                if i == j or worth[a][j] + worth[b][i] <= worth[a][i] + worth[b][j] + 1e-12:
                    continue
                plan[a], plan[b] = j, i
                if clash(a) or clash(b):
                    plan[a], plan[b] = i, j
                else:
                    improved = True
    return plan


def draw_days(n_sims: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Per-simulation day effects for the first and second innings of a match."""
    z = np.random.default_rng([seed, 7919]).standard_normal((3, n_sims))
    shared = DAY_SHARED_SD * z[0]
    return shared + DAY_SIDE_SD * z[1], shared + DAY_SIDE_SD * z[2]


def _by_class(events: np.ndarray) -> np.ndarray:
    out = np.zeros((len(events), 9))
    np.add.at(out.T, _EV_CLASS, events.T[: len(_EVENTS)])
    return out


def _event_table(ctx: MatchContext, chasing: bool) -> tuple[np.ndarray, np.ndarray | None]:
    """Cumulative event probabilities for every state a ball can be bowled in, flattened:
    over, batter on strike, wickets down (and required-rate band in a T20 chase), 16 entries
    each. Also returns the edges of the required-rate bands, or None."""
    overs, order = ctx.total_overs, ctx.batting_order
    names = [_get_phase(o, ctx.phases, ctx.phase_names) for o in range(overs)]
    buckets = [_phase_bucket(o, ctx.phases) for o in range(overs)]
    keys = list(zip(names, buckets, strict=True))
    plan = plan_overs(ctx.bowling_attack, overs, ctx.phases, ctx.phase_names)

    batting = {k: np.stack([_ratio(b, *k) for b in order]) for k in set(keys)}
    player = np.stack(
        [
            LEAGUE_PROBS[k[1]] * batting[k] * _ratio(ctx.bowling_attack[i], *k)
            for k, i in zip(keys, plan, strict=True)
        ]
    )  # (overs, batters, 9)

    situation = load_situation() if overs == 20 else None
    edges = None
    if situation is None:
        p = np.broadcast_to(player[:, :, None], (*player.shape[:2], 10, 9))
    else:
        p = player[:, :, None] * (situation.second if chasing else situation.first)[:, None]
        if chasing:
            edges = situation.rate_edges
            band = situation.chase[[tuple(LEAGUE_PROBS).index(b) for b in buckets]]
            p = p[:, :, :, None] * band[:, None, None]
    events = p.reshape(-1, 9)[:, _EV_CLASS] * _EV_SHARE
    cum = np.ones((len(events), 16))
    np.cumsum(events, axis=1, out=cum[:, :15])
    cum[:, :15] /= cum[:, 14:15].copy()
    cum[:, 14:] = 2.0  # past any draw: rounding can never select the padding entry
    return cum.ravel(), edges


def simulate_innings(
    ctx: MatchContext,
    n_sims: int = 10000,
    rng: np.random.Generator | None = None,
    day: np.ndarray | None = None,
    track: bool = False,
) -> SimResult:
    """Simulate n_sims innings. `day` is each simulation's scoring conditions (see
    `draw_days`); None means an average day."""
    if rng is None:
        rng = np.random.default_rng()

    overs, order = ctx.total_overs, ctx.batting_order
    n_bat = len(order)
    max_legal = overs * 6
    max_wickets = min(10, max(n_bat - 1, 1))
    chasing = ctx.target is not None
    target = 0 if ctx.target is None else ctx.target

    table, edges = _event_table(ctx, chasing)
    n_rate = 1 if edges is None else len(edges) + 1

    max_deliveries = max_legal + 40  # buffer for extras
    uniforms = rng.random((max_deliveries, n_sims))
    if day is not None:
        uniforms **= np.exp(-day)

    scores = np.zeros(n_sims, dtype=np.int64)
    wickets = np.zeros(n_sims, dtype=np.int64)
    legal_balls = np.zeros(n_sims, dtype=np.int64)
    striker = np.zeros(n_sims, dtype=np.int64)
    partner = np.full(n_sims, min(1, n_bat - 1), dtype=np.int64)
    active = np.ones(n_sims, dtype=bool)
    chased = np.zeros(n_sims, dtype=bool) if chasing else None
    faced = np.zeros(n_bat) if track else None
    seen = np.zeros(overs * 16) if track else None

    for u in uniforms:
        if not active.any():
            break
        acted = active  # sims that take this ball; never changed in place below

        over = np.minimum(legal_balls // 6, overs - 1)
        row = (over * n_bat + striker) * 10 + np.minimum(wickets, 9)
        if edges is not None:
            need = (target - scores) * 6.0 / np.maximum(max_legal - legal_balls, 1)
            row = row * n_rate + np.searchsorted(edges, need)

        # Binary search of each sim's 16-entry cumulative row: 4 look-ups instead of
        # fetching the whole row, which is most of the cost at 10,000 simulations.
        base = row * 16
        event = np.zeros(n_sims, dtype=np.int64)
        for step in (8, 4, 2, 1):
            event += step * (table.take(base + event + step - 1) <= u)

        out = acted & _EV_WICKET.take(event)
        legal = acted & _EV_LEGAL.take(event)
        if faced is not None and seen is not None:
            faced += np.bincount(striker[acted & _EV_FACED.take(event)], minlength=n_bat)
            seen += np.bincount((over * 16 + event)[acted], minlength=overs * 16)

        scores += _EV_RUNS.take(event) * acted
        wickets += out
        legal_balls += legal

        # The next man in takes strike: he is batter number wickets + 1, counting from 0.
        striker = np.where(out, np.minimum(wickets + 1, n_bat - 1), striker)
        # Ends swap when the batters cross an odd number of times, and at the end of an over.
        swap = acted & (_EV_CROSS.take(event) ^ (legal & (legal_balls % 6 == 0)))
        striker, partner = np.where(swap, partner, striker), np.where(swap, striker, partner)

        active = acted & (wickets < max_wickets) & (legal_balls < max_legal)
        if chased is not None:
            reached = acted & (scores >= target)
            chased |= reached
            active &= ~reached

    return SimResult(
        scores=scores,
        wickets=wickets,
        balls_faced=legal_balls,
        chased=chased,
        batter_balls=None if faced is None else faced / n_sims,
        over_outcomes=None if seen is None else _by_class(seen.reshape(overs, 16)) / n_sims,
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

    day1, day2 = draw_days(n_sims, crn_seed)

    inn1 = simulate_innings(team1_ctx, n_sims=n_sims, rng=rng, day=day1)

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
    inn2 = simulate_innings(ctx2, n_sims=n_sims, rng=rng2, day=day2)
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
