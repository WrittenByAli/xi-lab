"""Serialise a fitted match model + online state to an artifact directory (JSON / LightGBM text; no pickle)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from ml.models.match.features import State, state_to_dict
from ml.models.match.model import FittedSpec


def _save_fitted(
    d: Path, name: str, fs: FittedSpec, features: list[str], antisym: set[str]
) -> dict:
    if fs.kind in ("ensemble", "segmented"):
        return {
            "kind": fs.kind,
            "members": [
                _save_fitted(d, f"{name}_m{i}", m, getattr(m.model, "features", features), antisym)
                for i, m in enumerate(fs.members)
            ],
        }
    if fs.kind == "logit":
        f = f"{name}_logit.json"
        (d / f).write_text(
            json.dumps(
                {
                    "coef": fs.model.coef_.tolist(),
                    "scale": fs.model.scale_.tolist(),
                    "features": fs.model.features,
                },
                indent=1,
            )
        )
        return {"kind": "logit", "file": f, "features": fs.model.features, "platt": fs.platt}
    if fs.kind == "lgbm":
        f = f"{name}_lgbm.txt"
        fs.model.booster_.save_model(str(d / f), num_iteration=fs.model.best_iter_)
        return {
            "kind": "lgbm",
            "file": f,
            "features": fs.model.features,
            "antisym": [c for c in fs.model.features if c in antisym],
            "platt": fs.platt,
            "num_iteration": fs.model.best_iter_,
        }
    raise ValueError(fs.kind)


def latest_name_map(xi: pd.DataFrame) -> dict[str, str]:
    """player name -> registry id of the most recent match the name appeared in."""
    x = xi.dropna(subset=["registry_id"])
    if x.empty:
        return {}
    last = x.drop_duplicates("player_name", keep="last")
    return dict(zip(last["player_name"], last["registry_id"], strict=False))


def save_artifact(
    d: Path,
    fitted: dict[str, FittedSpec],
    specs: dict[str, dict],
    state: State,
    last_day: int,
    name_map: dict,
    antisym: set[str],
    meta: dict,
    ratings: dict | None = None,
) -> None:
    d.mkdir(parents=True, exist_ok=True)
    models = {}
    for moment, fs in fitted.items():
        models[moment] = _save_fitted(d, moment, fs, specs[moment].get("features", []), antisym)
    (d / "state.json").write_text(json.dumps(state_to_dict(state, last_day)))
    (d / "name_map.json").write_text(json.dumps(name_map))
    meta = {
        **meta,
        "models": models,
        "state_file": "state.json",
        "name_map_file": "name_map.json",
        "state_last_day": last_day,
    }
    if ratings is not None:  # models using ml/models/match/ratings.py features
        (d / "ratings.json").write_text(json.dumps(ratings))
        meta["ratings_file"] = "ratings.json"
    (d / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))
