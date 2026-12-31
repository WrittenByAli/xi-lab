"""
Antisymmetric match-outcome models.

Every model here satisfies p(A beats B) + p(B beats A) = 1 exactly:

* Logistic regression: antisymmetric features, no intercept.
* LightGBM: trained on both orientations, prediction averaged as
  0.5 * (f(x) + 1 - f(swap(x))).
* Calibration: Platt scaling without intercept, p' = sigmoid(a * logit(p)),
  fitted on an inner (time-ordered) validation slice only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def swap(X: pd.DataFrame, antisym: list[str]) -> pd.DataFrame:
    Xs = X.copy()
    for c in antisym:
        if c in Xs:
            Xs[c] = -Xs[c]
    return Xs


def symmetrize(X: pd.DataFrame, y: np.ndarray, antisym: list[Any], w: np.ndarray | None = None):
    Xb = pd.concat([X, swap(X, antisym)], ignore_index=True)
    yb = np.concatenate([y, 1 - y])
    wb = None if w is None else np.concatenate([w, w])
    return Xb, yb, wb


@dataclass
class LogitModel:
    """L2 logistic regression on standardised antisymmetric features, no intercept."""

    features: list[str]
    C: float = 1.0
    coef_: np.ndarray | None = None
    scale_: np.ndarray | None = None
    kind: str = "logit"

    def fit(self, X: pd.DataFrame, y: np.ndarray, w: np.ndarray | None = None):
        from sklearn.linear_model import LogisticRegression

        A = X[self.features].to_numpy(float)
        A = np.nan_to_num(A, nan=0.0)
        # Scale only (no centring: centring would break antisymmetry).
        scale = np.sqrt(np.mean(A**2, axis=0))
        scale[scale < 1e-9] = 1.0
        self.scale_ = scale
        Xb, yb, wb = symmetrize(pd.DataFrame(A / scale), y, list(range(A.shape[1])), w)
        lr = LogisticRegression(C=self.C, fit_intercept=False, max_iter=2000)
        lr.fit(Xb.to_numpy(), yb, sample_weight=wb)
        self.coef_ = lr.coef_.ravel()
        return self

    def decision(self, X: pd.DataFrame) -> np.ndarray:
        A = np.nan_to_num(X[self.features].to_numpy(float), nan=0.0)
        return (A / self.scale_) @ self.coef_

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return _sigmoid(self.decision(X))


@dataclass
class LGBMModel:
    features: list[str]
    antisym: list[str]
    params: dict = field(default_factory=dict)
    num_boost_round: int = 2000
    early_stopping: int = 100
    booster_: Any = None
    best_iter_: int = 0
    kind: str = "lgbm"

    def _raw(self, X: pd.DataFrame) -> np.ndarray:
        return self.booster_.predict(X[self.features], num_iteration=self.best_iter_)

    def fit(
        self,
        X: pd.DataFrame,
        y: np.ndarray,
        X_val=None,
        y_val=None,
        fixed_rounds: int | None = None,
    ):
        import lightgbm as lgb

        p = {
            "objective": "binary",
            "learning_rate": 0.03,
            "num_leaves": 7,
            "min_data_in_leaf": 80,
            "feature_fraction": 0.8,
            "bagging_fraction": 0.8,
            "bagging_freq": 1,
            "lambda_l2": 10.0,
            "verbose": -1,
            "seed": 42,
            "deterministic": True,
            "num_threads": 4,
        }
        p.update(self.params)
        Xb, yb, _ = symmetrize(X[self.features], y, self.antisym)
        dtr = lgb.Dataset(Xb, label=yb)
        if fixed_rounds is not None:
            self.booster_ = lgb.train(p, dtr, num_boost_round=fixed_rounds)
            self.best_iter_ = fixed_rounds
            return self
        Xv, yv, _ = symmetrize(X_val[self.features], y_val, self.antisym)
        dv = lgb.Dataset(Xv, label=yv, reference=dtr)
        self.booster_ = lgb.train(
            p,
            dtr,
            num_boost_round=self.num_boost_round,
            valid_sets=[dv],
            callbacks=[lgb.early_stopping(self.early_stopping, verbose=False)],
        )
        self.best_iter_ = int(self.booster_.best_iteration or self.num_boost_round)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        f = self._raw(X)
        fs = self._raw(swap(X, self.antisym))
        return 0.5 * (f + 1.0 - fs)


def fit_platt_noint(p: np.ndarray, y: np.ndarray) -> float:
    """Slope a for p' = sigmoid(a * logit(p)), by 1-D Newton on log loss."""
    z = _logit(p)
    a = 1.0
    for _ in range(50):
        q = _sigmoid(a * z)
        g = np.sum((q - y) * z)
        h = np.sum(q * (1 - q) * z * z) + 1e-9
        step = g / h
        a -= step
        if abs(step) < 1e-8:
            break
    return float(np.clip(a, 0.2, 5.0))


def apply_platt(p: np.ndarray, a: float) -> np.ndarray:
    return _sigmoid(a * _logit(p))


# ── Spec-driven fitting (shared by experiments and the final training) ─────


@dataclass
class FittedSpec:
    kind: str
    model: Any = None
    platt: float = 1.0
    members: list = field(default_factory=list)

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        if self.kind == "ensemble":
            return np.mean([m.predict_proba(X) for m in self.members], axis=0)
        if self.kind == "segmented":  # members: [international, club]
            intl = X["intl"].to_numpy(float) > 0.5
            out = np.empty(len(X))
            for mask, m in zip((intl, ~intl), self.members, strict=True):
                if mask.any():
                    out[mask] = m.predict_proba(X[mask])
            return out
        p = self.model.predict_proba(X)
        return apply_platt(p, self.platt) if self.platt != 1.0 else p


def fit_spec(spec: dict, tr: pd.DataFrame, antisymmetric: set[str]) -> FittedSpec:
    """Fit a model spec on the training frame `tr` (needs 'y' and 'date')."""
    kind = spec["kind"]
    if kind == "ensemble":
        return FittedSpec(
            "ensemble", members=[fit_spec(s, tr, antisymmetric) for s in spec["members"]]
        )
    if kind == "segmented":  # separate fits for internationals and club games
        intl = tr["intl"].to_numpy(float) > 0.5
        return FittedSpec(
            "segmented",
            members=[
                fit_spec(spec["international"], tr[intl], antisymmetric),
                fit_spec(spec["club"], tr[~intl], antisymmetric),
            ],
        )
    feats = spec["features"]
    y = tr["y"].to_numpy()
    if kind == "logit":
        w = None
        if spec.get("recency_half_life_years"):
            age = (tr["date"].max() - tr["date"]).dt.days.to_numpy() / 365.25
            w = 0.5 ** (age / spec["recency_half_life_years"])
        a = 1.0
        if spec.get("platt"):
            # slope fitted on an inner time split (last 20% of the training window)
            cut = tr["date"].quantile(0.8)
            itr, iva = tr[tr["date"] < cut], tr[tr["date"] >= cut]
            wi = None if w is None else w[(tr["date"] < cut).to_numpy()]
            inner = LogitModel(features=feats, C=spec.get("C", 1.0)).fit(
                itr, itr["y"].to_numpy(), wi
            )
            a = fit_platt_noint(inner.predict_proba(iva), iva["y"].to_numpy())
        model = LogitModel(features=feats, C=spec.get("C", 1.0)).fit(tr, y, w)
        return FittedSpec("logit", model, platt=a)
    if kind == "lgbm":
        anti = [f for f in feats if f in antisymmetric]
        cut = tr["date"].quantile(0.8)  # inner time split for early stopping / calibration
        itr, iva = tr[tr["date"] < cut], tr[tr["date"] >= cut]
        m = LGBMModel(features=feats, antisym=anti, params=spec.get("params", {}))
        m.fit(itr, itr["y"].to_numpy(), iva, iva["y"].to_numpy())
        a = fit_platt_noint(m.predict_proba(iva), iva["y"].to_numpy()) if spec.get("platt") else 1.0
        n_rounds = max(20, int(m.best_iter_ * 1.25))
        full = LGBMModel(features=feats, antisym=anti, params=spec.get("params", {}))
        full.fit(tr, y, fixed_rounds=n_rounds)
        return FittedSpec("lgbm", full, platt=a)
    raise ValueError(kind)
