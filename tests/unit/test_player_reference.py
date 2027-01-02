"""The player table (data/reference/player_meta.csv) and how squads are built from it.

The table is in Git, so these run without the match data.
"""

from __future__ import annotations

import pandas as pd
import pytest

from backend.app.main import app  # noqa: F401  (imports the routers in the app's order)
from backend.app.routers import player, publish, teams
from backend.app.services import artifacts
from ml.ingest.schemas import PlayerMetaSchema

INFO = artifacts.player_info


@pytest.fixture(scope="module")
def table() -> pd.DataFrame:
    return artifacts.player_meta()


def test_table_is_valid(table):
    PlayerMetaSchema.validate(table)
    assert set(table["gender"].dropna()) <= {"male", "female"}


# The site once showed every one of these under another player's name.
@pytest.mark.parametrize(
    ("scorecard", "gender", "name"),
    [
        ("SE Rutherford", "male", "Sherfane Rutherford"),
        ("SO Hetmyer", "male", "Shimron Hetmyer"),
        ("PWH de Silva", "male", "Wanindu Hasaranga"),
        ("DM de Silva", "male", "Dhananjaya de Silva"),
        ("PHKD Mendis", "male", "Kamindu Mendis"),
        ("BKG Mendis", "male", "Kusal Mendis"),
        ("AGS Gous", "male", "Andries Gous"),
        ("HV Patel", "male", "Harshal Patel"),
        ("RD Chahar", "male", "Rahul Chahar"),
        ("S Arora", "male", "Salil Arora"),
        ("RK Singh", "male", "Rinku Singh"),
        ("HK Matthews", "female", "Hayley Matthews"),
        ("SR Taylor", "female", "Stafanie Taylor"),
        ("SA Campbelle", "female", "Shemaine Campbelle"),
        ("SR Patil", "female", "Shreyanka Patil"),
        ("DB Sharma", "female", "Deepti Sharma"),
        ("RP Yadav", "female", "Radha Yadav"),
        ("N de Klerk", "female", "Nadine de Klerk"),
        ("AC Jayangani", "female", "Chamari Athapaththu"),
        ("ER Oza", "female", "Esha Oza"),
    ],
)
def test_players_have_their_own_names(scorecard, gender, name):
    assert INFO(scorecard, gender)["name"] == name


@pytest.mark.parametrize(
    ("scorecard", "gender", "bowl_type"),
    [
        ("HK Matthews", "female", "off"),
        ("CL Tryon", "female", "left_orth"),
        ("Tuba Hassan", "female", "leg"),
        ("Marufa Akter", "female", "pace"),
        ("Usman Tariq", "male", "off"),
        ("Saim Ayub", "male", "off"),
        ("CV Varun", "male", "leg"),
        ("SK Springer", "male", "pace"),
    ],
)
def test_spin_and_pace_bowlers_are_told_apart(scorecard, gender, bowl_type):
    assert INFO(scorecard, gender)["bowl_type"] == bowl_type


def test_keepers_are_marked():
    keepers = [
        ("AE Jones", "female"),
        ("SA Campbelle", "female"),
        ("IC Gaze", "female"),
        ("S Jafta", "female"),
        ("Usman Khan", "male"),
        ("JM Sharma", "male"),
    ]
    assert [p for p, g in keepers if not INFO(p, g)["is_keeper"]] == []
    assert not INFO("GD Phillips", "male")["is_keeper"]  # bowls off spin and no longer keeps


def test_a_man_and_a_woman_can_share_a_scorecard_name():
    assert INFO("SR Taylor", "female")["name"] == "Stafanie Taylor"
    assert INFO("SR Taylor", "male") == {}  # Steven Taylor, shown as "SR Taylor"
    assert INFO("nobody at all", "male") == {}


@pytest.mark.parametrize(
    ("role", "keeps", "bowl_type", "expected"),
    [
        ("pure_bat", True, "none", "keeper_bat"),
        ("bat_allrounder", True, "none", "keeper_bat"),
        ("bat_allrounder", True, "off", "bat_allrounder"),
        ("keeper_bat", False, "unknown", "pure_bat"),
        ("keeper_bat", False, "off", "bat_allrounder"),
        ("pure_bowl", False, "pace", "pure_bowl"),
    ],
)
def test_role_agrees_with_the_keeper_flag(role, keeps, bowl_type, expected):
    p = {"role": role, "is_keeper": keeps, "bowl_type": bowl_type}
    assert teams._role_for(p) == expected


LINEUPS = pd.DataFrame(
    [
        ("m1", "Alpha", "A Khan"),
        ("m1", "Alpha", "AB Khan"),
        ("m1", "Alpha", "C Roy"),
        ("m1", "Beta", "A Khan"),
    ],
    columns=["match_id", "team", "player_id"],
)
NAMES = {"A Khan": "Ali Khan", "AB Khan": "Ali Khan"}


@pytest.fixture
def two_alis(monkeypatch):
    """Two players of one team called Ali Khan, in a tiny set of line-ups."""
    matches = pd.DataFrame({"match_id": ["m1"], "date": [pd.Timestamp("2026-12-01")]})
    monkeypatch.setattr(teams, "_load_matches", lambda *_: matches)
    monkeypatch.setattr(teams, "_load_lineups", lambda *_: LINEUPS)
    monkeypatch.setattr(teams, "load_ratings", lambda *_: {})
    monkeypatch.setattr(artifacts, "lineups", lambda *_: LINEUPS)
    monkeypatch.setattr(artifacts, "cached_file", lambda _key, path, build, _label: build(path))
    info = {p: {"name": n} for p, n in NAMES.items()}
    monkeypatch.setattr(artifacts, "player_info", lambda pid, _gender: info.get(pid, {}))


def test_team_mates_with_one_name_are_told_apart_and_can_be_published(two_alis):
    names = {p["name"] for p in teams.get_squad("Alpha")["players"]}
    assert names == {"Ali Khan (A Khan)", "Ali Khan (AB Khan)", "C Roy"}
    roster = publish._roster("t20", "male")
    assert names <= roster["Alpha"]  # a team can be published as it is shown
    assert roster["Beta"] == {"Ali Khan"}
    assert [p["name"] for p in teams.get_squad("Beta")["players"]] == ["Ali Khan"]


def test_players_missing_from_the_table_are_unknown_not_non_bowlers(two_alis):
    (roy,) = [p for p in teams.get_squad("Alpha")["players"] if p["name"] == "C Roy"]
    assert (roy["bat_hand"], roy["bowl_type"]) == ("unknown", "unknown")


def test_search_puts_rated_players_first_and_drops_their_unused_doubles(monkeypatch):
    found = pd.DataFrame(
        {
            "player_id": ["Cameron Green", "C Green", "CT Green"],
            "name": ["Cameron Green", "Cameron Green", "Chris Greenwood"],
            "is_keeper": [False, False, False],
        }
    )
    monkeypatch.setattr(player, "load_player_meta", lambda: found)
    monkeypatch.setattr(player, "load_ratings", lambda g: {"C Green": {}} if g == "male" else {})
    assert [p["player_id"] for p in player.search_players("green", 20)] == ["C Green", "CT Green"]
