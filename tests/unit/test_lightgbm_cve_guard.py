"""CI ignores CVE-2026-92786 (LightGBM <= 4.7.0: out-of-bounds write while
computing SHAP contributions for a crafted text model; no fixed release).
The ignore is only safe while both conditions below hold, so this test fails
if either changes. Remove it with the ignore in .github/workflows/ci.yml once
LightGBM ships a fix."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [p for d in ("ml", "backend") for p in (ROOT / d).rglob("*.py")]


def test_no_shap_contributions_are_computed():
    pattern = re.compile(r"pred_contrib|\bimport shap\b|from shap\b|\.shap_values\(")
    hits = [
        f"{p.relative_to(ROOT)}:{i}"
        for p in SOURCES
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert not hits, f"SHAP contributions reach the vulnerable LightGBM path: {hits}"


def test_lightgbm_models_are_only_loaded_from_own_artifacts():
    """Every Booster(model_file=...) call is one of the two known loaders,
    both of which read files under data/processed written by our training."""
    allowed = {"ml/models/match/predict.py", "ml/simulate/cards.py"}
    loaders = {
        p.relative_to(ROOT).as_posix()
        for p in SOURCES
        if re.search(r"Booster\(\s*model_file|model_str=", p.read_text(encoding="utf-8"))
    }
    assert loaders <= allowed, f"new LightGBM model loader(s): {sorted(loaders - allowed)}"
