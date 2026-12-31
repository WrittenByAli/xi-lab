"""The outcome ratings: no look-ahead, shrinkage, opponent adjustment, and the card files."""

# ruff: noqa: N812

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.models.ball import ratings as R
from ml.simulate import cards, engine

SMALL = R.RatingConfig()


def _tables(months: int = 6, seed: int = 0, balls_per_innings: int = 120):
    """Two sides of 11 meeting twice a month. A0 hits sixes; B10 takes wickets."""
    rng = np.random.default_rng(seed)
    names = {t: [f"{t}{i}" for i in range(11)] for t in "AB"}
    b, m, x, inn = [], [], [], []
    for k in range(2 * months):
        mid = f"m{k}"
        date = pd.Timestamp("2019-01-10") + pd.DateOffset(months=k // 2, days=10 * (k % 2))
        m.append((mid, date, "ground", True))
        for t in "AB":
            x += [(mid, t, p, i) for i, p in enumerate(names[t])]
        for i, (bat, bowl) in enumerate((("A", "B"), ("B", "A")), start=1):
            inn.append((mid, i, bat, bowl))
            for d in range(balls_per_innings):
                batter, bowler = names[bat][d % 8], names[bowl][6 + (d // 6) % 5]
                p = np.array([0.33, 0.37, 0.07, 0.01, 0.10, 0.05, 0.05, 0.015, 0.005])
                p[5] *= 3 if batter == "A0" else 1
                p[6] *= 3 if bowler == "B10" else 1
                c = R.OUTCOMES[rng.choice(9, p=p / p.sum())]
                rrr = 8.0 if i == 2 else np.nan
                b.append((mid, i, d // 6, batter, bowler, min(d // 20, 9), rrr, c))
    return (
        pd.DataFrame(b, columns=["match_id", "innings_no", "over", "batter_id", "bowler_id",
                                 "wkts_before", "rrr_before", "outcome_class"]),
        pd.DataFrame(m, columns=["match_id", "date", "venue_id", "is_international"]),
        pd.DataFrame(x, columns=["match_id", "team", "player_name", "xi_slot"]),
        pd.DataFrame(inn, columns=["match_id", "innings_no", "batting_team", "bowling_team"]),
    )  # fmt: skip


def _fit(tables, want):
    b = R.load_balls(*tables, "2019-07-01")
    return b, R.fit(b, SMALL, "2019-03-01", want=want, n_outer=1)[2]


def test_ratings_ignore_everything_from_their_own_month_on():
    """Rewrite every ball from April on: ratings as of April must not move at all."""
    tables = _tables()
    b, before = _fit(tables, [3, 4])
    balls, matches = tables[0].copy(), tables[1]
    late = balls["match_id"].isin(matches.loc[matches["date"] >= "2019-04-01", "match_id"])
    balls.loc[late, "outcome_class"] = "6"
    _, after = _fit((balls, *tables[1:]), [3, 4])
    for f in ("bat", "bowl", "venue", "slot", "bowl_per_match", "team_bat", "team_bowl"):
        np.testing.assert_array_equal(getattr(before[3], f), getattr(after[3], f))
    # The test can fail: May's ratings do see April.
    assert not np.array_equal(before[4].bat, after[4].bat)


def test_ratings_find_the_hitter_and_the_wicket_taker():
    b, asof = _fit(_tables(), [6])
    a, code = asof[6], {p: i for i, p in enumerate(b.players)}
    six, wicket = R.OUTCOMES.index("6"), R.OUTCOMES.index("wicket")
    assert a.bat[code["A0"], 1, six] == a.bat[: code["B0"], 1, six].max()
    assert a.bowl[code["B10"], 1, wicket] == a.bowl[:, 1, wicket].max()
    # Shrunk: nowhere near the true log(3).
    assert 0.05 < a.bat[code["A0"], 1, six] < np.log(3)


def test_loading_rejects_nothing_silently():
    b = R.load_balls(*_tables(), "2019-04-01")
    assert b.months[-1] == pd.Timestamp("2019-04-01")
    assert b.month.max() == 2  # March is the last month with balls


@pytest.fixture
def ratings_file(tmp_path, monkeypatch):
    bat = np.zeros((3, 3, 9), dtype=np.float32)
    bat[0, :, 5] = 0.5  # "star" hits more sixes
    bat[2, :, 6] = 0.3  # unknown players get out more
    np.savez_compressed(
        tmp_path / "outcome_ratings_t20_male.npz",
        players=np.array(["star", "bowler"]),
        bat=bat,
        bowl=np.zeros((3, 3, 9), dtype=np.float32),
        per_match=np.array([0.0, 22.0, 0.0], dtype=np.float32),
        venues=np.array(["small_ground"]),
        venue=np.array([[0, 0, 0, 0, 0, 0.4, 0, 0, 0]], dtype=np.float32),
    )
    monkeypatch.setenv("XILAB_OUTCOME_RATINGS_DIR", str(tmp_path))
    return tmp_path


def _build(pid, **ctx):
    player = {"player_id": pid, "bowl_type": "leg"}
    return cards.build_cards(player, None, cards.CardContext(fmt="t20", **ctx))


def test_cards_use_the_ratings(ratings_file):
    league = engine.LEAGUE_PROBS["middle"]
    bat, bowl = _build("star")
    assert bat.probs_by_phase["middle"][5] > league[5] * 1.4
    np.testing.assert_allclose(bowl.probs_by_phase["middle"], league, rtol=1e-6)
    assert _build("bowler")[1].workload == 22.0
    assert _build("nobody")[0].probs_by_phase["middle"][6] > league[6]


def test_ground_counts_once_and_pitch_counts_once(ratings_file):
    """The ground is on the batting card only, the pitch preset on the bowling card only:
    the engine multiplies the two cards, so having either on both would square it."""
    plain, ground = _build("bowler"), _build("bowler", venue_id="small_ground")
    assert ground[0].probs_by_phase["death"][5] > plain[0].probs_by_phase["death"][5]
    np.testing.assert_array_equal(
        ground[1].probs_by_phase["death"], plain[1].probs_by_phase["death"]
    )
    turning = _build("bowler", pitch_condition="spin_friendly")
    np.testing.assert_array_equal(
        turning[0].probs_by_phase["middle"], plain[0].probs_by_phase["middle"]
    )
    assert turning[1].probs_by_phase["middle"][6] > plain[1].probs_by_phase["middle"][6] * 1.1
