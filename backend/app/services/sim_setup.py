"""Shared setup for the simulation endpoints: card context, sides, opponent
evaluation. Used by /simulate, /compare, /recommend and ml/optimize/publish.py
so the four stop drifting apart (they were hand-copied before)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from backend.app.services import artifacts
from backend.app.services.match_sim import Side, simulate_fixture, toss_to_team1_bats_first
from backend.app.services.selection import (
    UNRATED_BAT,
    UNRATED_BOWL,
    enrich_with_snapshot,
    format_config,
    side_average,
)
from ml.optimize.selector import suggest_batting_order
from ml.simulate.cards import CardContext, build_cards
from ml.simulate.engine import bowling_value

BOWLING_ROLES = ("pure_bowl", "bowl_allrounder", "bat_allrounder")

# Racing search calls evaluate_fn ~30 + 15 + 8 + 4 + 2 times and the swap
# matrix (squad - 11) x 11 more, so the per-call budget is capped. The
# simulator is vectorized over simulations, so per-call cost is dominated by
# the ~150-delivery Python loop, not by n_sims: 400 sims cost little more
# than 25 (measured; experiment in docs/API.md), while 25 sims has a standard error of
# ~0.10 on a win probability, which made candidate rankings mostly noise.
OPPONENT_EVAL_SIM_CAP = 400


def require_simulation(fmt: str, gender: str) -> None:
    """Raise ArtifactUnavailableError (-> 503) unless a trained match model exists
    for (fmt, gender). Without one, ml.simulate.cards silently falls back to
    a hand-tuned rating heuristic; serving those numbers as model win
    probabilities would be misleading, so the API refuses instead."""
    artifacts.ball_model(fmt, gender)


def card_context(fmt: str, gender: str, venue: str | None, toss: str | None, pitch: str):
    cfg = format_config(fmt)
    return CardContext(
        fmt=fmt,
        gender=gender,
        phase_names=cfg["phase_names"],
        venue_id=venue or "unknown",
        toss_bat_first=(toss == "bat"),
        pitch_condition=pitch,
        max_overs_per_bowler=cfg["max_bowler_overs"],
    )


def pick_attack(bowl_cards: list, players: Sequence) -> list:
    """The five bowlers a captain would use, best first.

    Bowlers are ranked by the runs they save per ball on their cards (wickets counted, so the
    pitch preset matters), plus a credit for how much they usually bowl: a part-timer's few
    overs were chosen to suit him, and say little about bowling four. Players whose role does
    not bowl come last. The order the XI is listed in has no effect; it used to decide, so
    batting all-rounders listed first kept front-line bowlers off."""
    credit = 0.25  # runs per ball, for someone who bowls his full four overs every match

    def rank(i: int) -> tuple:
        card, player = bowl_cards[i], players[i]
        runs = sum(w * bowling_value(card, p) for p, w in _phase_weights(card).items())
        if card.workload is None:
            usual = _ROLE_WORKLOAD.get(_role(player), 0.0)
        else:
            usual = min(card.workload, 20.0) / 20.0
        return (
            _role(player) not in BOWLING_ROLES,
            -(runs + credit * usual),
            -_bowl_rating(player),
            card.player_id,
        )

    return [bowl_cards[i] for i in sorted(range(len(players)), key=rank)[:5]]


# Share of a full spell each role usually bowls, when there is no record to go by.
_ROLE_WORKLOAD = {"pure_bowl": 0.9, "bowl_allrounder": 0.75, "bat_allrounder": 0.35}


def _phase_weights(card) -> dict[str, float]:
    names = list(card.probs_by_phase)
    if names == ["powerplay", "middle", "death"]:
        return dict(zip(names, (0.3, 0.5, 0.2), strict=True))
    return {n: 1 / len(names) for n in names}


def _role(p) -> str:
    return str(p.get("role") if isinstance(p, dict) else p.role)


def _bowl_rating(p) -> float:
    return float(p.get("bowl_rating", UNRATED_BOWL) if isinstance(p, dict) else p.bowl_rating)


def build_side(players: Sequence, rows: list[dict], opp_avg: dict, ctx) -> Side:
    cards = [build_cards(row, opp_avg, ctx) for row in rows]
    return Side(batting=[c[0] for c in cards], bowling=pick_attack([c[1] for c in cards], players))


def sim_kwargs(fmt: str) -> dict:
    cfg = format_config(fmt)
    return {"total_overs": cfg["overs"], "phases": cfg["phases"], "phase_names": cfg["phase_names"]}


def unrated_warning(players: Sequence) -> str | None:
    """Warn when players carry the 'no rating' placeholder (bat 0.5 /
    bowl -50): the optimiser then treats them as the weakest option."""
    names = [
        str(p.name if not isinstance(p, dict) else p.get("name", p.get("player_id")))
        for p in players
        if _rating_pair(p) == (UNRATED_BAT, UNRATED_BOWL)
    ]
    if not names:
        return None
    shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    return (
        f"{len(names)} player(s) have no model rating ({shown}); they are treated as the "
        "weakest batting and bowling option."
    )


def _rating_pair(p) -> tuple[float, float]:
    if isinstance(p, dict):
        return (float(p.get("bat_rating", UNRATED_BAT)), float(p.get("bowl_rating", UNRATED_BOWL)))
    return (float(p.bat_rating), float(p.bowl_rating))


def build_opponent_evaluate_fn(
    *,
    fmt: str,
    gender: str,
    opponent_players: list[dict],
    squad_rows: list[dict],
    venue: str | None,
    toss_decision: str | None,
    pitch_condition: str,
    sim_cap: int = OPPONENT_EVAL_SIM_CAP,
    seed: int = 0,
) -> Callable:
    """evaluate_fn(xi, n_sims) -> expected points (win + 0.5 * tie) for a
    candidate XI against the opponent's XI.

    Every squad player's cards are built once (LightGBM inference is not
    free); candidates are subsets of that pool. All candidates share `seed`
    (common random numbers), so differences between them are not swamped by
    independent sampling noise. The candidate's own bowling now matters: the
    engine's simulate_match ignored it (see services/match_sim.py).
    """
    ctx = card_context(fmt, gender, venue, toss_decision, pitch_condition)
    opp_rows = [
        enrich_with_snapshot(
            {
                "player_id": p["player_id"],
                "bat_hand": p.get("bat_hand", "R"),
                "bowl_type": p.get("bowl_type", "none"),
                "bat_rating": p.get("bat_rating", UNRATED_BAT),
                "bowl_rating": p.get("bowl_rating", UNRATED_BOWL),
            },
            p["player_id"],
            fmt,
            gender,
        )
        for p in opponent_players
    ]
    opp_side = build_side(opponent_players, opp_rows, side_average(squad_rows), ctx)
    opp_avg = side_average(opp_rows)
    player_cards = {row["player_id"]: build_cards(row, opp_avg, ctx) for row in squad_rows}
    kw = sim_kwargs(fmt)
    bats_first = toss_to_team1_bats_first(toss_decision)

    def _eval(xi, n_sims: int, eval_seed: int) -> float:
        # Bat in the order the optimiser would recommend, not squad-list order.
        by_id = {p.player_id: p for p in xi}
        ordered = [by_id[pid] for pid in suggest_batting_order(list(xi))]
        cards = [player_cards[p.player_id] for p in ordered]
        side = Side(
            batting=[c[0] for c in cards], bowling=pick_attack([c[1] for c in cards], ordered)
        )
        res = simulate_fixture(
            side,
            opp_side,
            n_sims=max(1, n_sims),
            seed=eval_seed,
            team1_bats_first=bats_first,
            **kw,
        )
        return res["team1_win_prob"] + 0.5 * res["tie_prob"]

    memo: dict[tuple, float] = {}

    def evaluate_fn(xi, n_sims: int = 1000) -> float:
        # With the cap, racing search's later rounds and the swap matrix's
        # base XI ask for the same (XI, n) on the same seed again: the
        # answer is identical, so it's memoised instead of re-simulated.
        n = max(1, min(n_sims, sim_cap))
        key = (frozenset(p.player_id for p in xi), n)
        if key not in memo:
            memo[key] = _eval(xi, n, seed)
        return memo[key]

    # Independent, uncapped estimate for reporting the chosen XI's win
    # probability: re-using the racing seed would carry the winner's-curse
    # bias of having been picked as the maximum on those same draws.
    evaluate_fn.final = lambda xi, n_sims: _eval(xi, n_sims, seed + 1_000_003)  # type: ignore[attr-defined]
    return evaluate_fn
