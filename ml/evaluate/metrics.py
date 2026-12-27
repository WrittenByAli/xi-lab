"""
Binary match-outcome metrics with match-level bootstrap CIs.

All functions take y (1 = team A won, 0 = team B won) and p = P(team A wins).
"""

from __future__ import annotations

import numpy as np

EPS = 1e-12


def _clip(p: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = _clip(p)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def accuracy(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((np.asarray(p) > 0.5) == (np.asarray(y) > 0.5)))


def reliability(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> tuple[float, list[dict]]:
    """Expected calibration error (equal-width bins) and the reliability table."""
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    edges = np.linspace(0, 1, n_bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, n_bins - 1)
    table = []
    ece = 0.0
    for b in range(n_bins):
        mk = idx == b
        if not mk.any():
            continue
        pm, am, c = float(p[mk].mean()), float(y[mk].mean()), int(mk.sum())
        ece += c / len(y) * abs(pm - am)
        table.append(
            {
                "bin_center": round((edges[b] + edges[b + 1]) / 2, 2),
                "predicted_mean": round(pm, 4),
                "actual_mean": round(am, 4),
                "count": c,
            }
        )
    return float(ece), table


def classification(y: np.ndarray, p: np.ndarray) -> dict:
    y = (np.asarray(y) > 0.5).astype(int)
    yh = (np.asarray(p) > 0.5).astype(int)
    tp = int(((yh == 1) & (y == 1)).sum())
    tn = int(((yh == 0) & (y == 0)).sum())
    fp = int(((yh == 1) & (y == 0)).sum())
    fn = int(((yh == 0) & (y == 1)).sum())

    def prf(tp_, fp_, fn_):
        pr = tp_ / (tp_ + fp_) if tp_ + fp_ else 0.0
        rc = tp_ / (tp_ + fn_) if tp_ + fn_ else 0.0
        f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
        return pr, rc, f1

    p1, r1, f1_1 = prf(tp, fp, fn)
    p0, r0, f1_0 = prf(tn, fn, fp)
    n1, n0 = tp + fn, tn + fp
    n = n1 + n0
    return {
        "precision": round(p1, 4),
        "recall": round(r1, 4),
        "balanced_accuracy": round((r1 + r0) / 2, 4),
        "macro_f1": round((f1_1 + f1_0) / 2, 4),
        "weighted_f1": round((f1_1 * n1 + f1_0 * n0) / n, 4) if n else 0.0,
        "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
    }


def bootstrap_ci(
    y: np.ndarray, p: np.ndarray, n_boot: int = 1000, seed: int = 20260101, alpha: float = 0.05
) -> dict:
    """Percentile CIs from match-level resampling."""
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    rng = np.random.default_rng(seed)
    n = len(y)
    acc, br, ll = np.empty(n_boot), np.empty(n_boot), np.empty(n_boot)
    pc = _clip(p)
    corr = ((p > 0.5) == (y > 0.5)).astype(float)
    se = (p - y) ** 2
    nll = -(y * np.log(pc) + (1 - y) * np.log(1 - pc))
    for i in range(n_boot):
        ix = rng.integers(0, n, n)
        acc[i], br[i], ll[i] = corr[ix].mean(), se[ix].mean(), nll[ix].mean()
    q = [100 * alpha / 2, 100 * (1 - alpha / 2)]
    return {
        "accuracy_ci95": [round(float(v), 4) for v in np.percentile(acc, q)],
        "brier_ci95": [round(float(v), 4) for v in np.percentile(br, q)],
        "log_loss_ci95": [round(float(v), 4) for v in np.percentile(ll, q)],
        "n_boot": n_boot,
        "seed": seed,
    }


def confidence_table(
    y: np.ndarray, p: np.ndarray, thresholds=(0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8)
) -> list[dict]:
    """Accuracy restricted to predictions with max(p, 1-p) >= t, with coverage."""
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    conf = np.maximum(p, 1 - p)
    out = []
    for t in thresholds:
        mk = conf >= t
        out.append(
            {
                "min_confidence": t,
                "coverage": round(float(mk.mean()), 4),
                "n": int(mk.sum()),
                "accuracy": round(accuracy(y[mk], p[mk]), 4) if mk.any() else None,
            }
        )
    return out


def full_report(y, p, *, bootstrap: bool = True, n_boot: int = 1000) -> dict:
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    ece, table = reliability(y, p)
    rep = {
        "n": int(len(y)),
        "accuracy": round(accuracy(y, p), 4),
        "brier": round(brier(y, p), 5),
        "log_loss": round(log_loss(y, p), 5),
        "ece": round(ece, 4),
        **classification(y, p),
        "reliability": table,
        "base_rate_team_a": round(float(y.mean()), 4),
    }
    if bootstrap and len(y) > 10:
        rep.update(bootstrap_ci(y, p, n_boot=n_boot))
    return rep
