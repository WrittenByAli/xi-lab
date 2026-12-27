"""Service layer for XI selection and simulation."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from backend.app.services import artifacts
from ml.models.ball.train import BATTER_SNAPSHOT_FEATURES, BOWLER_SNAPSHOT_FEATURES

ROOT = Path(__file__).resolve().parents[3]
PARAMS = yaml.safe_load((ROOT / "params.yaml").read_text())

# Placeholder values for a player the ability model has no rating for.
# bat 0.5 normalizes to 0 (weakest batter) and bowl -50 normalizes to 0
# (non-bowler) in the selector and the card heuristic, i.e. "assume nothing".
UNRATED_BAT = 0.5
UNRATED_BOWL = -50.0


def load_ratings(gender: str = "male", fmt: str = "t20") -> dict[str, dict]:
    """player_id -> latest rating row, or {} when no ratings exist."""
    return artifacts.optional(artifacts.latest_ratings, fmt, gender) or {}


def load_player_meta() -> pd.DataFrame:
    return artifacts.player_meta()


def load_snapshots(fmt: str = "t20", gender: str = "male") -> dict[str, dict]:
    """player_id -> latest snapshot row, or {} when none exist."""
    return artifacts.optional(artifacts.latest_snapshots, fmt, gender) or {}


def get_player_profile(player_id: str, fmt: str = "t20", gender: str = "male") -> dict | None:
    info = artifacts.player_meta_by_id().get(player_id)
    if info is None:
        return None

    profile = {
        "player_id": player_id,
        "name": info.get("name", player_id),
        "bat_hand": _safe_str(info.get("bat_hand")),
        "bowl_type": _safe_str(info.get("bowl_type")),
        "is_keeper": bool(info.get("is_keeper", False)),
        "role": "pure_bat",
    }

    latest = load_ratings(gender, fmt).get(player_id)
    if latest is not None:
        profile["bat_rating"] = _safe_float(latest.get("bat_rating"))
        profile["bowl_rating"] = _safe_float(latest.get("bowl_rating"))
        profile["role"] = str(latest.get("role", "pure_bat"))

    snap = load_snapshots(fmt, gender).get(player_id)
    if snap is not None:
        profile["bat_sr"] = _safe_float(snap.get("bat_sr_wtd"))
        profile["bat_avg"] = _safe_float(snap.get("bat_avg_wtd"))
        profile["bowl_econ"] = _safe_float(snap.get("bowl_econ_wtd"))
        profile["bowl_sr"] = _safe_float(snap.get("bowl_sr_wtd"))
        profile["total_balls_bat"] = _safe_int(snap.get("bat_balls_raw"))
        profile["total_balls_bowl"] = _safe_int(snap.get("bowl_balls_raw"))

        phase_ratings = []
        for pname in ["powerplay", "middle", "death"]:
            phase_ratings.append(
                {
                    "phase": pname,
                    "bat_sr": _safe_float(snap.get(f"bat_sr_{pname}_wtd")),
                    "bowl_econ": _safe_float(snap.get(f"bowl_econ_{pname}_wtd")),
                    "balls": _safe_int(snap.get(f"bat_balls_{pname}_wtd")),
                }
            )
        profile["phase_ratings"] = phase_ratings

    return profile


def _safe_float(val) -> float | None:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return round(f, 4)


def _safe_int(val) -> int:
    f = _safe_float(val)
    return int(f) if f is not None else 0


def _safe_str(val) -> str | None:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    return str(val)


def build_score_distribution(scores: np.ndarray) -> dict[str, float]:
    return {
        "mean": round(float(scores.mean()), 2),
        "std": round(float(scores.std()), 2),
        "median": round(float(np.median(scores)), 2),
        "q10": round(float(np.percentile(scores, 10)), 2),
        "q90": round(float(np.percentile(scores, 90)), 2),
    }


_SNAPSHOT_FEATURE_COLS = BATTER_SNAPSHOT_FEATURES + BOWLER_SNAPSHOT_FEATURES


def format_config(fmt: str) -> dict:
    """Overs/phase config for a format from params.yaml. Request schemas
    restrict `fmt` to known formats, so an unknown one is a programming
    error, not something to paper over with T20 settings."""
    return PARAMS["formats"][fmt]


def enrich_with_snapshot(row: dict, player_id: str, fmt: str = "t20", gender: str = "male") -> dict:
    """Add this player's latest snapshot features (bat_sr_wtd, bowl_econ_wtd,
    etc., when covered) to `row` in place, returning it. `ml.simulate.cards`
    degrades gracefully (NaN features) when a player has no snapshot
    coverage, so this is best-effort, not required.
    """
    snap = load_snapshots(fmt, gender).get(player_id)
    if snap is not None:
        for col in _SNAPSHOT_FEATURE_COLS:
            if col in snap:
                val = _safe_float(snap[col])
                row[col] = val if val is not None else np.nan
    return row


def build_player_feature_row(player, fmt: str = "t20", gender: str = "male") -> dict:
    """Combine a request player (bat_rating/bowl_rating/bio) with their latest
    snapshot features into the dict `ml.simulate.cards.build_cards` expects.
    """
    row: dict = {
        "player_id": player.player_id,
        "bat_hand": player.bat_hand,
        "bowl_type": player.bowl_type,
        "bat_rating": player.bat_rating,
        "bowl_rating": player.bowl_rating,
    }
    return enrich_with_snapshot(row, player.player_id, fmt, gender)


def side_average(rows: list[dict]) -> dict:
    return pd.DataFrame(rows).mean(numeric_only=True).to_dict() if rows else {}
