"""
Generate and publish a match prediction as JSON.

Called by the publish_prediction GitHub Action workflow. When the opponent's
squad can be resolved from match history, the XI is ranked by actually
simulating each candidate against that opponent (venue/toss/pitch-aware, via
`ml.simulate.cards` + `ml.simulate.engine`) — the same evaluate_fn the
`/recommend` API endpoint builds. Otherwise it falls back to the plain
rating-sum heuristic, so the script still works pre-season with no fixture
history for the opponent.

Usage:
    python ml/optimize/publish.py \
        --team India --opponent Australia --venue "MCG" \
        --format t20 --date 2024-03-15 \
        --squad "V Kohli,R Sharma,JJ Bumrah,..." \
        --out live/predictions/India_vs_Australia_2024-03-15.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

from backend.app.routers.recommend import simulated_attack
from backend.app.routers.teams import get_squad
from backend.app.services import artifacts
from backend.app.services.selection import (
    UNRATED_BAT,
    UNRATED_BOWL,
    build_player_feature_row,
    format_config,
    load_ratings,
    selection_fields,
)
from backend.app.services.sim_setup import build_opponent_evaluate_fn, require_simulation
from ml.optimize.selector import PlayerOption, select_xi
from ml.simulate.pitch import PITCH_CONDITIONS

ROOT = Path(__file__).resolve().parents[2]
PARAMS = yaml.safe_load((ROOT / "params.yaml").read_text())


def _load_player_meta() -> dict:
    return artifacts.player_meta_by_id()


def _load_ratings(gender: str = "male", fmt: str = "t20") -> dict:
    return load_ratings(gender, fmt)


def _model_hash(fmt: str, gender: str) -> str:
    """Hash of the full ratings + ball-model files. (It used to hash only the
    first 4 KB of each, which for a LightGBM text model is mostly the
    header, so two different retrains could publish the same hash.)"""
    h = hashlib.sha256()
    for path in (artifacts.ratings_path(gender, fmt), artifacts.ball_model_path(fmt, gender)):
        if path.exists():
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
    return h.hexdigest()[:12]


def _build_opponent_evaluate_fn(
    fmt: str,
    gender: str,
    opponent_team: str,
    venue: str | None,
    toss_decision: str | None,
    pitch_condition: str,
    squad_rows: list[dict],
):
    """Same evaluation /recommend uses (backend.app.services.sim_setup), or
    None when the opponent or the match model is unavailable."""
    try:
        require_simulation(fmt, gender)
        opp_squad = get_squad(team=opponent_team, format=fmt, gender=gender, months=12)
    except Exception as exc:  # noqa: BLE001 — degrade to heuristic, never crash the publish job
        print(f"[warn] cannot simulate against '{opponent_team}': {exc}")
        return None

    opp_players = opp_squad["players"][:11]
    if len(opp_players) < 11:
        print(f"[warn] opponent '{opponent_team}' has < 11 recent players; using heuristic")
        return None

    fn = build_opponent_evaluate_fn(
        fmt=fmt,
        gender=gender,
        opponent_players=opp_players,
        squad_rows=squad_rows,
        venue=venue,
        toss_decision=toss_decision,
        pitch_condition=pitch_condition,
        sim_cap=PARAMS["optimizer"]["search_sims"],
    )
    fn.attack = simulated_attack(  # type: ignore[attr-defined]
        fmt=fmt,
        gender=gender,
        opponent_ids=[p["player_id"] for p in opp_players],
        squad_rows=squad_rows,
        venue=venue,
        toss=toss_decision,
        pitch=pitch_condition,
    )
    return fn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--team", required=True)
    parser.add_argument("--opponent", required=True)
    parser.add_argument("--venue", required=True)
    parser.add_argument("--format", required=True, choices=["t20", "odi", "test"])
    parser.add_argument("--gender", choices=["male", "female"], default="male")
    parser.add_argument("--date", required=True)
    parser.add_argument("--squad", required=True)
    parser.add_argument("--toss-decision", choices=["bat", "bowl"], default=None)
    parser.add_argument("--pitch-condition", default="auto", choices=PITCH_CONDITIONS)
    parser.add_argument("--max-overseas", type=int, default=4)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    # Order-preserving de-duplication; blanks from stray commas dropped.
    squad_ids = list(dict.fromkeys(s.strip() for s in args.squad.split(",") if s.strip()))
    if len(squad_ids) < 11:
        parser.error(f"--squad needs at least 11 distinct player ids, got {len(squad_ids)}")
    meta = _load_player_meta()
    ratings = _load_ratings(args.gender, args.format)

    fields = selection_fields(squad_ids, args.format, args.gender)
    squad = []
    for pid in squad_ids:
        info = meta.get(pid, {})
        rating = ratings.get(pid, {})
        squad.append(
            PlayerOption(
                player_id=pid,
                name=info.get("name", pid),
                role=rating.get("role", "pure_bat"),
                bat_rating=float(rating.get("bat_rating", UNRATED_BAT)),
                bowl_rating=float(rating.get("bowl_rating", UNRATED_BOWL)),
                is_keeper=bool(info.get("is_keeper", False)),
                is_overseas=False,
                bat_hand=str(info.get("bat_hand", "R")),
                bowl_type=str(info.get("bowl_type", "none")),
                **fields.get(pid, {}),
            )
        )

    squad_rows = [build_player_feature_row(p, args.format, args.gender) for p in squad]
    evaluate_fn = _build_opponent_evaluate_fn(
        args.format,
        args.gender,
        args.opponent,
        args.venue,
        args.toss_decision,
        args.pitch_condition,
        squad_rows,
    )

    cfg = format_config(args.format)
    result = select_xi(
        squad,
        evaluate_fn=evaluate_fn,
        max_overseas=args.max_overseas,
        total_overs=cfg["overs"],
        max_overs_per_bowler=cfg["max_bowler_overs"],
    )

    # The winning XI is evaluated once more on independent draws with the
    # full simulation budget, so the published win_prob is neither the
    # capped search estimate nor biased by having been selected as the max.
    final_win_prob = result.win_prob
    if evaluate_fn is not None:
        final_win_prob = evaluate_fn.final(result.xi, PARAMS["simulator"]["n_sims_default"])

    prediction = {
        "team": args.team,
        "opponent": args.opponent,
        "venue": args.venue,
        "format": args.format,
        "gender": args.gender,
        "match_date": args.date,
        "toss_decision": args.toss_decision,
        "pitch_condition": args.pitch_condition,
        "context_aware": evaluate_fn is not None,
        # "simulated" = win probability vs the opponent; "rating_score" =
        # no opponent could be simulated, the number is a 0-1 rating score.
        "win_prob_kind": "simulated" if evaluate_fn is not None else "rating_score",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "model_hash": _model_hash(args.format, args.gender),
        "xi": [
            {
                "player_id": p.player_id,
                "name": p.name,
                "role": p.role,
                "bat_rating": round(p.bat_rating, 4),
                "bowl_rating": round(p.bowl_rating, 4),
            }
            for p in result.xi
        ],
        "win_prob": round(final_win_prob, 4),
        "batting_order": result.batting_order,
        "bowling_plan": result.bowling_plan,
        "tie_set": result.tie_set,
        "swap_matrix": result.swap_matrix,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(prediction, indent=2))
    print(f"Prediction written to {out_path}")


if __name__ == "__main__":
    main()
