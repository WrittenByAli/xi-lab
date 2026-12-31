"""
Extended-data experiments for the frozen v2 recipe (matches before 2026 only).

1. Out of domain: v2 weights trained on the original leagues, applied to
   competitions that were never in the project's data.
   cold   - those competitions never enter any rating or count
   online - their earlier matches do, as they would in production
2. Does more data help: v2 rebuilt with the extended data, scored on the
   original 2023-2025 and 2020-2022 matches, paired against v2.

No hyper-parameter is changed anywhere in this file.

    python ml/experiments/ext_eval.py --gender male --part cold|online|elo   # tables
    python ml/experiments/ext_eval.py --gender male                          # report
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

from ml.experiments.common import CACHE, EXP_DIR, HOLDOUT_START, fold_metrics, record
from ml.experiments.ext_data import EXT
from ml.experiments.generalisation_v2 import calib, frame
from ml.experiments.match_v2 import CONF, VAL, fold_preds, paired, per_fold
from ml.models.match.features import ANTISYMMETRIC, FeatureConfig, build_features, build_match_table
from ml.models.match.model import fit_spec
from ml.models.match.ratings import RatingConfig, build_rating_features, prepare

MIN_TRAIN = 100  # training matches needed in each segment before a year is scored


def choice(gender: str) -> dict:
    return json.loads((EXP_DIR / f"choice_t20_{gender}_v2.json").read_text())


def load_ext(gender: str) -> tuple[dict, dict]:
    """Extended inputs before 2026, and match_id -> new-competition code ('' = original)."""
    d = EXT / "interim" / "t20" / gender
    t = {k: pd.read_parquet(d / f"{f}.parquet") for k, f in
         (("matches", "matches"), ("info", "match_info"), ("xi", "playing_xi"),
          ("balls", "balls"), ("innings", "innings"))}  # fmt: skip
    t["matches"]["date"] = pd.to_datetime(t["matches"]["date"])
    keep = set(t["matches"].loc[t["matches"]["date"] < HOLDOUT_START, "match_id"])
    t = {k: v[v["match_id"].isin(keep)].reset_index(drop=True) for k, v in t.items()}
    ext = t["info"].set_index("match_id")["ext"].fillna("").to_dict()
    return t, ext


def table(gender: str, part: str) -> pd.DataFrame:
    path = CACHE / f"ext_{gender}_{part}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    t0 = time.time()
    inp, ext = load_ext(gender)
    ch = choice(gender)
    if part == "elo":
        F = build_features(inp, FeatureConfig())[["match_id", "d_t_elo"]]  # K=32, 400 scale
    else:
        new = frozenset(k for k, v in ext.items() if v)
        skip = new if part == "cold" else frozenset()
        F = build_features(inp, FeatureConfig(**ch["feature_config"]), no_update=skip)
        mt = build_match_table(inp)
        isnew = mt["match_id"].isin(new).to_numpy()
        P = prepare(inp, inp["balls"], mt)
        del inp
        kw = {"learn": ~isnew, "rows_for": isnew} if part == "cold" else {}
        R, _ = build_rating_features(P, RatingConfig(**ch["rating_config"]), **kw)
        F = F.merge(R, on="match_id")
        F["intl"] = (F["team_type"] == "international").astype(float)
        F["ext"] = F["match_id"].map(ext)
    F.to_parquet(path, index=False)
    print(f"{gender} {part}: {time.time() - t0:.0f}s", flush=True)
    return F


def score(d: pd.DataFrame, p: str) -> dict:
    y, q = d["y"].to_numpy(), d[p].to_numpy()
    m = fold_metrics(y, q)
    # a tie at exactly 0.5 is half right, so an uninformed model scores 50%
    hit = np.where(q == 0.5, 0.5, (q > 0.5) == (y == 1))
    ix = np.random.default_rng(20260101).integers(0, len(y), (2000, len(y)))
    ci = [round(float(v), 4) for v in np.percentile(hit[ix].mean(1), [2.5, 97.5])]
    return {"n": m["n"], "accuracy": round(float(hit.mean()), 4), "accuracy_ci95": ci,
            "log_loss": m["log_loss"]}  # fmt: skip


def out_of_domain(gender: str) -> dict:
    spec = choice(gender)["models"]
    O = frame(gender)  # noqa: N806, E741 - the original v2 table, original leagues only
    cold, online = table(gender, "cold"), table(gender, "online")
    elo = table(gender, "elo").set_index("match_id")["d_t_elo"]
    cold = cold[(cold["ext"] != "") & cold["y"].notna()]
    online = online[(online["ext"] != "") & online["y"].notna()].set_index("match_id")
    out = []
    for yr, d in cold.groupby(cold["date"].dt.year):
        tr = O[O["y"].notna() & (O["date"] < f"{yr}-01-01")]
        if min((tr["intl"] == 1).sum(), (tr["intl"] == 0).sum()) < MIN_TRAIN:
            print(f"{yr}: {len(d)} matches skipped, too few earlier training matches")
            continue
        r = d[["match_id", "date", "ext", "y", "team_type"]].copy()
        o = online.loc[d["match_id"]].reset_index()
        assert (o["y"].to_numpy() == d["y"].to_numpy()).all()
        f = fit_spec(spec["pre_toss"], tr, ANTISYMMETRIC)
        fp = fit_spec(spec["post_toss"], tr, ANTISYMMETRIC)
        r["cold"], r["online"] = f.predict_proba(d), f.predict_proba(o)
        r["cold_post"], r["online_post"] = fp.predict_proba(d), fp.predict_proba(o)
        r["elo_online"] = 1 / (1 + 10 ** (-elo.loc[d["match_id"]].to_numpy() / 400))
        r["coin"] = 0.5
        out.append(r)
    P = pd.concat(out, ignore_index=True)
    P.to_parquet(CACHE / f"ext_{gender}_ood_preds.parquet", index=False)
    groups = {"all": P, "all_2020_on": P[P["date"] >= "2020"],
              "club": P[P["team_type"] == "club"],
              "international": P[P["team_type"] == "international"]}  # fmt: skip
    groups |= dict(tuple(P.groupby("ext")))
    cols = ["cold", "online", "cold_post", "online_post", "elo_online", "coin"]
    res = {k: {c: score(g, c) for c in cols} for k, g in groups.items() if len(g) >= 10}

    def pair(g, a, b):
        x = g[["match_id", "y"]]
        return paired(x.assign(p=g[a]), x.assign(p=g[b]))

    for k in ("all", "all_2020_on", "club", "international"):
        g = groups[k]
        if len(g):
            res[k]["paired_online_vs_elo"] = pair(g, "elo_online", "online")
            res[k]["paired_online_vs_cold"] = pair(g, "cold", "online")
            res[k]["calibration_cold"] = calib(g["y"].to_numpy(), g["cold"].to_numpy())
            res[k]["calibration_online"] = calib(g["y"].to_numpy(), g["online"].to_numpy())
    return res


def more_data(gender: str) -> dict:
    spec = choice(gender)["models"]
    O = frame(gender)  # noqa: N806, E741
    X = table(gender, "online")
    X_old = X[X["ext"] == ""].reset_index(drop=True)
    res: dict = {}
    keep: dict = {}
    for moment, s in spec.items():
        for lab, years in (("validation_2023_2025", VAL), ("confirmation_2020_2022", CONF)):
            a = fold_preds(s, O, years)
            runs = {"ratings_only": fold_preds(s, X_old, years)}
            b = fold_preds(s, X, years)
            runs["ratings_and_rows"] = b[b["match_id"].isin(set(a["match_id"]))]
            lg = O.set_index("match_id")["league_id"]
            for name, p in runs.items():
                seg = {}
                al, pl = a["match_id"].map(lg), p["match_id"].map(lg)
                for k, f in (
                    ("international", lambda d, z: d["team_type"] == "international"),
                    ("club", lambda d, z: d["team_type"] == "club"),
                    ("ipl", lambda d, z: z == "ipl"),
                    ("sa20", lambda d, z: z == "sa20"),
                ):
                    ma, mp = f(a, al), f(p, pl)
                    if ma.sum() >= 20:
                        seg[k] = paired(a[ma], p[mp])
                r = {"paired_vs_v2": paired(a, p), "by_segment": seg, "per_fold": per_fold(p)}
                res.setdefault(moment, {}).setdefault(lab, {})[name] = r
                keep.setdefault((moment, name), []).append((a, p))
                record({"id": f"{gender}/ext/{moment}/{lab}/{name}", "folds": list(years),
                        "dataset_hash": "interim + D:/xi-fresh/leagues, before 2026-01-01",
                        "spec": s, **r, "mean_accuracy": r["paired_vs_v2"]["acc_b"],
                        "mean_log_loss": r["paired_vs_v2"]["ll_b"],
                        "observations": "v2 recipe unchanged; scored on original matches only"})  # fmt: skip
    for (moment, name), v in keep.items():  # nothing was tuned here, so all six years count
        a, p = (pd.concat([x[i] for x in v], ignore_index=True) for i in (0, 1))
        r = {"paired_vs_v2": paired(a, p), "by_segment": {
            t: paired(a[a["team_type"] == t], p[p["team_type"] == t])
            for t in ("international", "club")}}  # fmt: skip
        res[moment].setdefault("all_2020_2025", {})[name] = r
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gender", default="male")
    ap.add_argument("--part", choices=["cold", "online", "elo"])
    a = ap.parse_args()
    if a.part:
        table(a.gender, a.part)
        return
    ood = out_of_domain(a.gender)
    record({"id": f"{a.gender}/ext/out_of_domain_v2", "result": ood["all"],
            "observations": "frozen v2 recipe on competitions never in the data, before 2026"})  # fmt: skip
    res = {"out_of_domain": ood, "more_data": more_data(a.gender)}
    (EXP_DIR / "results" / f"extended_data_t20_{a.gender}.json").write_text(
        json.dumps(res, indent=2)
    )
    for k, v in ood.items():
        print(f"{k:14s} n={v['cold']['n']:5d} " + "  ".join(
            f"{c} {100 * v[c]['accuracy']:.1f} [{100 * v[c]['accuracy_ci95'][0]:.1f},"
            f"{100 * v[c]['accuracy_ci95'][1]:.1f}] {v[c]['log_loss']:.4f}"
            for c in ("cold", "online", "elo_online")))  # fmt: skip
        for q in (
            "paired_online_vs_elo",
            "paired_online_vs_cold",
            "calibration_cold",
            "calibration_online",
        ):
            if q in v:
                print("    ", q, v[q])
    for mo, x in res["more_data"].items():
        for lab, z in x.items():
            for name, r in z.items():
                print(mo, lab, name, {k: r["paired_vs_v2"][k] for k in ("ll_a", "ll_b", "d_ll", "d_ll_ci", "acc_a", "acc_b", "d_acc_ci")})  # fmt: skip
                print("     ", {k: (s["n"], s["d_ll"], s["d_ll_ci"], s["acc_a"], s["acc_b"]) for k, s in r["by_segment"].items()})  # fmt: skip


if __name__ == "__main__":
    main()
