"""Check the XI objective against real 2024-25 matches (never 2026 on).

For every international and league T20 with an as-of squad (ml/experiments/xi_data.py):

(a) overlap: how many of the selector's 11 the real selectors fielded, against the
    old rating-sum objective and simple baselines;
(b) bowling: overs in the plan that went to the bowlers who really bowled them, on
    the real XI, so only the plan is judged;
(c) results: does the difference in XI value between the two real XIs separate
    winners from losers better than the old objective's difference?

    python -m ml.experiments.xi_validate --gender male --from 2024 --to 2025
"""

from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from ml.experiments.xi_data import OUT
from ml.optimize import selector as sel
from ml.optimize.player_value import value_params, value_rates

KEY = ["match_id", "team"]


def options(g: pd.DataFrame) -> list[sel.PlayerOption]:
    return [
        sel.PlayerOption(
            r.player_id,
            r.player_id,
            r.role if isinstance(r.role, str) else "pure_bat",
            0.5 if np.isnan(r.bat_rating) else r.bat_rating,
            -50.0 if np.isnan(r.bowl_rating) else r.bowl_rating,
            r.is_keeper,
            bat_value=r.bat_value,
            bowl_value=r.bowl_value,
            bat_pos=r.usual_pos,
            overs=0.0 if np.isnan(r.overs) else r.overs,
            trust=r.trust,
        )
        for r in g.itertuples(index=False)
    ]


class OldObjective(sel._Objective):
    """The rating sum used before: normalised bat + bowl per player, 5 bowling
    roles of which 4 front-line, one keeper."""

    def __init__(self, squad, max_overseas):
        super().__init__(squad, max_overseas)
        ps = self.players
        self.score = np.array(
            [sel._norm_bat(p.bat_rating) + sel._norm_bowl(p.bowl_rating) for p in ps]
        )
        front = np.array([p.role in ("pure_bowl", "bowl_allrounder") for p in ps])
        bowl = front | np.array([p.role == "bat_allrounder" for p in ps])
        keep = np.array([p.is_keeper for p in ps])
        self.rules = [(f, min(k, int(f.sum()))) for f, k in ((keep, 1), (bowl, 5), (front, 4))]

    def __call__(self, xis):
        v = self.score[xis].sum(axis=1)
        for flag, need in self.rules:
            v = v - 1e3 * np.maximum(need - flag[xis].sum(axis=1), 0)
        return v


def pick(obj) -> set[str]:
    n = len(obj.players)
    starts = [np.random.default_rng(s).permutation(n)[:11] for s in range(3)]
    best = max((obj.climb(s) for s in starts), key=lambda t: t[1])[0]
    return {obj.players[i].player_id for i in best}


def old_plan(xi) -> dict[str, int]:
    front = ("bowl_allrounder", "pure_bowl")
    b = [p for p in xi if p.role in (*front, "bat_allrounder")]
    if len(b) < 5:
        b += sorted((p for p in xi if p not in b), key=lambda p: -p.bowl_rating)[: 5 - len(b)]
    b.sort(key=lambda p: (p.role in front, p.bowl_rating), reverse=True)
    return {p.player_id: 4 for p in b[:5]}


def boot(x, groups=None, n=2000, seed=0):
    """Mean and 95% interval, resampling whole matches."""
    x, groups = np.asarray(x, float), np.asarray(groups)
    x, groups = x[~np.isnan(x)], groups[~np.isnan(x)]
    g = pd.Series(x).groupby(groups).agg(["sum", "size"]).to_numpy()
    i = np.random.default_rng(seed).integers(0, len(g), (n, len(g)))
    m = g[i, 0].sum(axis=1) / g[i, 1].sum(axis=1)
    return [round(float(v), 3) for v in (x.mean(), *np.percentile(m, [2.5, 97.5]))]


def auc(d, y):
    r = pd.Series(d).rank().to_numpy()
    n1 = y.sum()
    return (r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1))


def prepare(gender: str, lo: int, hi: int) -> pd.DataFrame:
    p = pd.read_parquet(OUT / f"panel_{gender}.parquet")
    p = p[p["date"].dt.year.between(lo, hi)].copy()
    p["bat_value"], p["bowl_value"] = value_rates(p, value_params(gender))
    p["usual_pos"] = p["bat_pos"].fillna(9.0)
    return p


def xi_values(p: pd.DataFrame) -> pd.DataFrame:
    """Old and new objective for the XI each side really fielded."""
    rows = []
    for (mid, team), g in p[p["selected"]].groupby(KEY, sort=False):
        if len(g) != 11:
            continue
        ps = options(g)
        full = np.arange(11)[None]
        rows.append(
            {
                "match_id": mid,
                "team": team,
                "won": g["won"].iloc[0],
                "intl": g["intl"].iloc[0],
                "date": g["date"].iloc[0],
                "new": sel._Objective(ps, 11)(full)[0],
                "new_no_trust": sel._Objective(ps, 11, trust_runs=0)(full)[0],
                "old": sum(sel._norm_bat(q.bat_rating) + sel._norm_bowl(q.bowl_rating) for q in ps),
                "trust": g["trust"].sum(),
            }
        )
    v = pd.DataFrame(rows)
    v = v.merge(v, on="match_id", suffixes=("", "_b"))
    return v[(v["team"] < v["team_b"]) & v["won"].notna()]


def results(v: pd.DataFrame) -> dict:
    y = v["won"].to_numpy()
    rng = np.random.default_rng(0)
    idx = rng.integers(0, len(v), (1000, len(v)))
    cols = ["old", "new", "new_no_trust", "trust"]
    d = {c: (v[c] - v[c + "_b"]).to_numpy() for c in cols}
    b = {c: np.array([auc(d[c][i], y[i]) for i in idx]) for c in cols}
    out: dict = {
        c: [round(float(x), 3) for x in (auc(d[c], y), *np.percentile(b[c], [2.5, 97.5]))]
        for c in cols
    }
    for c in ("new", "new_no_trust"):
        lo, hi = np.percentile(b[c] - b["old"], [2.5, 97.5])
        out[f"{c}_minus_old"] = [round(float(x), 3) for x in (out[c][0] - out["old"][0], lo, hi)]
    out["n"] = len(v)
    out["accuracy_new_no_trust"], out["accuracy_old"] = (
        round(float(((d[c] > 0) == y).mean()), 3) for c in ("new_no_trust", "old")
    )
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gender", default="male")
    ap.add_argument("--from", dest="lo", type=int, default=2024)
    ap.add_argument("--to", dest="hi", type=int, default=2025)
    ap.add_argument("--every", type=int, default=1, help="use every k-th match")
    ap.add_argument("--trust", type=float, nargs="*", default=[sel._TRUST_RUNS])
    a = ap.parse_args()
    p = prepare(a.gender, a.lo, a.hi)
    if a.every > 1:
        keep = p["match_id"].drop_duplicates().iloc[:: a.every]
        p = p[p["match_id"].isin(keep)]
    rows, plans = [], []
    everyone, p = p, p[p["in_squad"]]
    for (mid, team), g in p.groupby(KEY, sort=False):
        real = set(g.loc[g["selected"], "player_id"])
        ps = options(g)
        row = {
            "match_id": mid,
            "team": team,
            "intl": g["intl"].iloc[0],
            "squad": len(g),
            "known": len(real),
        }
        row["old"] = len(pick(OldObjective(ps, 11)) & real)
        for t in a.trust:
            row[f"new_t{t:g}"] = len(pick(sel._Objective(ps, 11, trust_runs=t)) & real)
        rank = g.sort_values(["matches", "player_id"], ascending=[False, True])
        row["most_capped"] = int(rank["selected"].head(11).sum())
        row["most_trusted"] = int(
            g.sort_values("trust", ascending=False)["selected"].head(11).sum()
        )
        row["last_xi_ish"] = int(
            g.sort_values(["days_since", "trust"], ascending=[True, False])["selected"]
            .head(11)
            .sum()
        )
        row["random"] = 11 * len(real) / len(g)
        rows.append(row)
        ov = dict(zip(g["player_id"], g["overs_real"], strict=True))
        if len(real) == 11 and sum(ov.values()) >= 18:
            xi = [q for q in ps if q.player_id in real]
            tot = sum(ov.values())
            r = {"match_id": mid, "intl": row["intl"]}
            for nm, plan in (("old", old_plan(xi)), ("new", sel.suggest_bowling_plan(xi))):
                r[nm] = sum(min(ov[k], n) for k, n in plan.items()) / tot
            plans.append(r)
    r, q = pd.DataFrame(rows), pd.DataFrame(plans)
    out = {"gender": a.gender, "years": [a.lo, a.hi], "min_batters": sel._MIN_BATTERS}
    for label, mask in (("international", r["intl"]), ("league", ~r["intl"])):
        d = r[mask]
        cols = [c for c in d.columns if c not in ("match_id", "team", "intl")]
        out[f"overlap_{label}"] = {
            "team_matches": len(d),
            **{c: boot(d[c], d["match_id"]) for c in cols},
        }
        nm = [c for c in cols if c.startswith("new")][-1]
        out[f"overlap_{label}"]["new_minus_old"] = boot(d[nm] - d["old"], d["match_id"])
        out[f"overlap_{label}"]["new_minus_most_capped"] = boot(
            d[nm] - d["most_capped"], d["match_id"]
        )
        e = q[q["intl"] == mask[mask].iloc[0]] if label == "international" else q[~q["intl"]]
        out[f"overs_share_{label}"] = {
            "n": len(e),
            "old": boot(e["old"], e["match_id"]),
            "new": boot(e["new"], e["match_id"]),
            "new_minus_old": boot(e["new"] - e["old"], e["match_id"]),
        }
    v = xi_values(everyone)
    out["result_auc_international"] = results(v[v["intl"]])
    out["result_auc_league"] = results(v[~v["intl"]])
    print(
        json.dumps(out, indent=1)
        .replace("[\n   ", "[")
        .replace(",\n   ", ", ")
        .replace("\n  ]", "]")
    )
    (OUT / f"validate_{a.gender}_{a.lo}_{a.hi}.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
