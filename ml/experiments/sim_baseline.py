"""The simulator as it was before this work, re-scored on every 2023-2025 match.

`old_innings` is the previous engine, kept here unchanged in behaviour (one batter at a time,
11 wickets, bat and bowl vectors averaged, round-robin bowling, one median over for all
simulations) so before and after are compared on the same matches and the same inputs.

    python ml/experiments/sim_baseline.py            # build LightGBM cards, then score
"""

from __future__ import annotations

import pickle
import time

import numpy as np
import pandas as pd

from ml.experiments.common import ROOT
from ml.experiments.sim_data import CACHE, load, month_start
from ml.experiments.sim_eval import NAMES, PHASES, summarise
from ml.models.ball.train import BATTER_SNAPSHOT_FEATURES as BAT_F
from ml.models.ball.train import BOWLER_SNAPSHOT_FEATURES as BOWL_F
from ml.simulate.cards import _encode, _phase_situation, load_ball_model

BOWL_ROLES = ("pure_bowl", "bowl_allrounder", "bat_allrounder")
RUNS = np.array([0, 1, 2, 3, 4, 6, 0, 1, 1])


def _asof(path: str, cols: list[str], players: set[str]) -> dict:
    df = pd.read_parquet(ROOT / path, columns=["player_id", "snapshot_month", *cols])
    df = df[df["player_id"].isin(players) & (df["snapshot_month"] < "2026-01-01")]
    df = df.sort_values("snapshot_month")
    return {
        p: (g["snapshot_month"].to_numpy(), g[cols].to_dict("records"))
        for p, g in df.groupby("player_id", sort=False)
    }


def _at(idx: dict, pid: str, month) -> dict:
    if pid not in idx:
        return {}
    months, rows = idx[pid]
    i = np.searchsorted(months, np.datetime64(month), side="right") - 1
    return rows[i] if i >= 0 else {}


def build() -> None:
    matches = load()
    players = {p for m in matches for x in m.xi.values() for p in x}
    snaps = _asof("data/processed/snapshots/t20/male/snapshots.parquet",
                  [*BAT_F, *BOWL_F, "bat_hand", "bowl_type"], players)  # fmt: skip
    rates = _asof("data/processed/models/ability/male/ratings.parquet",
                  ["bat_rating", "bowl_rating", "role"], players)  # fmt: skip
    bundle = load_ball_model("t20", "male")
    assert bundle is not None
    rows, out = [], {}

    def add(situation, batter, bowler, hand, kind, venue):
        r = [situation[c] for c in bundle.features[:8]]
        r += [batter.get(c, np.nan) for c in BAT_F] + [bowler.get(c, np.nan) for c in BOWL_F]
        r += [_encode(bundle, "bat_hand", hand), _encode(bundle, "bowl_type", kind), venue]
        rows.append(r)

    for m in matches:
        mo = month_start(m.date)
        venue = _encode(bundle, "venue_id", m.venue)
        info: dict = {}
        for team, xi in m.xi.items():
            s = [_at(snaps, p, mo) for p in xi]
            f = pd.DataFrame(s, columns=[*BAT_F, *BOWL_F]).apply(pd.to_numeric, errors="coerce")
            rt = [_at(rates, p, mo) for p in xi]
            info[team] = {
                "snap": s, "avg": f.mean().to_dict(),
                "role": [r.get("role", "pure_bat") for r in rt],
                "bowl_rating": [r.get("bowl_rating", -50.0) for r in rt],
            }  # fmt: skip
        for team, opp in ((m.first, m.second), (m.second, m.first)):
            info[team]["start"] = len(rows)
            for ph in range(3):
                sit = {**_phase_situation("t20", ph, 3), "toss_bat_first": int(m.toss_bat)}
                o = info[opp]["avg"]
                for one in info[team]["snap"]:
                    hand = one.get("bat_hand")
                    add(sit, one, o, hand if isinstance(hand, str) else None, None, venue)
                for one in info[team]["snap"]:
                    kind = one.get("bowl_type")
                    add(sit, o, one, None, kind if isinstance(kind, str) else None, venue)
                add(sit, info[team]["avg"], o, None, None, venue)  # reference: average v average
        out[m.match_id] = {
            t: {k: i[k] for k in ("role", "bowl_rating", "start")} for t, i in info.items()
        }
    t = time.time()
    x = np.asarray(rows, dtype=np.float32)
    probs = np.concatenate(
        [bundle.booster.predict(x[i : i + 50000], num_threads=4) for i in range(0, len(x), 50000)]
    ).astype(np.float32)
    print("rows", len(x), "predict s", round(time.time() - t))
    for m in matches:
        for team, xi in m.xi.items():
            n, d = len(xi), out[m.match_id][team]
            block = probs[d.pop("start") :][: 3 * (2 * n + 1)].reshape(3, 2 * n + 1, 9)
            d["bat"] = block[:, :n].transpose(1, 0, 2)
            d["bowl"] = block[:, n : 2 * n].transpose(1, 0, 2)
            d["ref"] = block[:, 2 * n]
    with open(CACHE / "eval_lgb.pkl", "wb") as f:
        pickle.dump(out, f)


def old_innings(bat: np.ndarray, attack: list[np.ndarray], n: int, rng, target=None):
    """bat (batters, 3, 9); attack: up to 5 arrays (3, 9). Returns (scores, wickets)."""
    u = rng.random((160, n))
    score, legal, who = np.zeros(n, int), np.zeros(n, int), np.zeros(n, int)
    active, done, plan = np.ones(n, bool), [0] * len(attack), []
    for o in range(20):
        i = next((j % len(attack) for j in range(o, o + len(attack))
                  if done[j % len(attack)] < 4), 0)  # fmt: skip
        plan.append(i)
        done[i] += 1
    for t in range(160):
        if not active.any():
            break
        over = int(np.median(np.minimum(legal[active] // 6, 19)))
        ph = 0 if over < 6 else 1 if over < 16 else 2
        p = 0.5 * bat[np.minimum(who, len(bat) - 1), ph] + 0.5 * attack[plan[over]][ph]
        c = np.cumsum(p / p.sum(1, keepdims=True), axis=1)
        k = np.minimum((c < u[t][:, None]).sum(1), 8)
        score += RUNS[k] * active
        legal += active & (k < 7)
        who += active & (k == 6)
        active = active & (who < len(bat)) & (legal < 120)
        if target is not None:
            active &= score < target
    return score, who


def old_attack(side: dict, cards: np.ndarray, order: list[int]) -> list[np.ndarray]:
    """The previous pick: the first five bowling roles in list order, topped up by rating."""
    pick = [i for i in order if side["role"][i] in BOWL_ROLES][:5]
    rest = sorted((i for i in order if i not in pick), key=lambda i: -side["bowl_rating"][i])
    return [cards[i] for i in pick + rest[: 5 - len(pick)]]


def score(n_sims: int = 1000, listed: bool = False) -> pd.DataFrame:
    with open(CACHE / "eval_lgb.pkl", "rb") as f:
        data = pickle.load(f)
    rec = []
    for m in load():
        s = data[m.match_id]
        o = {
            t: [m.xi[t].index(p) for p in (m.listed[t] if listed else m.xi[t])][:11]
            for t in (m.first, m.second)
        }
        a, b = s[m.first], s[m.second]
        ia, ib = o[m.first], o[m.second]
        s1, w1 = old_innings(a["bat"][ia], old_attack(b, b["bowl"], ib), n_sims,
                             np.random.default_rng(0))  # fmt: skip
        s2, _ = old_innings(b["bat"][ib], old_attack(a, a["bowl"], ia), n_sims,
                            np.random.default_rng(1), s1 + 1)  # fmt: skip
        rec.append((m.match_id, m.date.year, m.y_first,
                    float(np.mean(s1 > s2) + 0.5 * np.mean(s1 == s2)),
                    s1.mean(), s1.std(), w1.mean()))  # fmt: skip
    cols = ["match_id", "year", "y", "p", "mean1", "sd1", "wkts1"]
    return pd.DataFrame(rec, columns=cols)


if __name__ == "__main__":
    print(NAMES, PHASES)
    if not (CACHE / "eval_lgb.pkl").exists():
        build()
    for listed in (False, True):
        path = CACHE / f"old_{'listed' if listed else 'asof'}.parquet"
        if not path.exists():
            score(listed=listed).to_parquet(path)
        df = pd.read_parquet(path)
        for lab, d in (("2023", df[df.year == 2023]), ("2024-25", df[df.year >= 2024])):
            summarise(f"old engine, {path.stem[4:]} order {lab}", d.y.to_numpy(), d.p.to_numpy())
        print(df[["mean1", "sd1", "wkts1"]].mean().round(2).to_dict())
