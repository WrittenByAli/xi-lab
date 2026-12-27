"""Unit tests for ml/evaluate/metrics.py."""

from __future__ import annotations

import numpy as np
import pytest

from ml.evaluate.metrics import (
    accuracy,
    bootstrap_ci,
    brier,
    classification,
    confidence_table,
    full_report,
    log_loss,
    reliability,
)


def test_basic_values():
    y = np.array([1, 0, 1, 0])
    p = np.array([0.9, 0.1, 0.4, 0.6])
    assert accuracy(y, p) == 0.5
    assert brier(y, p) == pytest.approx((0.01 + 0.01 + 0.36 + 0.36) / 4)
    assert log_loss(y, np.full(4, 0.5)) == pytest.approx(np.log(2))


def test_log_loss_finite_at_extremes():
    assert np.isfinite(log_loss(np.array([1, 0]), np.array([0.0, 1.0])))


def test_confusion_and_f1():
    y = np.array([1, 1, 0, 0, 1])
    p = np.array([0.8, 0.3, 0.2, 0.7, 0.9])
    c = classification(y, p)
    assert c["confusion_matrix"] == {"tp": 2, "fp": 1, "tn": 1, "fn": 1}
    assert c["balanced_accuracy"] == pytest.approx((2 / 3 + 1 / 2) / 2, abs=1e-4)


def test_reliability_perfect_calibration_low_ece():
    rng = np.random.default_rng(0)
    p = rng.random(20000)
    y = (rng.random(20000) < p).astype(float)
    ece, table = reliability(y, p)
    assert ece < 0.02
    assert sum(t["count"] for t in table) == 20000


def test_bootstrap_ci_contains_point_and_is_deterministic():
    rng = np.random.default_rng(1)
    p = rng.random(500)
    y = (rng.random(500) < p).astype(float)
    a, b = bootstrap_ci(y, p, n_boot=300), bootstrap_ci(y, p, n_boot=300)
    assert a == b
    lo, hi = a["accuracy_ci95"]
    assert lo <= accuracy(y, p) <= hi


def test_confidence_table_monotone_coverage():
    rng = np.random.default_rng(2)
    p = rng.random(1000)
    y = (rng.random(1000) < p).astype(float)
    cov = [r["coverage"] for r in confidence_table(y, p)]
    assert cov == sorted(cov, reverse=True) and cov[0] == 1.0


def test_full_report_keys():
    r = full_report(np.array([1, 0] * 20), np.array([0.6, 0.4] * 20), n_boot=50)
    for k in ("accuracy", "brier", "log_loss", "ece", "macro_f1", "weighted_f1", "accuracy_ci95"):
        assert k in r
