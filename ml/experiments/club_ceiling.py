"""How predictable are men's club T20 matches? Several estimates from matches
before 2026 (nothing here is a model choice). Output: results/club_ceiling.json."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ml.experiments.common import EXP_DIR
from ml.experiments.match_v2 import VAL, fold_preds, load_pre_holdout
from ml.experiments.match_v3_club_round2 import ridge_logit
from ml.experiments.match_v3_club_search import BASE, V2, club_frame
from ml.models.match.features import build_match_table
from ml.models.match.ratings import margins, prepare, run_expectancy

rng = np.random.default_rng(20260101)


def exp_acc_logit(sd: float, n=400_000) -> float:
    p = 1 / (1 + np.exp(-np.abs(rng.normal(0, sd, n))))
    return float(p.mean())


def fixture_pairs(D: pd.DataFrame) -> np.ndarray:
    """Margins of the same two teams' meetings in one season, one orientation."""
    out = []
    for _, g in D.groupby("fixture"):
        v = g["mg"].to_numpy()
        for i in range(len(v)):
            for j in range(i + 1, len(v)):
                out.append((v[i], v[j], 1.0 / (len(v) - 1)))
    return np.array(out)


def margin_ceiling(cov: float, var: float) -> float:
    """Accuracy of someone who knows each fixture's true mean margin, normal noise."""
    from scipy.stats import norm

    s, e = np.sqrt(max(cov, 0)), np.sqrt(max(var - max(cov, 0), 1e-9))
    return float(norm.cdf(np.abs(rng.normal(0, 1, 200_000)) * s / e).mean())


def main():
    res: dict = {}
    F = club_frame()
    p = fold_preds(V2["pre_toss"]["club"], F, VAL)
    res["implied_by_v2_probabilities"] = round(float(np.maximum(p["p"], 1 - p["p"]).mean()), 4)
    res["v2_actual"] = round(float(((p["p"] > 0.5) == p["y"]).mean()), 4)
    E = F[F["date"].dt.year.isin(VAL) & F["y"].notna()].copy()
    X = E[BASE].fillna(0).to_numpy(float)
    X = X / np.sqrt((X**2).mean(0))
    y = E["y"].to_numpy()
    b = ridge_logit(X, y, np.full(X.shape[1], 1.0))
    res["in_sample_refit_20_features"] = round(float((((X @ b) > 0) == y).mean()), 4)

    # hindsight: team-season strengths fitted on the very matches they predict
    inp, balls = load_pre_holdout()
    mt = build_match_table(inp)
    P = prepare(inp, balls, mt)
    B = P.ball
    s = B["inn"] == 1
    RE = run_expectancy(B["b"][s], B["w"][s], B["runs"][s], B["out"][s], B["legal"][s])
    mt["mg"] = margins(P, RE, 60.0)
    C = mt[(mt["team_type"] == "club") & mt["y"].notna()].copy()
    C["ss"] = C["league_id"] + "|" + C["season"].astype(str)
    flip = np.where(C["team1"] < C["team2"], 1.0, -1.0)
    C["fixture"] = np.where(flip > 0, C["team1"] + "~" + C["team2"], C["team2"] + "~" + C["team1"])
    C["fixture"] += "|" + C["ss"]
    raw = C["mg"].copy()
    C["mg"] = raw * flip
    for name, D in (
        ("2023_2025", C[C["date"].dt.year.isin(VAL)]),
        ("2010_2025", C[C["date"] >= "2010"]),
    ):
        a = fixture_pairs(D)
        w = a[:, 2]
        cov = float((a[:, 0] * a[:, 1] * w).sum() / w.sum())
        var = float((D["mg"] ** 2).mean())
        ix = rng.integers(0, len(a), (2000, len(a)))
        cb = (a[ix, 0] * a[ix, 1] * w[ix]).sum(1) / w[ix].sum(1)
        lo, hi = np.percentile(cb, [2.5, 97.5])
        same = np.sign(a[:, 0]) == np.sign(a[:, 1])
        # random-effect team-season strengths: sd by marginal fit on a grid (Laplace)
        teams = pd.Index(pd.unique(pd.concat([D["team1"] + D["ss"], D["team2"] + D["ss"]])))
        Z = np.zeros((len(D), len(teams)))
        Z[np.arange(len(D)), teams.get_indexer(D["team1"] + D["ss"])] = 1
        Z[np.arange(len(D)), teams.get_indexer(D["team2"] + D["ss"])] -= 1
        yy = D["y"].to_numpy()
        if name == "2023_2025":
            best = []
            for sd in np.arange(0.05, 1.01, 0.05):
                q = np.full(len(teams), 1 / sd**2)
                b = ridge_logit(Z, yy, q)
                pr = 1 / (1 + np.exp(-Z @ b))
                H = (Z * (pr * (1 - pr))[:, None]).T @ Z + np.diag(q)
                ll = (yy * np.log(pr) + (1 - yy) * np.log(1 - pr)).sum() - 0.5 * (q * b * b).sum()
                ll += 0.5 * np.log(q).sum() - 0.5 * np.linalg.slogdet(H)[1]
                best.append((ll, sd))
            top = max(best)
            ok = [sd for ll, sd in best if ll > top[0] - 1.92]
            res["team_season_strength_sd_logit"] = [round(v, 2) for v in (top[1], min(ok), max(ok))]
            res["accuracy_if_true_team_season_strength_known"] = [
                round(exp_acc_logit(v * np.sqrt(2)), 4) for v in (top[1], min(ok), max(ok))
            ]
            b = ridge_logit(Z, yy, np.full(len(teams), 1e-2))
            res["hindsight_fit_team_season_strengths_overfitted"] = round(
                float((((Z @ b) > 0) == yy).mean()), 4
            )
        res[f"repeat_fixtures_{name}"] = {
            "n_pairs": len(a),
            "same_winner_rate": round(float((same * w).sum() / w.sum()), 4),
            "margin_correlation": round(cov / var, 4),
            "margin_correlation_ci95": [round(float(v) / var, 4) for v in (lo, hi)],
            "accuracy_if_true_fixture_strength_known": round(margin_ceiling(cov, var), 4),
            "accuracy_ci95": [round(margin_ceiling(v, var), 4) for v in (lo, hi)],
        }
    for sd in np.arange(0.1, 2.0, 0.05):
        if exp_acc_logit(sd) >= 0.70:
            pp = 1 / (1 + np.exp(-sd))
            res["for_70pct"] = {
                "needed_logit_sd": round(float(sd), 2),
                "one_sd_match_favourite_wins": round(float(pp), 3),
            }
            break
    (EXP_DIR / "results" / "club_ceiling.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
