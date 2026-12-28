"""Teams the data source withholds get a reason, not "unknown team" (regression)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.app.routers import match, teams


def test_withheld_note_matches_afghanistan_only():
    assert teams.withheld_note(" afghanistan ") == teams.WITHHELD_NOTE
    assert "cricsheet.org/withheld-matches" in teams.WITHHELD_NOTE
    assert teams.withheld_note("India") is None


def test_match_lookup_explains_withheld_team(monkeypatch):
    def missing(*a, **k):
        raise HTTPException(404, "Team 'Afghanistan' not found in recent male t20 data")

    monkeypatch.setattr(match, "get_squad", missing)
    with pytest.raises(HTTPException) as exc:
        match._squad("Afghanistan", "team", "t20", "male", 18)
    assert exc.value.status_code == 404
    assert exc.value.detail == teams.WITHHELD_NOTE


def test_match_lookup_still_names_unknown_teams(monkeypatch):
    def missing(*a, **k):
        raise HTTPException(404, "Team 'Atlantis' not found in recent male t20 data")

    monkeypatch.setattr(match, "get_squad", missing)
    with pytest.raises(HTTPException) as exc:
        match._squad("Atlantis", "opponent", "t20", "male", 18)
    assert exc.value.detail.startswith("Unknown opponent 'Atlantis'")
