"""Pydantic request/response models for the XI-Lab API."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

# ── Input limits ─────────────────────────────────────────────────────────────
# Bounded so a single request can't pin a worker for minutes or blow up
# memory (n_sims is O(n) memory per innings; squad size drives the swap
# matrix, which is (squad - 11) x 11 extra simulations). Documented in
# docs/API.md.
MAX_SQUAD = 30
MIN_SIMS = 100
MAX_SIMS_SIMULATE = 50_000
MAX_SIMS_COMPARE = 20_000

Format = Literal["t20", "odi", "test"]
Gender = Literal["male", "female"]
PitchCondition = Literal[
    "auto", "balanced", "batting_friendly", "bowling_friendly", "spin_friendly", "seam_friendly"
]
TossDecision = Literal["bat", "bowl"]
Role = Literal["pure_bat", "bat_allrounder", "bowl_allrounder", "pure_bowl", "keeper_bat"]

ShortStr = Annotated[str, Field(min_length=1, max_length=100)]
TagStr = Annotated[str, Field(min_length=1, max_length=32)]
# Ratings are model outputs (bat ~0-200, bowl ~-150-0); the bounds only
# reject garbage (NaN/inf are refused outright), not plausible values.
Rating = Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]


def _reject_duplicates(players: list, label: str) -> None:
    ids = [p.player_id for p in players]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"{label} lists the same player more than once: {', '.join(dupes[:5])}")


class PlayerIn(BaseModel):
    player_id: ShortStr
    name: ShortStr
    role: Role = "pure_bat"
    bat_rating: Rating = 0.5
    # -50.0 is the conservative "unknown bowler" sentinel (matches
    # ml.simulate.cards._norm_bowl's floor — raw bowl_rating <= -50
    # normalizes to 0, i.e. assume non-bowler when there's no data),
    # not a real ability-model output. bowl_rating is always negative
    # in practice (see ml/models/ability/train.py), so a value near
    # zero would — now that _norm_bowl's sign is fixed — normalize as
    # the *best* possible bowler, which is wrong for "we don't know".
    bowl_rating: Rating = -50.0
    is_keeper: bool = False
    is_overseas: bool = False
    bat_hand: TagStr = "R"
    bowl_type: TagStr = "none"


class RecommendRequest(BaseModel):
    squad: list[PlayerIn] = Field(..., min_length=11, max_length=MAX_SQUAD)
    format: Format = "t20"
    gender: Gender = "male"
    opponent_team: ShortStr | None = None
    venue: ShortStr | None = None
    pitch_condition: PitchCondition = "auto"
    # From the squad's point of view: "bat" = this side bats first,
    # "bowl" = it bowls first, None = undecided (both orders simulated).
    toss_decision: TossDecision | None = None
    max_overseas: int = Field(4, ge=0, le=11)
    # The opponent's XI is its 11 most-capped players of this many months.
    opponent_months: int = Field(12, ge=3, le=36)
    # Accepted for backward compatibility; the optimiser's simulation budget
    # is fixed server-side (see routers/recommend.py), so this is ignored.
    n_sims: int = Field(5000, ge=MIN_SIMS, le=MAX_SIMS_SIMULATE)

    @model_validator(mode="after")
    def _unique(self):
        _reject_duplicates(self.squad, "squad")
        return self


class PlayerSummary(BaseModel):
    player_id: str
    name: str
    role: str
    bat_rating: float
    bowl_rating: float
    is_keeper: bool
    is_overseas: bool


class NearMiss(BaseModel):
    """A bench player, and the XI player who would make way for them."""

    player_in: str
    player_out: str


class RecommendResponse(BaseModel):
    xi: list[PlayerSummary]
    win_prob: float
    # "simulated": win_prob is a simulated win chance vs the opponent.
    # "rating_score": no opponent was simulated; win_prob is a normalised
    # 0-1 rating score, NOT a probability.
    win_prob_kind: Literal["simulated", "rating_score"] = "rating_score"
    batting_order: list[str]
    bowling_plan: dict[str, int]
    tie_set: list[list[str]]
    swap_matrix: dict[str, dict[str, float]]
    # The whole squad's player_ids in the order they usually bat.
    usual_order: list[str] = Field(default_factory=list)
    # One for each bench player whom the rules let in, closest to selection first. Empty
    # when no opponent was simulated.
    near_misses: list[NearMiss] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SimulateRequest(BaseModel):
    team1: list[PlayerIn] = Field(..., min_length=11, max_length=11)
    team2: list[PlayerIn] = Field(..., min_length=11, max_length=11)
    format: Format = "t20"
    gender: Gender = "male"
    n_sims: int = Field(10000, ge=MIN_SIMS, le=MAX_SIMS_SIMULATE)
    venue: ShortStr | None = None
    pitch_condition: PitchCondition = "auto"
    # From team1's point of view: "bat" = team1 bats first, "bowl" = team1
    # bowls first, None = undecided (half the simulations each way).
    toss_decision: TossDecision | None = None
    seed: int = Field(0, ge=0, le=2**31 - 1)
    # Optional team names feed the calibrated model's team-level features
    # (team Elo, head-to-head); without them those features are neutral.
    team1_name: ShortStr | None = None
    team2_name: ShortStr | None = None

    @model_validator(mode="after")
    def _unique(self):
        _reject_duplicates(self.team1, "team1")
        _reject_duplicates(self.team2, "team2")
        return self


class ConfidentPick(BaseModel):
    """The model names a winner only when its larger probability reaches
    `cutoff` (chosen on 2023-25 validation data). `pick` is None when the
    match is too close to call or the format has no cut-off. The holdout
    fields are the accuracy and share of matches covered on unseen 2026 games."""

    cutoff: float | None = None
    pick: Literal["team1", "team2"] | None = None
    holdout_accuracy: float | None = None
    holdout_coverage: float | None = None


class MatchModelPrediction(BaseModel):
    """Calibrated win probability from ml/models/match (sums to 1; no tie)."""

    team1_win_prob: float
    team2_win_prob: float
    moment: Literal["pre_toss", "post_toss"]
    model_version: str
    data_through: str | None = None
    n_unknown_players: int = 0
    warnings: list[str] = Field(default_factory=list)
    confident_pick: ConfidentPick | None = None


class PredictRequest(BaseModel):
    team1: list[PlayerIn] = Field(..., min_length=1, max_length=11)
    team2: list[PlayerIn] = Field(..., min_length=1, max_length=11)
    format: Format = "t20"
    gender: Gender = "male"
    venue: ShortStr | None = None
    team1_name: ShortStr | None = None
    team2_name: ShortStr | None = None
    toss_decision: TossDecision | None = None

    @model_validator(mode="after")
    def _unique(self):
        _reject_duplicates(self.team1, "team1")
        _reject_duplicates(self.team2, "team2")
        return self


class ScoreDistribution(BaseModel):
    mean: float
    std: float
    median: float
    q10: float
    q90: float


class SimulateResponse(BaseModel):
    team1_win_prob: float
    team2_win_prob: float
    tie_prob: float
    team1_scores: ScoreDistribution
    team2_scores: ScoreDistribution
    # Added fields (optional for clients): which side batted first in the
    # simulations ("both" = toss undecided, half each way) and how many
    # matches were simulated.
    batting_first: Literal["team1", "team2", "both"] = "team1"
    n_sims: int = 0
    warnings: list[str] = Field(default_factory=list)
    # Calibrated headline probability; None when no model exists for the format.
    model: MatchModelPrediction | None = None


class CompareRequest(BaseModel):
    team1_a: list[PlayerIn] = Field(..., min_length=11, max_length=11)
    team1_b: list[PlayerIn] = Field(..., min_length=11, max_length=11)
    opponent: list[PlayerIn] = Field(..., min_length=11, max_length=11)
    format: Format = "t20"
    gender: Gender = "male"
    venue: ShortStr | None = None
    pitch_condition: PitchCondition = "auto"
    # Same convention as SimulateRequest: from team1_a/team1_b's side.
    toss_decision: TossDecision | None = None
    n_sims: int = Field(10000, ge=MIN_SIMS, le=MAX_SIMS_COMPARE)
    team1_name: ShortStr | None = None
    opponent_name: ShortStr | None = None

    @model_validator(mode="after")
    def _unique(self):
        _reject_duplicates(self.team1_a, "team1_a")
        _reject_duplicates(self.team1_b, "team1_b")
        _reject_duplicates(self.opponent, "opponent")
        return self


class SwapValue(BaseModel):
    """What the optimiser counts for a swap beside the simulation, on delta_wp's scale."""

    record: float  # the players' batting and bowling records
    selection: float  # how often the team has been picking them
    short_of: str | None = None  # a composition rule it breaks, as in "4 batters, not 6"


class CompareResponse(BaseModel):
    delta_wp: float
    ci_lower: float
    ci_upper: float
    team_a_wp: float
    team_b_wp: float
    batting_first: Literal["team1", "team2", "both"] = "both"
    n_sims: int = 0
    warnings: list[str] = Field(default_factory=list)
    # Calibrated model view of the same comparison (deterministic, no CI).
    model_team_a: MatchModelPrediction | None = None
    model_team_b: MatchModelPrediction | None = None
    model_delta_wp: float | None = None
    # GET /match/compare only: POST /compare does not know the squad.
    swap_value: SwapValue | None = None


class PhaseRating(BaseModel):
    phase: str
    bat_sr: float | None = None
    bowl_econ: float | None = None
    balls: int = 0


class PlayerProfile(BaseModel):
    player_id: str
    name: str
    role: str
    bat_hand: str | None = None
    bowl_type: str | None = None
    is_keeper: bool = False
    bat_rating: float | None = None
    bowl_rating: float | None = None
    bat_sr: float | None = None
    bat_avg: float | None = None
    bowl_econ: float | None = None
    bowl_sr: float | None = None
    phase_ratings: list[PhaseRating] = []
    total_balls_bat: int = 0
    total_balls_bowl: int = 0


class PredictionRecord(BaseModel):
    match_id: str
    date: str
    team1: str
    team2: str
    predicted_wp: float
    actual_winner: str | None = None
    correct: bool | None = None


class BacktestMetrics(BaseModel):
    format: str
    test_matches: int
    brier_score: float | None = None
    log_loss: float | None = None
    accuracy: float | None = None
    kelly_roi: float | None = None
    calibration: list[dict] = []
    # Added by the audit (all optional, so older metric files still parse).
    gender: str | None = None
    val_matches: int | None = None
    test_period: str | None = None
    # The version these scores belong to.
    model_version: str | None = None
    # Set when forecasts now come from a refit of that model on newer matches: the served
    # version and the last match it was fitted on. It has no score of its own on test_period.
    serving_version: str | None = None
    serving_trained_through: str | None = None
    model_type: str | None = None
    prediction_moment: str | None = None
    accuracy_ci95: list[float] | None = None
    brier_ci95: list[float] | None = None
    log_loss_ci95: list[float] | None = None
    ece: float | None = None
    balanced_accuracy: float | None = None
    macro_f1: float | None = None
    baseline_brier: float | None = None
    confidence_table: list[dict] | None = None
    subsets: dict | None = None
    # Cut-off, validation and 2026 holdout accuracy of the model's confident picks.
    confident_picks: dict | None = None
    validation: dict | None = None
    training_window: list[str] | None = None
    evaluated_at: str | None = None
    notes: str | None = None
