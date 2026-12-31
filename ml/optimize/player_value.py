"""What each player is worth to a T20 side, in runs, and how he is actually used.

The selector used to add a normalised batting and bowling rating per player. That
rewarded a batter with a few lucky overs as much as a specialist, and the bowling
rating (half economy, half strike rate) barely tracks what a bowler does next: on
2024-25 its correlation with the following six months' net bowling value was 0.05.

Here both disciplines are net runs per ball: runs scored minus the cost of getting
out, or the value of wickets minus runs conceded. A wicket is worth the average drop
in expected further runs when one falls. Each player's own record is

* corrected for the phases he plays in (a death bowler concedes more), then
* shrunk towards a prior that depends on how teams use him, by his sample size.

Usage comes from the line-up table the API already holds: overs per match, usual
batting position, share of his team's recent matches played. It decides who counts
as a genuine bowling option.

The constants live in value_params.json, fitted by ml/experiments/xi_fit.py on
matches up to 2023-12-31.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

PARAMS_FILE = Path(__file__).with_name("value_params.json")
PHASES = ("powerplay", "middle", "death")
USAGE_MONTHS = 24
SQUAD_MONTHS = 12
# Weight of a team's k-th most recent match in `trust` is TRUST_DECAY ** k.
TRUST_DECAY = 0.9
# Snapshot columns value_rates() reads; anything else in the row is ignored.
SNAPSHOT_COLUMNS = (
    *(f"bat_{c}_wtd" for c in ("balls", "runs", "wkts")),
    *(f"bowl_{c}_wtd" for c in ("balls", "runs", "wkts")),
    *(f"{d}_balls_{p}_wtd" for d in ("bat", "bowl") for p in PHASES),
)
USAGE_COLUMNS = ("overs", "bowl_share", "bat_pos")


@lru_cache(maxsize=1)
def _all_params() -> dict:
    return json.loads(PARAMS_FILE.read_text(encoding="utf-8"))


def value_params(gender: str) -> dict:
    return _all_params()[gender]


# ── usage ────────────────────────────────────────────────────────────────────


@dataclass
class Usage:
    """How players have been used, as of one date."""

    players: pd.DataFrame  # by player_id: n matches, bowl_share, overs, bat_pos
    team: pd.DataFrame  # team, player_id, matches, trust, team_matches, days_since

    def team_squad(self, team: str) -> pd.DataFrame:
        sq = self.team[self.team["team"] == team]
        return sq.merge(self.players, left_on="player_id", right_index=True, how="left")


def player_matches(lineups: pd.DataFrame, matches: pd.DataFrame) -> pd.DataFrame:
    """One row per (match, team, player): overs bowled and batting position.
    The line-up table can hold two rows for a player, one per innings."""
    pm = (
        lineups.groupby(["match_id", "team", "player_id"], sort=False)
        .agg(overs=("overs_bowled", "max"), pos=("bat_position_actual", "min"))
        .reset_index()
    )
    pm["date"] = pm["match_id"].map(matches.set_index("match_id")["date"])
    pm["overs"] = pm["overs"].fillna(0.0)
    pm["bowled"] = pm["overs"] > 0
    return pm.sort_values("date", kind="stable", ignore_index=True)


def usage_table(pm: pd.DataFrame, asof=None) -> Usage:
    """Usage from the matches dated strictly before `asof` (default: all)."""
    end = pd.Timestamp(asof) if asof is not None else pm["date"].max() + pd.Timedelta(days=1)
    lo, mid, hi = pm["date"].searchsorted(
        [end - pd.DateOffset(months=USAGE_MONTHS), end - pd.DateOffset(months=SQUAD_MONTHS), end]
    )
    g = pm.iloc[lo:hi].groupby("player_id")
    players = pd.DataFrame(
        {
            "n": g.size(),
            "bowl_share": g["bowled"].mean(),
            "overs": g["overs"].mean(),
            "bat_pos": g["pos"].mean(),
        }
    )
    sq = pm.iloc[mid:hi]
    fixtures = sq.drop_duplicates(["match_id", "team"])[["match_id", "team"]]
    back = fixtures.groupby("team").cumcount(ascending=False)
    fixtures = fixtures.assign(w=TRUST_DECAY**back)
    sq = sq.merge(fixtures, on=["match_id", "team"])
    team = (
        sq.groupby(["team", "player_id"])
        .agg(matches=("w", "size"), trust=("w", "sum"), last=("date", "max"))
        .reset_index()
    )
    totals = fixtures.groupby("team")["w"].agg(["size", "sum"])
    team["team_matches"] = team["team"].map(totals["size"])
    team["trust"] /= team["team"].map(totals["sum"])
    team["days_since"] = (end - team.pop("last")).dt.days
    return Usage(players, team)


# ── value ────────────────────────────────────────────────────────────────────


def _num(d: pd.DataFrame, col: str, fill: float) -> np.ndarray:
    if col not in d.columns:
        return np.full(len(d), fill)
    return pd.to_numeric(d[col], errors="coerce").fillna(fill).to_numpy(float)


def bat_design(d: pd.DataFrame) -> np.ndarray:
    """Prior for batting rates: usual position (nobody on record bats: 9) and how
    often he bowls."""
    pos = np.minimum(_num(d, "bat_pos", 9.0), 11)
    return np.column_stack([np.ones(len(d)), pos - 5, _num(d, "bowl_share", 0.0)])


def bowl_design(d: pd.DataFrame) -> np.ndarray:
    return np.column_stack([np.ones(len(d)), _num(d, "overs", 0.0), _num(d, "bowl_share", 0.0)])


def phase_offset(d: pd.DataFrame, discipline: str, off: dict) -> np.ndarray:
    """Runs (or wickets) explained by the phases a player's balls came in."""
    total = np.zeros(len(d))
    for p in PHASES:
        total = total + _num(d, f"{discipline}_balls_{p}_wtd", 0.0) * off[p]
    return total


def _rate(d: pd.DataFrame, params: dict, key: str, total: str, prior: np.ndarray) -> np.ndarray:
    disc, spec = key.split("_")[0], params[key]
    n = _num(d, f"{disc}_balls_wtd", 0.0)
    own = _num(d, total, 0.0) - phase_offset(d, disc, params["phase_offsets"][key])
    return (own + spec["n0"] * (prior @ np.asarray(spec["beta"]))) / (n + spec["n0"])


def value_rates(d: pd.DataFrame, params: dict) -> tuple[np.ndarray, np.ndarray]:
    """(batting, bowling) net runs per ball for each row; higher is better in both.
    `d` needs USAGE_COLUMNS and SNAPSHOT_COLUMNS; missing values mean "no record"."""
    c = params["wicket_runs"]
    xb, xw = bat_design(d), bowl_design(d)
    bat = _rate(d, params, "bat_runs", "bat_runs_wtd", xb)
    bat = bat - c * _rate(d, params, "bat_outs", "bat_wkts_wtd", xb)
    bowl = c * _rate(d, params, "bowl_wkts", "bowl_wkts_wtd", xw)
    bowl = bowl - _rate(d, params, "bowl_runs", "bowl_runs_wtd", xw)
    return bat, bowl
