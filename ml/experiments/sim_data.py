"""Cached, as-of inputs for the simulator experiments (T20 men, 2023-2025).

Everything for a match in month M comes from data dated strictly before the first day
of M. Matches dated 2026-01-01 or later (the holdout) are dropped on load.

Cricsheet lists an XI in the order it actually batted (slot 0 faced the first ball in 97%
of innings), so the listed order is only known after the match. The experiments order each
XI by its players' own past batting positions instead; `listed` keeps Cricsheet's order
for reproducing the older backtest.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ml.experiments.common import ROOT
from ml.models.match.features import build_match_table, load_inputs

HOLDOUT = pd.Timestamp("2026-01-01")
CACHE = ROOT / "data/processed/_experimental/ball"
UNKNOWN_SLOT = 6.0
SLOT_HALF_LIFE = 180.0


@dataclass
class EvalMatch:
    match_id: str
    date: pd.Timestamp
    venue: str
    first: str
    second: str
    y_first: float  # 1 when the side batting first won
    toss_bat: bool
    xi: dict[str, list[str]]  # as-of batting order
    listed: dict[str, list[str]] = field(default_factory=dict)


def month_start(d) -> pd.Timestamp:
    return pd.Timestamp(d).normalize().replace(day=1)


def load(start: str = "2023-01-01", end: str = "2026-01-01") -> list[EvalMatch]:
    inp = load_inputs("t20", "male")
    m = inp["matches"]
    m = m[m["date"] < HOLDOUT]
    inp["matches"] = m
    mt = build_match_table(inp)
    dates = m.set_index("match_id")["date"]
    xi = inp["xi"][inp["xi"]["match_id"].isin(dates.index)].copy()
    xi["month"] = xi["match_id"].map(dates).dt.to_period("M").dt.to_timestamp()
    xi = xi.sort_values(["match_id", "team", "xi_slot"])

    # As-of mean batting slot at the start of each month (decayed).
    monthly = xi.groupby(["month", "player_name"])["xi_slot"].agg(["sum", "count"]).reset_index()
    by_month = {k: g for k, g in monthly.groupby("month")}
    months = pd.date_range(monthly["month"].min(), HOLDOUT, freq="MS")
    state: dict[str, list[float]] = {}
    slot_at: dict[pd.Timestamp, dict[str, float]] = {}
    decay = 0.5 ** (30.4 / SLOT_HALF_LIFE)
    for mo in months:
        if mo >= pd.Timestamp(start):
            slot_at[mo] = {p: s[0] / s[1] for p, s in state.items()}
        for s in state.values():
            s[0] *= decay
            s[1] *= decay
        if mo in by_month:
            for r in by_month[mo].itertuples(index=False):
                s = state.setdefault(r.player_name, [0.0, 0.0])
                s[0] += r.sum
                s[1] += r.count

    ok = mt[
        mt["y"].notna()
        & (mt["date"] >= start)
        & (mt["date"] < min(pd.Timestamp(end), HOLDOUT))
        & mt["bat_first_from_toss"].notna()
    ]
    listed = xi.groupby(["match_id", "team"])["player_name"].apply(list).to_dict()
    out = []
    for r in ok.itertuples(index=False):
        first = r.bat_first_from_toss
        second = r.team2 if first == r.team1 else r.team1
        lst = {t: listed.get((r.match_id, t), []) for t in (first, second)}
        if min(len(v) for v in lst.values()) < 11:
            continue
        slots = slot_at[month_start(r.date)]
        order = {
            t: sorted(v, key=lambda p: (slots.get(p, UNKNOWN_SLOT), p)) for t, v in lst.items()
        }
        out.append(
            EvalMatch(
                r.match_id,
                r.date,
                r.venue_id or "unknown",
                first,
                second,
                float(r.label_winner == first),
                r.toss_decision == "bat",
                order,
                lst,
            )
        )
    return out
