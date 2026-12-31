"""Overlap with the real selectors for the whole pipeline, simulator included.

As xi_validate.py (a), but each pick also goes through the swap search, against the
opponent's most-capped XI (what the API uses) and with simulator ratings as of the
match's month. Sampled, because each pick costs about a hundred simulations.

    python -m ml.experiments.xi_pipeline --from 2022 --to 2023 --n 120 --weights 0 0.0025 0.005 0.01
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from ml.experiments import sim_eval, sim_ratings
from ml.experiments.sim_data import month_start
from ml.experiments.xi_data import OUT
from ml.experiments.xi_validate import KEY, OldObjective, boot, options, prepare
from ml.models.ball import ratings
from ml.optimize import selector as sel
from ml.simulate import engine

FIT_END = "2023-01-01"


def fixtures(lo: int, hi: int, n: int, seed: int) -> pd.DataFrame:
    p = prepare("male", lo, hi)
    p = p[p["in_squad"]]
    both = p.groupby("match_id")["team"].nunique()
    known = p[p["selected"]].groupby("match_id").size()
    ids = both.index[(both == 2) & (known.reindex(both.index) >= 18)]
    pick = np.random.default_rng(seed).choice(np.sort(ids), min(n, len(ids)), replace=False)
    return p[p["match_id"].isin(pick)]


def asof_cards(p: pd.DataFrame) -> tuple[dict, dict]:
    """(match, player) -> (batting effects, bowling effects, balls bowled per match)."""
    b = sim_ratings.data("2026-01-01")
    code = {x: i for i, x in enumerate(b.players)}
    months = {d: int(np.searchsorted(b.months, month_start(d))) for d in p["date"].unique()}
    sit, _pri, asof, *_ = ratings.fit(b, ratings.RatingConfig(), FIT_END, want=set(months.values()))
    out = {}
    for r in p[["match_id", "date", "player_id"]].itertuples(index=False):
        a, i = asof[months[np.datetime64(r.date)]], code[r.player_id]
        out[r.match_id, r.player_id] = (
            a.batting(np.array([i]))[0],
            a.bowling(np.array([i]))[0],
            a.bowl_per_match[i],
        )
    return out, ratings.situation_for_engine(sit, engine.LEAGUE_PROBS)


def evaluator(mid, squad, opponent, eff):
    kw = {"phases": sim_eval.PHASES, "phase_names": sim_eval.NAMES}

    def side(ids):
        e = [eff[mid, i] for i in ids]
        bat = [
            engine.BattingCard(i, c)
            for i, c in zip(ids, sim_eval.cards(np.stack([x[0] for x in e])), strict=True)
        ]
        rec = {"per_match": np.array([x[2] for x in e])}
        return bat, sim_eval.attack_of(rec, sim_eval.cards(np.stack([x[1] for x in e])), 0.25, 5)

    obat, obowl = side(opponent)
    memo = {}

    def play(xi, n, seed):
        key = (frozenset(p.player_id for p in xi), n, seed)
        if key not in memo:
            bat, bowl = side(sel.suggest_batting_order(xi))
            first = engine.simulate_match(
                engine.MatchContext(bat, obowl, 20, **kw), obat, bowl, n // 2, seed
            )
            second = engine.simulate_match(
                engine.MatchContext(obat, bowl, 20, **kw), bat, obowl, n // 2, seed + 2
            )
            a = first["team1_win_prob"] + 0.5 * first["tie_prob"]
            memo[key] = 0.5 * (a + 1 - second["team1_win_prob"] - 0.5 * second["tie_prob"])
        return memo[key]

    def fn(xi, n=1000):
        return play(xi, n, 0)

    fn.final = lambda xi, n: play(xi, n, 1_000_003)
    fn.play = play
    # attack_of() names bowlers by their place in the list.
    fn.attack = lambda xi: [
        xi[int(c.player_id)].player_id for c in side([p.player_id for p in xi])[1]
    ]
    return fn


def one(job):
    mid, team, g, opp, eff, sit, weights, frontline = job
    situation = engine.Situation(**sit)
    engine.load_situation = lambda: situation
    ps = options(g)
    real = set(g.loc[g["selected"], "player_id"])
    fn = evaluator(mid, ps, opp, eff)

    def hit(xi):
        return len({p.player_id for p in xi} & real)

    row = {"match_id": mid, "team": team, "intl": bool(g["intl"].iloc[0])}
    # The old pipeline: 30 best rating sums, the simulator picks among them.
    old = OldObjective(ps, 11)
    top, _ = max(
        (old.climb(np.random.default_rng(s).permutation(len(ps))[:11]) for s in range(3)),
        key=lambda t: t[1],
    )
    near = np.unique(np.sort(np.vstack([top[None], old.swaps(top)]), axis=1), axis=0)
    near = near[np.argsort(-old(near), kind="stable")][:30]
    xis = [[old.players[i] for i in r] for r in near]
    old_xi = max(xis, key=lambda x: fn(x, 400))
    row["old"] = hit(old_xi)

    def play_again(xi):
        return fn.play(xi, 4000, 77)

    row["most_capped"] = int(
        g.sort_values(["matches", "player_id"], ascending=[False, True])["selected"].head(11).sum()
    )
    # The simulator's attack as a bowling plan, on the XI that really played.
    overs = dict(zip(g["player_id"], g["overs_real"], strict=True))
    xi = [p for p in ps if p.player_id in real]
    if len(xi) == 11 and sum(overs.values()) >= 18:
        for name, attack in (("plan_usage", None), ("plan_simulated", fn.attack(xi))):
            plan = sel.suggest_bowling_plan(xi, attack=attack)
            row[name] = sum(min(overs[k], n) for k, n in plan.items()) / sum(overs.values())
    for rules in frontline:
        sel._MIN_FRONTLINE = rules
        start = sel.generate_candidate_xis(ps, 1, 11)[0]
        obj = sel._Objective(ps, 11)
        row[f"objective_f{rules}"] = hit(start)
        for w, gain in weights:
            sel._WIN_PER_RUN, sel._MIN_GAIN = w, gain
            xi = sel.refine_by_simulation(start, fn, obj, 30)[0]
            row[f"new_f{rules}_w{w:g}_g{gain:g}"] = hit(xi)
            row[f"wp_f{rules}_w{w:g}_g{gain:g}"] = play_again(xi)
    row["wp_old"] = play_again(old_xi)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="lo", type=int, default=2024)
    ap.add_argument("--to", dest="hi", type=int, default=2025)
    ap.add_argument("--n", type=int, default=100, help="matches")
    ap.add_argument("--weights", type=float, nargs="*", default=[sel._WIN_PER_RUN])
    ap.add_argument("--gains", type=float, nargs="*", default=[sel._MIN_GAIN])
    ap.add_argument("--frontline", type=int, nargs="*", default=[sel._MIN_FRONTLINE])
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    settings = [(w, g) for w in a.weights for g in a.gains]
    p = fixtures(a.lo, a.hi, a.n, a.seed)
    eff, sit = asof_cards(p)
    jobs = []
    top = {
        k: g.sort_values(["matches", "player_id"], ascending=[False, True])["player_id"]
        .head(11)
        .tolist()
        for k, g in p.groupby(KEY)
    }
    for (mid, team), g in p.groupby(KEY):
        opp = next(v for (m, t), v in top.items() if m == mid and t != team)
        mine = {(mid, i): eff[mid, i] for i in [*g["player_id"], *opp]}
        jobs.append((mid, team, g, opp, mine, sit, settings, a.frontline))
    with ProcessPoolExecutor(a.jobs) as ex:
        r = pd.DataFrame(ex.map(one, jobs))
    cols = [c for c in r.columns if c not in ("match_id", "team", "intl")]
    out = {
        "years": [a.lo, a.hi],
        "team_matches": len(r),
        **{c: boot(r[c], r["match_id"]) for c in cols},
    }
    out["plans_n"] = int(r["plan_usage"].notna().sum())
    for c in cols:
        if c.startswith(("new", "wp_f")):
            base = "old" if c.startswith("new") else "wp_old"
            out[f"{c}_minus_old"] = boot(r[c] - r[base], r["match_id"])
    print(
        json.dumps(out, indent=1).replace("[\n  ", "[").replace(",\n  ", ", ").replace("\n ]", "]")
    )
    (OUT / f"pipeline_{a.lo}_{a.hi}.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
