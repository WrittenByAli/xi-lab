"""
Inference for the match-outcome model.

    from ml.models.match.predict import predict_match
    out = predict_match(team1_xi=[...], team2_xi=[...], venue="wankhede_stadium_mumbai",
                        fmt="t20", gender="male", team1_name="Mumbai Indians",
                        team2_name="Chennai Super Kings", toss_winner="team1", toss_decision="field")

Returns a dict with team1_win_prob + team2_win_prob == 1 (exactly, up to
float rounding), the prediction moment used ("pre_toss" / "post_toss"),
the model version and warnings. Behaviour on bad input is explicit:

* invalid format / gender            -> ValueError
* no trained artifact / corrupt file -> ModelUnavailableError
* empty XI or non-list XI            -> ValueError
* non-string / blank / duplicate player entries -> dropped, warning
* short XI (< 11 after cleaning)     -> prediction made, warning
* unknown players                    -> treated exactly like debutants in
                                        training (rated just below their known
                                        teammates), warning with the count
* unknown / missing team names, unseen venue -> neutral team-level / venue
                                        features, warning
* only one of toss_winner / toss_decision -> pre-toss model, warning
The result also carries ``confident_pick``: the side the model names as the
winner when its larger probability reaches the cut-off chosen on validation
data (ml/experiments/confident_picks.py), else ``pick`` is None ("too close
to call"). Formats without a cut-off never name a confident winner.
Outputs are always finite and in [1e-4, 1 - 1e-4]; results are deterministic.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from ml.models.match.features import featurise_one, state_from_dict

ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_ROOT = ROOT / "data" / "processed" / "models" / "match"
CONFIDENT_PICKS_FILE = Path(__file__).with_name("confident_picks.json")
VALID_FORMATS = ("t20", "odi", "test")
VALID_GENDERS = ("male", "female")
_P_MIN = 1e-4


class ModelUnavailableError(RuntimeError):
    """No usable trained match model for this format/gender."""


def artifact_dir(fmt: str, gender: str) -> Path:
    return ARTIFACT_ROOT / f"{fmt}_{gender}"


@lru_cache(maxsize=8)
def load_bundle(fmt: str, gender: str, root: str | None = None) -> dict:
    d = Path(root) if root else artifact_dir(fmt, gender)
    meta_p = d / "metadata.json"
    if not meta_p.exists():
        raise ModelUnavailableError(f"no match model for {fmt}/{gender} at {d}")
    try:
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        state = state_from_dict(json.loads((d / meta["state_file"]).read_text(encoding="utf-8")))
        name_map = json.loads((d / meta["name_map_file"]).read_text(encoding="utf-8"))
        ratings = None
        if meta.get("ratings_file"):  # artifacts without ratings are served as before
            from ml.models.match.ratings import RatingStore

            ratings = RatingStore(
                json.loads((d / meta["ratings_file"]).read_text(encoding="utf-8"))
            )
        models = {}
        for moment, spec in meta["models"].items():
            models[moment] = _load_model(d, spec)
    except ModelUnavailableError:
        raise
    except Exception as exc:  # corrupt / partial artifact
        raise ModelUnavailableError(f"match model for {fmt}/{gender} is unreadable: {exc}") from exc
    return {
        "meta": meta,
        "state": state,
        "name_map": name_map,
        "models": models,
        "ratings": ratings,
    }


@lru_cache(maxsize=1)
def confident_cutoffs() -> dict:
    """Per format/gender and moment: the chosen cut-off and its 2026 holdout
    result. Empty when the file is missing or unreadable (no confident picks)."""
    try:
        doc = json.loads(CONFIDENT_PICKS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    models = doc.get("models")
    return models if isinstance(models, dict) else {}


def confident_pick(fmt: str, gender: str, moment: str, p_team1: float) -> dict:
    entry = confident_cutoffs().get(f"{fmt}_{gender}", {}).get(moment) or {}
    cutoff = entry.get("cutoff")
    holdout = entry.get("holdout_2026") or {}
    pick = None
    if isinstance(cutoff, (int, float)) and max(p_team1, 1.0 - p_team1) >= cutoff:
        pick = "team1" if p_team1 > 0.5 else "team2"
    return {
        "cutoff": float(cutoff) if isinstance(cutoff, (int, float)) else None,
        "pick": pick,
        "holdout_accuracy": holdout.get("accuracy"),
        "holdout_coverage": holdout.get("coverage"),
    }


def _load_model(d: Path, spec: dict):
    kind = spec["kind"]
    if kind == "logit":
        w = json.loads((d / spec["file"]).read_text(encoding="utf-8"))
        coef = np.asarray(w["coef"], float)
        scale = np.asarray(w["scale"], float)
        if coef.shape != scale.shape or coef.shape[0] != len(spec["features"]):
            raise ValueError("logit weights do not match feature list")
        if not (np.all(np.isfinite(coef)) and np.all(np.isfinite(scale))):
            raise ValueError("non-finite weights")
        return {
            "kind": "logit",
            "coef": coef,
            "scale": scale,
            "features": spec["features"],
            "platt": float(spec.get("platt", 1.0)),
        }
    if kind == "lgbm":
        import lightgbm as lgb

        booster = lgb.Booster(model_file=str(d / spec["file"]))
        return {
            "kind": "lgbm",
            "booster": booster,
            "features": spec["features"],
            "antisym": spec["antisym"],
            "platt": float(spec.get("platt", 1.0)),
            "num_iteration": int(spec.get("num_iteration", 0)) or None,
        }
    if kind in ("ensemble", "segmented"):
        return {"kind": kind, "members": [_load_model(d, m) for m in spec["members"]]}
    raise ValueError(f"unknown model kind {kind}")


def _sigmoid(z: float) -> float:
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _model_prob(model: dict, row: dict) -> float:
    kind = model["kind"]
    if kind == "ensemble":
        return float(np.mean([_model_prob(m, row) for m in model["members"]]))
    if kind == "segmented":  # members: [international, club]
        return _model_prob(model["members"][0 if row.get("intl", 0.0) > 0.5 else 1], row)
    x = np.array([row.get(f, 0.0) for f in model["features"]], float)
    x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    if kind == "logit":
        p = _sigmoid(float((x / model["scale"]) @ model["coef"]))
    else:
        cols = model["features"]
        xs = x.copy()
        for i, c in enumerate(cols):
            if c in model["antisym"]:
                xs[i] = -xs[i]
        X = pd.DataFrame([x, xs], columns=cols)
        f, fs = model["booster"].predict(X, num_iteration=model["num_iteration"])
        p = 0.5 * (float(f) + 1.0 - float(fs))
    if model.get("platt", 1.0) != 1.0:
        p = _sigmoid(model["platt"] * _logit(p))
    return p


def _clean_xi(xi, side: str, warnings: list[str]) -> list[str]:
    if xi is None or isinstance(xi, (str, bytes)) or not hasattr(xi, "__iter__"):
        raise ValueError(f"{side} XI must be a list of player ids")
    out, seen, dropped = [], set(), 0
    for p in xi:
        if not isinstance(p, str) or not p.strip():
            dropped += 1
            continue
        p = p.strip()
        if p in seen:
            dropped += 1
            continue
        seen.add(p)
        out.append(p)
    if dropped:
        warnings.append(f"{side}: dropped {dropped} invalid or duplicate player entries")
    if not out:
        raise ValueError(f"{side} XI is empty")
    if len(out) < 11:
        warnings.append(f"{side}: only {len(out)} players supplied (model trained on full XIs)")
    if len(out) > 12:
        warnings.append(f"{side}: {len(out)} players supplied; using all of them")
    return out


def predict_match(
    team1_xi,
    team2_xi,
    venue: str | None = None,
    fmt: str = "t20",
    gender: str = "male",
    *,
    team1_name: str | None = None,
    team2_name: str | None = None,
    city: str | None = None,
    toss_winner: str | None = None,
    toss_decision: str | None = None,
    artifact_root: str | None = None,
) -> dict:
    if fmt not in VALID_FORMATS:
        raise ValueError(f"invalid format {fmt!r}; expected one of {VALID_FORMATS}")
    if gender not in VALID_GENDERS:
        raise ValueError(f"invalid gender {gender!r}; expected one of {VALID_GENDERS}")
    bundle = load_bundle(fmt, gender, artifact_root)
    meta, state, name_map = bundle["meta"], bundle["state"], bundle["name_map"]
    warnings: list[str] = []
    xi1 = _clean_xi(team1_xi, "team1", warnings)
    xi2 = _clean_xi(team2_xi, "team2", warnings)
    pid1 = [name_map.get(p, p) for p in xi1]
    pid2 = [name_map.get(p, p) for p in xi2]
    unknown = sum(1 for p in pid1 + pid2 if p not in state.p_elo)
    if unknown:
        warnings.append(f"{unknown} player(s) have no match history; rated as debutants")

    def _team(name, side):
        if not isinstance(name, str) or not name.strip():
            warnings.append(f"{side} name not given; team-level features are neutral")
            return f"__unknown_{side}__"
        name = name.strip()
        if name not in state.t_elo:
            warnings.append(
                f"{side} {name!r} has no match history; team-level features are neutral"
            )
        return name

    t1 = _team(team1_name, "team1")
    t2 = _team(team2_name, "team2")
    if t1 == t2:
        raise ValueError("team1 and team2 must be different teams")
    if venue is not None and not isinstance(venue, str):
        raise ValueError("venue must be a string venue_id or None")
    venue = venue.strip() if isinstance(venue, str) and venue.strip() else None
    if venue is None or venue not in state.venue_bf:
        warnings.append("venue unknown to the model; venue features are neutral")

    moment = "pre_toss"
    bat_first = toss_team = None
    if toss_winner is not None or toss_decision is not None:
        if toss_winner in ("team1", "team2") and toss_decision in ("bat", "field"):
            if "post_toss" in bundle["models"]:
                moment = "post_toss"
                toss_team = t1 if toss_winner == "team1" else t2
                other = t2 if toss_team == t1 else t1
                bat_first = toss_team if toss_decision == "bat" else other
            else:
                warnings.append("no post-toss model in this artifact; toss ignored")
        else:
            warnings.append(
                "toss needs toss_winner in {team1, team2} and toss_decision in {bat, field}; ignored"
            )

    day = int(meta["state_last_day"])
    row = featurise_one(state, day, t1, t2, pid1, pid2, venue, city, bat_first, toss_team)
    if bundle.get("ratings") is not None:
        row.update(bundle["ratings"].row(pid1, pid2, t1, t2, city, state.t_city))
    p = _model_prob(bundle["models"][moment], row)
    if not math.isfinite(p):
        p = 0.5
        warnings.append("non-finite model output replaced by 0.5")
    p = min(max(p, _P_MIN), 1 - _P_MIN)
    return {
        "team1_win_prob": p,
        "team2_win_prob": 1.0 - p,
        "moment": moment,
        "model_version": meta["version"],
        "data_through": meta.get("state_data_through"),
        "n_unknown_players": unknown,
        "warnings": warnings,
        "confident_pick": confident_pick(fmt, gender, moment, p),
    }
