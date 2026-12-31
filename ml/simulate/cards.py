"""
Build per-player BattingCard/BowlingCard outcome-probability profiles.

This is the single place that turns a player + match context (format,
gender, venue, toss, pitch) into the probability vectors the Monte Carlo
simulator (`engine.py`) consumes. It replaces three near-identical
hand-rolled heuristics that used to live separately in
`backend/app/routers/{simulate,compare,recommend}.py`.

A card holds, per phase, the outcome probabilities of this player against a league-average
opponent (`engine.LEAGUE_PROBS`). The engine multiplies the batter's and the bowler's ratios
to that league rate, so each side's real opponents enter ball by ball and never through the
card. Three sources, best available first:

1. **Outcome ratings** (`outcome_ratings_{fmt}_{gender}.npz`, ml/models/ball/ratings.py):
   opponent-adjusted, shrunk by sample size.
2. **LightGBM ball model** (`load_ball_model`), fed the player's snapshot features. Its
   prediction for the player is divided by its prediction for an average player.
3. **Rating heuristic** (no trained model for that format/gender): the hand-rolled
   `bat_rating`/`bowl_rating` -> outcome-vector fallback.

The ground is a property of the match, not of both players, so it goes into the batting card
only; the pitch preset depends on who is bowling, so it goes into the bowling card only.
Putting either in both would count it twice.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from ml.models.ball.train import (
    ALL_FEATURES,
    BATTER_SNAPSHOT_FEATURES,
    BOWLER_SNAPSHOT_FEATURES,
    CATEGORICAL_FEATURES,
)
from ml.simulate.engine import LEAGUE_PROBS, BattingCard, BowlingCard
from ml.simulate.pitch import OUTCOME_CLASSES, apply_pitch_adjustment

ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = ROOT / "data" / "processed" / "models" / "ball"
METRICS_DIR = ROOT / "data" / "processed" / "metrics"

# Representative phase names the ball model was trained with (hardcoded in
# ball/train.py's feature list regardless of format — a pre-existing
# limitation, not introduced here: ODI's own phase_names in params.yaml
# don't include "middle", so those columns are NaN for ODI rows both at
# train and inference time, same as before).
_TRAINED_PHASES = ["powerplay", "middle", "death"]

_DEFAULT_PROBS = np.array([0.35, 0.25, 0.08, 0.01, 0.12, 0.06, 0.08, 0.03, 0.02])


@dataclass
class BallModelBundle:
    booster: lgb.Booster
    encoders: dict[str, dict[str, int]]
    features: list[str]
    categorical_features: list[str]
    outcome_classes: list[str]


@dataclass
class OutcomeRatings:
    """Log multipliers on the league's outcome rates; the last row is an unknown player."""

    index: dict[str, int]
    bat: np.ndarray  # (players + 1, 3 phases, 9)
    bowl: np.ndarray
    per_match: np.ndarray  # balls bowled per match
    venue_index: dict[str, int]
    venue: np.ndarray  # (venues, 9)


def outcome_ratings_path(fmt: str, gender: str) -> Path:
    """XILAB_OUTCOME_RATINGS_DIR points the app at a candidate file without installing it."""
    folder = os.environ.get("XILAB_OUTCOME_RATINGS_DIR")
    return (Path(folder) if folder else MODELS_DIR) / f"outcome_ratings_{fmt}_{gender}.npz"


@lru_cache(maxsize=4)
def _read_outcome_ratings(path: str, _mtime: int) -> OutcomeRatings:
    with np.load(path, allow_pickle=False) as z:
        return OutcomeRatings(
            index={p: i for i, p in enumerate(z["players"].tolist())},
            bat=z["bat"],
            bowl=z["bowl"],
            per_match=z["per_match"],
            venue_index={v: i for i, v in enumerate(z["venues"].tolist())},
            venue=z["venue"],
        )


def load_outcome_ratings(fmt: str, gender: str) -> OutcomeRatings | None:
    """The outcome ratings for (fmt, gender), re-read when the file changes, or None."""
    path = outcome_ratings_path(fmt, gender)
    if not path.exists():
        return None
    return _read_outcome_ratings(str(path), path.stat().st_mtime_ns)


@lru_cache(maxsize=8)
def load_ball_model(fmt: str, gender: str) -> BallModelBundle | None:
    """Load the trained ball-outcome model + its persisted categorical vocab.

    Returns None when no model was trained for this (format, gender) — the
    caller should fall back to the rating heuristic (e.g. Test format).
    """
    model_path = MODELS_DIR / f"model_{fmt}_{gender}.lgb"
    meta_path = METRICS_DIR / f"ball_{fmt}_{gender}.json"
    if not model_path.exists() or not meta_path.exists():
        return None

    meta = json.loads(meta_path.read_text())
    booster = lgb.Booster(model_file=str(model_path))
    encoders = {
        col: {val: i for i, val in enumerate(values)}
        for col, values in meta.get("encoders", {}).items()
    }
    return BallModelBundle(
        booster=booster,
        encoders=encoders,
        features=meta.get("features", ALL_FEATURES),
        categorical_features=meta.get("categorical_features", CATEGORICAL_FEATURES),
        outcome_classes=meta.get("outcome_classes", []),
    )


def _encode(bundle: BallModelBundle, col: str, value: object) -> int | float:
    """Map a raw categorical value to its training-time class index.

    Falls back to the "unknown" class for values the training vocabulary
    never saw — but some columns (notably `venue_id`: every historical ball
    always has a real venue) never had an "unknown" class fitted at all. In
    that case, silently defaulting to class 0 would pick an arbitrary real
    venue and bias the prediction toward it; np.nan instead lets LightGBM's
    own native missing-value handling take over, which is the honest
    representation of "no venue specified."
    """
    enc = bundle.encoders.get(col, {})
    key = "unknown" if value is None else str(value)
    if key in enc:
        return enc[key]
    if "unknown" in enc:
        return enc["unknown"]
    return np.nan


def _phase_situation(fmt: str, phase_idx: int, n_phases: int) -> dict:
    """Simple, documented situational defaults for a representative ball in
    this phase — not a specific live match state, just enough context for
    the model to place the prediction in roughly the right part of an
    innings. over/legal_balls_before/score_before/wkts_before are a neutral
    ~8 runs/over trajectory with wickets accruing steadily; rrr_before is a
    neutral target rate rather than a specific chase.
    """
    overs_total = {"t20": 20, "odi": 50, "test": 90}.get(fmt, 20)
    over = round((phase_idx + 0.5) / n_phases * overs_total)
    over = min(over, overs_total - 1)
    return {
        "over": over,
        "legal_balls_before": over * 6,
        "score_before": round(over * 8),
        "wkts_before": min(over // 4, 6),
        "rrr_before": 8.0,
        "innings_no": 1,
        "is_international": 1,
        "toss_bat_first": 0,
    }


def _predict_phase_probs(
    bundle: BallModelBundle,
    batter_feats: dict,
    bowler_feats: dict,
    batter_hand: str | None,
    bowler_type: str | None,
    venue_id: str,
    toss_bat_first: bool,
    situation: dict,
) -> np.ndarray:
    row: dict[str, object] = dict(situation)
    row["toss_bat_first"] = int(toss_bat_first)
    for col in BATTER_SNAPSHOT_FEATURES:
        row[col] = batter_feats.get(col, np.nan)
    for col in BOWLER_SNAPSHOT_FEATURES:
        row[col] = bowler_feats.get(col, np.nan)
    row["bat_hand"] = _encode(bundle, "bat_hand", batter_hand)
    row["bowl_type"] = _encode(bundle, "bowl_type", bowler_type)
    row["venue_id"] = _encode(bundle, "venue_id", venue_id)

    frame = pd.DataFrame([row])
    for col in bundle.features:
        if col not in frame.columns:
            frame[col] = np.nan
    frame = frame[bundle.features]

    probs = bundle.booster.predict(frame)[0]
    # Re-order model output (indexed by training-time class order) to the
    # canonical OUTCOME_CLASSES order the simulator expects.
    if bundle.outcome_classes and bundle.outcome_classes != OUTCOME_CLASSES:
        reindex = [bundle.outcome_classes.index(c) for c in OUTCOME_CLASSES]
        probs = probs[reindex]
    return probs


def _norm_bat(raw: float) -> float:
    return float(np.clip((raw - 25) / 75, 0, 1))


def _norm_bowl(raw: float) -> float:
    # bowl_rating = -(shrunk economy + shrunk strike rate)/2, so LESS
    # negative is better (an elite bowler's economy/strike-rate are both
    # low, making the negated sum small in magnitude) — a non-bowler
    # shrunk toward their role group's prior lands much more negative
    # (e.g. a keeper who's bowled a handful of emergency overs averages a
    # poor economy/strike-rate, pulling bowl_rating well below -50).
    # Empirically (data/processed/models/ability/male/ratings.parquet):
    # elite bowlers sit around -8 to -12 (99th percentile ~-10.5), the bulk
    # of specialist bowlers in the -15 to -20 range, and non-bowling
    # specialists trail off past -50 to -100+. This must increase as raw
    # increases — the previous version did the opposite, so it ranked
    # non-bowlers as better bowlers than frontline strike bowlers.
    return float(np.clip((raw + 50) / 40, 0, 1))


def _heuristic_cards(player: dict, phase_names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """The original rating-based fallback (bat_rating/bowl_rating -> probs),
    used when no trained ball model exists for this (format, gender).
    """
    br = _norm_bat(float(player.get("bat_rating", 0.5)))
    wr = _norm_bowl(float(player.get("bowl_rating", -50.0)))

    bat_probs = _DEFAULT_PROBS.copy()
    bat_probs[0] = max(0.05, 0.40 - br * 0.1)
    bat_probs[4] = min(0.25, 0.08 + br * 0.05)
    bat_probs[5] = min(0.15, 0.04 + br * 0.03)
    bat_probs /= bat_probs.sum()

    bowl_probs = _DEFAULT_PROBS.copy()
    bowl_probs[6] = min(0.20, 0.06 + wr * 0.04)
    bowl_probs[0] = min(0.50, 0.30 + wr * 0.05)
    bowl_probs /= bowl_probs.sum()

    return bat_probs, bowl_probs


@dataclass
class CardContext:
    """Match context shared by every player's card in one request."""

    fmt: str
    gender: str = "male"
    phase_names: list[str] = field(default_factory=lambda: ["powerplay", "middle", "death"])
    venue_id: str = "unknown"
    toss_bat_first: bool = False
    pitch_condition: str = "auto"
    max_overs_per_bowler: int = 4


def build_cards(
    player: dict,
    opponent_avg: dict | None,
    ctx: CardContext,
) -> tuple[BattingCard, BowlingCard]:
    """Build (BattingCard, BowlingCard) for one player under `ctx`.

    `player` needs `player_id`, plus (for the fallbacks) the latest snapshot features,
    `bat_hand`, `bowl_type` and `bat_rating`/`bowl_rating`. `opponent_avg` is the average
    snapshot of the opponent XI; only the LightGBM path uses it, as the average player its
    predictions are compared with.
    """
    ratings = load_outcome_ratings(ctx.fmt, ctx.gender)
    workload = None
    if ratings is not None:
        row = ratings.index.get(player.get("player_id", ""), len(ratings.bat) - 1)
        ground = ratings.venue_index.get(ctx.venue_id)
        bat = ratings.bat[row] + (0 if ground is None else ratings.venue[ground])
        bat_phases = {p: _from_effect(p, bat[i]) for i, p in enumerate(_TRAINED_PHASES)}
        bowl_phases = {
            p: _from_effect(p, ratings.bowl[row, i]) for i, p in enumerate(_TRAINED_PHASES)
        }
        workload = float(ratings.per_match[row])
    elif (bundle := load_ball_model(ctx.fmt, ctx.gender)) is not None:
        bat_phases, bowl_phases = _lightgbm_phases(bundle, player, opponent_avg or {}, ctx)
    else:
        bat, bowl = _heuristic_cards(player, ctx.phase_names)
        bat_phases = {p: _against_league(p, bat, _DEFAULT_PROBS) for p in _TRAINED_PHASES}
        bowl_phases = {p: _against_league(p, bowl, _DEFAULT_PROBS) for p in _TRAINED_PHASES}

    bowl_phases = {
        p: apply_pitch_adjustment(v, ctx.pitch_condition, bowl_type=player.get("bowl_type"))
        for p, v in bowl_phases.items()
    }
    player_id = player.get("player_id", "")
    # Requested phase names may differ from the trained ones (ODI's "consolidation" and
    # "transition"): each goes to the nearest trained phase.
    return (
        BattingCard(player_id, _remap_phases(bat_phases, ctx.phase_names)),
        BowlingCard(
            player_id,
            _remap_phases(bowl_phases, ctx.phase_names),
            max_overs=ctx.max_overs_per_bowler,
            workload=workload,
        ),
    )


def _from_effect(phase: str, effect: np.ndarray) -> np.ndarray:
    p = LEAGUE_PROBS[phase] * np.exp(np.asarray(effect, dtype=float))
    return p / p.sum()


def _against_league(phase: str, probs: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Restate `probs` as a player who differs from the league the way `probs` differs from
    `reference`, the same source's prediction for an average player."""
    p = LEAGUE_PROBS[phase] * np.maximum(probs, 1e-6) / np.maximum(reference, 1e-6)
    return p / p.sum()


def _lightgbm_phases(
    bundle: BallModelBundle, player: dict, opponent: dict, ctx: CardContext
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    bat_phases, bowl_phases = {}, {}
    for i, phase in enumerate(_TRAINED_PHASES):
        situation = _phase_situation(ctx.fmt, i, len(_TRAINED_PHASES))

        def predict(bat: dict, bowl: dict, hand, kind, venue, situation=situation) -> np.ndarray:
            return _predict_phase_probs(
                bundle, bat, bowl, hand, kind, venue, ctx.toss_bat_first, situation
            )

        # The ground counts once, for the batter: "unknown" is LightGBM's missing value.
        average = predict(opponent, opponent, None, None, "unknown")
        bat = predict(player, opponent, player.get("bat_hand"), None, ctx.venue_id)
        bowl = predict(opponent, player, None, player.get("bowl_type"), "unknown")
        bat_phases[phase] = _against_league(phase, bat, average)
        bowl_phases[phase] = _against_league(phase, bowl, average)
    return bat_phases, bowl_phases


def _remap_phases(trained: dict[str, np.ndarray], requested: list[str]) -> dict[str, np.ndarray]:
    """Map a 3-bucket (powerplay/middle/death) prediction onto an arbitrary
    requested phase list by position: first phase -> powerplay, last ->
    death, everything in between -> middle. Falls through unchanged when
    `requested` already matches the trained vocab.
    """
    if requested == _TRAINED_PHASES:
        return trained
    n = len(requested)
    out = {}
    for i, name in enumerate(requested):
        if i == 0:
            out[name] = trained["powerplay"]
        elif i == n - 1:
            out[name] = trained["death"]
        else:
            out[name] = trained["middle"]
    return out
