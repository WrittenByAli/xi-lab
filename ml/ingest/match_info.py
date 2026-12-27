"""
Extract pre-match information (official playing XIs, Cricsheet registry ids,
team type, full outcome) from Cricsheet JSON, without touching deliveries.

Why this exists
---------------
`parse.py` builds `lineups.parquet` from the players who *batted or bowled*.
That is post-match information: the number of batters who appeared reveals
how many wickets fell, and players who neither batted nor bowled are missing.
A match-outcome model must use the official playing XI (`info.players`),
which is public at the toss. This module writes it, keyed by the same
`match_id` that parse.py derives, so the two can be joined.

Outputs (per gender)
--------------------
data/interim/{fmt}/{gender}/playing_xi.parquet
    match_id, team, player_name, registry_id, xi_slot
data/interim/{fmt}/{gender}/match_info.parquet
    match_id, cricsheet_file, date, team1, team2, team_type, venue_raw, city,
    event_name, match_number, toss_winner, toss_decision, winner,
    outcome_result, eliminator, method, overs

Usage
-----
    python ml/ingest/match_info.py --format t20
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

import pandas as pd

from ml.ingest.parse import FORMAT_DIRS, INTERIM


def _match_id(info: dict, path: Path) -> str:
    # Must mirror ml.ingest.parse.parse_match exactly.
    return info.get("cricsheet_id") or str(uuid.uuid5(uuid.NAMESPACE_URL, str(path)))


def extract_info(path: Path) -> tuple[dict, list[dict]]:
    with path.open(encoding="utf-8") as fh:
        raw = json.load(fh)
    info = raw.get("info", {})
    mid = _match_id(info, path)
    teams = info.get("teams", ["", ""])
    outcome = info.get("outcome", {}) or {}
    event = info.get("event", {}) or {}
    reg = (info.get("registry", {}) or {}).get("people", {}) or {}
    row = {
        "match_id": mid,
        "cricsheet_file": path.name,
        "gender": info.get("gender", "male"),
        "date": pd.Timestamp(info.get("dates", ["1900-01-01"])[0]),
        "team1": teams[0] if teams else "",
        "team2": teams[1] if len(teams) > 1 else "",
        "team_type": info.get("team_type"),
        "venue_raw": info.get("venue"),
        "city": info.get("city"),
        "event_name": event.get("name") if isinstance(event, dict) else None,
        "match_number": event.get("match_number") if isinstance(event, dict) else None,
        "toss_winner": (info.get("toss") or {}).get("winner"),
        "toss_decision": (info.get("toss") or {}).get("decision"),
        "winner": outcome.get("winner"),
        "outcome_result": outcome.get("result"),
        "eliminator": outcome.get("eliminator"),
        "method": outcome.get("method"),
        "overs": info.get("overs"),
    }
    xi = []
    for team, names in (info.get("players") or {}).items():
        for slot, name in enumerate(names):
            xi.append(
                {
                    "match_id": mid,
                    "team": team,
                    "player_name": name,
                    "registry_id": reg.get(name),
                    "xi_slot": slot,
                }
            )
    return row, xi


def run(fmt: str) -> None:
    paths = sorted(FORMAT_DIRS[fmt].glob("*.json"))
    rows: list[dict] = []
    xis: list[dict] = []
    for p in paths:
        try:
            r, x = extract_info(p)
        except Exception as exc:  # noqa: BLE001 - report and continue
            print(f"skip {p.name}: {exc}")
            continue
        rows.append(r)
        for e in x:
            e["gender"] = r["gender"]
        xis.extend(x)
    info = pd.DataFrame(rows)
    xi = pd.DataFrame(xis)
    for gender in ("male", "female"):
        out = INTERIM / fmt / gender
        if not out.exists():
            continue
        gi = info[info["gender"] == gender].drop(columns=["gender"])
        gx = xi[xi["gender"] == gender].drop(columns=["gender"])
        gi.to_parquet(out / "match_info.parquet", index=False)
        gx.to_parquet(out / "playing_xi.parquet", index=False)
        print(f"[{fmt}/{gender}] match_info={len(gi)} playing_xi={len(gx)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="t20", choices=list(FORMAT_DIRS))
    run(ap.parse_args().format)
