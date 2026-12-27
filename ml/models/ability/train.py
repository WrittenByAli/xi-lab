"""
Empirical Bayes shrinkage ability model.

For each player snapshot, produces a batting and bowling rating that shrinks
noisy small-sample estimates toward the player's role x format group mean.

    rating = (n * player_mean + prior_n * group_mean) / (n + prior_n)

where n = effective weighted balls faced/bowled and prior_n = min_balls_for_rating.

Outputs
-------
- data/processed/models/ability/ratings.parquet
    player_id, snapshot_month, format, role, bat_rating, bat_uncertainty,
    bowl_rating, bowl_uncertainty
- data/processed/models/ability/group_priors.json
    Mean and variance of each metric per (role, format) group.
- data/processed/metrics/ability.json
    Correlation between predicted and actual performance on the validation set.

Usage
-----
    python ml/models/ability/train.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[3]
PARAMS = yaml.safe_load((ROOT / "params.yaml").read_text())


# ---------------------------------------------------------------------------
# Role classification
# ---------------------------------------------------------------------------


def classify_role(
    bat_balls: float,
    bowl_balls: float,
    is_keeper: bool,
) -> str:
    """Classify a player into one of five roles based on ball volumes.

    Thresholds (on weighted balls):
      - keeper_bat: is_keeper and bat_balls >= 30
      - pure_bat: bat >= 60 and bowl < 30
      - pure_bowl: bowl >= 60 and bat < 30
      - all-rounder: both >= 30 and at least one >= 60; bowl_allrounder
        when bowl >= bat, otherwise bat_allrounder
      - fallback: if bat > bowl -> pure_bat else pure_bowl

    The all-rounder split used to test "bat >= 60 and bowl >= 30" first, so
    a front-line bowler who had faced 60+ weighted balls (Arshdeep Singh,
    Kuldeep Yadav) was always a *batting* all-rounder and bowl_allrounder
    was reachable only for players with 30-60 batting balls.
    """
    bat_balls = bat_balls if not np.isnan(bat_balls) else 0.0
    bowl_balls = bowl_balls if not np.isnan(bowl_balls) else 0.0

    if is_keeper and bat_balls >= 30:
        return "keeper_bat"

    if bat_balls >= 60 and bowl_balls < 30:
        return "pure_bat"
    if bowl_balls >= 60 and bat_balls < 30:
        return "pure_bowl"
    if bat_balls >= 30 and bowl_balls >= 30 and max(bat_balls, bowl_balls) >= 60:
        return "bowl_allrounder" if bowl_balls >= bat_balls else "bat_allrounder"

    # Fallback for low-volume players
    if bat_balls >= bowl_balls:
        return "pure_bat"
    return "pure_bowl"


# ---------------------------------------------------------------------------
# Shrinkage helpers
# ---------------------------------------------------------------------------

BAT_METRICS = ["bat_sr_wtd", "bat_avg_wtd"]
BOWL_METRICS = ["bowl_econ_wtd", "bowl_sr_wtd"]


def compute_group_priors(df: pd.DataFrame) -> dict:
    """Compute mean and variance of each metric per (role, format) group.

    Returns a nested dict: {role: {format: {metric: {mean, var, count}}}}
    """
    priors: dict = {}
    for (role, fmt), grp in df.groupby(["role", "format"]):
        if role not in priors:
            priors[role] = {}
        metrics = {}
        for col in BAT_METRICS + BOWL_METRICS:
            vals = grp[col].dropna()
            metrics[col] = {
                "mean": float(vals.mean()) if len(vals) > 0 else 0.0,
                "var": float(vals.var()) if len(vals) > 1 else 1.0,
                "count": int(len(vals)),
            }
        priors[role][fmt] = metrics
    return priors


def shrink(
    player_mean: float,
    n: float,
    group_mean: float,
    prior_n: float,
) -> tuple[float, float]:
    """Apply Empirical Bayes shrinkage.

    Returns (shrunk_rating, uncertainty).
    Uncertainty = prior_n / (n + prior_n), i.e. the weight placed on the prior.
    """
    if np.isnan(player_mean) or n <= 0:
        return group_mean, 1.0
    total = n + prior_n
    rating = (n * player_mean + prior_n * group_mean) / total
    uncertainty = prior_n / total
    return rating, uncertainty


def _shrink_vec(
    player_mean: np.ndarray, n: np.ndarray, group_mean: np.ndarray, prior_n: float
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorised `shrink`: identical semantics (NaN mean or n <= 0 -> prior)."""
    no_data = np.isnan(player_mean) | (n <= 0)
    n_safe = np.where(no_data, 0.0, n)
    pm = np.where(no_data, 0.0, player_mean)
    total = n_safe + prior_n
    rating = np.where(no_data, group_mean, (n_safe * pm + prior_n * group_mean) / total)
    unc = np.where(no_data, 1.0, prior_n / total)
    return rating, unc


def _prior_column(df: pd.DataFrame, priors: dict, metric: str) -> np.ndarray:
    keys = list(zip(df["role"].to_numpy(), df["format"].to_numpy(), strict=False))
    return np.array(
        [priors.get(r, {}).get(f, {}).get(metric, {}).get("mean", 0.0) for r, f in keys],
        dtype=float,
    )


def _col(df: pd.DataFrame, name: str, fill: float) -> np.ndarray:
    if name not in df.columns:
        return np.full(len(df), fill, dtype=float)
    return pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=float)


def apply_shrinkage(df: pd.DataFrame, priors: dict, prior_n: float) -> pd.DataFrame:
    """Apply shrinkage to all rows and return the ratings table.

    Vectorised (the previous per-row iterrows loop took minutes on the full
    snapshot table); numerically identical to applying `shrink` row by row.
    """
    bat_n = np.nan_to_num(_col(df, "bat_balls_wtd", 0.0), nan=0.0)
    bowl_n = np.nan_to_num(_col(df, "bowl_balls_wtd", 0.0), nan=0.0)

    sr_s, sr_u = _shrink_vec(
        _col(df, "bat_sr_wtd", np.nan), bat_n, _prior_column(df, priors, "bat_sr_wtd"), prior_n
    )
    avg_s, avg_u = _shrink_vec(
        _col(df, "bat_avg_wtd", np.nan), bat_n, _prior_column(df, priors, "bat_avg_wtd"), prior_n
    )
    ec_s, ec_u = _shrink_vec(
        _col(df, "bowl_econ_wtd", np.nan),
        bowl_n,
        _prior_column(df, priors, "bowl_econ_wtd"),
        prior_n,
    )
    bs_s, bs_u = _shrink_vec(
        _col(df, "bowl_sr_wtd", np.nan), bowl_n, _prior_column(df, priors, "bowl_sr_wtd"), prior_n
    )

    return df.assign(
        bat_rating=sr_s * 0.6 + avg_s * 0.4,
        bat_uncertainty=(sr_u + avg_u) / 2.0,
        bowl_rating=-(ec_s * 0.5 + bs_s * 0.5),
        bowl_uncertainty=(ec_u + bs_u) / 2.0,
    )


def apply_asof_shrinkage(df: pd.DataFrame, prior_n: float) -> tuple[pd.DataFrame, dict]:
    """Shrink every snapshot row toward priors computed *from that same
    snapshot month* only.

    A snapshot row for month M aggregates deliveries strictly before M, so
    group means over the rows of month M use no information from M or later:
    the prior is as-of, exactly like the player statistics it shrinks. This
    lets ratings be produced for every month up to the latest data month
    (previously ratings stopped at the validation end, 2023-12, so every
    later prediction and the API served frozen, years-old ratings).

    Returns (ratings, priors_by_month) where priors_by_month maps
    "YYYY-MM-DD" -> priors dict.
    """
    parts = []
    priors_by_month: dict[str, dict] = {}
    for month, grp in df.groupby("snapshot_month", sort=True):
        pri = compute_group_priors(grp)
        priors_by_month[str(pd.Timestamp(month).date())] = pri
        parts.append(apply_shrinkage(grp, pri, prior_n))
    if not parts:
        return df.assign(
            bat_rating=np.nan, bat_uncertainty=np.nan, bowl_rating=np.nan, bowl_uncertainty=np.nan
        ), {}
    return pd.concat(parts).loc[df.index], priors_by_month


def classify_roles(df: pd.DataFrame) -> list[str]:
    bat = _col(df, "bat_balls_wtd", 0.0)
    bowl = _col(df, "bowl_balls_wtd", 0.0)
    keep = (
        df["is_keeper"].fillna(False).astype(bool).to_numpy()
        if "is_keeper" in df.columns
        else np.zeros(len(df), dtype=bool)
    )
    return [classify_role(a, b, k) for a, b, k in zip(bat, bowl, keep, strict=False)]


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def evaluate_on_validation(
    train_ratings: pd.DataFrame,
    val_snapshots: pd.DataFrame,
    prior_n: float,
    priors: dict,
) -> dict:
    """Evaluate the ability model on the validation set.

    For each player in the validation period, we use the most recent train-period
    rating as the prediction and correlate with actual validation-period stats.
    """
    # Get the last rating per player from the training period
    last_train = (
        train_ratings.sort_values("snapshot_month")
        .groupby(["player_id", "format"])
        .last()
        .reset_index()
    )

    # Classify and apply shrinkage to val snapshots so we have "actual" values
    val_agg = (
        val_snapshots.sort_values("snapshot_month")
        .groupby(["player_id", "format"])
        .last()
        .reset_index()
    )

    # Merge predicted (from train) with actual (from val)
    merged = last_train[["player_id", "format", "bat_rating", "bowl_rating"]].merge(
        val_agg[
            ["player_id", "format", "bat_sr_wtd", "bat_avg_wtd", "bowl_econ_wtd", "bowl_sr_wtd"]
        ],
        on=["player_id", "format"],
        how="inner",
        suffixes=("_pred", "_actual"),
    )

    metrics: dict[str, object] = {"n_players": len(merged)}

    # Batting correlation: predicted bat_rating vs actual SR
    mask_bat = merged["bat_sr_wtd"].notna()
    if mask_bat.sum() > 5:
        corr_bat_sr = float(
            merged.loc[mask_bat, "bat_rating"].corr(merged.loc[mask_bat, "bat_sr_wtd"])
        )
        metrics["bat_rating_vs_sr_corr"] = round(corr_bat_sr, 4)
    else:
        metrics["bat_rating_vs_sr_corr"] = None

    mask_avg = merged["bat_avg_wtd"].notna()
    if mask_avg.sum() > 5:
        corr_bat_avg = float(
            merged.loc[mask_avg, "bat_rating"].corr(merged.loc[mask_avg, "bat_avg_wtd"])
        )
        metrics["bat_rating_vs_avg_corr"] = round(corr_bat_avg, 4)
    else:
        metrics["bat_rating_vs_avg_corr"] = None

    # Bowling correlation: predicted bowl_rating vs actual economy (inverted)
    mask_econ = merged["bowl_econ_wtd"].notna()
    if mask_econ.sum() > 5:
        corr_bowl_econ = float(
            merged.loc[mask_econ, "bowl_rating"].corr(-merged.loc[mask_econ, "bowl_econ_wtd"])
        )
        metrics["bowl_rating_vs_econ_corr"] = round(corr_bowl_econ, 4)
    else:
        metrics["bowl_rating_vs_econ_corr"] = None

    mask_bsr = merged["bowl_sr_wtd"].notna()
    if mask_bsr.sum() > 5:
        corr_bowl_sr = float(
            merged.loc[mask_bsr, "bowl_rating"].corr(-merged.loc[mask_bsr, "bowl_sr_wtd"])
        )
        metrics["bowl_rating_vs_sr_corr"] = round(corr_bowl_sr, 4)
    else:
        metrics["bowl_rating_vs_sr_corr"] = None

    return metrics


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train the Empirical Bayes shrinkage ability model."
    )
    parser.add_argument(
        "--format",
        choices=["t20", "odi", "test"],
        default="t20",
        help="Cricket format to train on (default: t20).",
    )
    parser.add_argument(
        "--gender",
        choices=["male", "female"],
        default="male",
        help="Gender to train on (default: male).",
    )
    args = parser.parse_args()
    fmt = args.format
    gender = args.gender

    # ── Config ────────────────────────────────────────────────────────────
    splits = PARAMS["splits"]
    ability = PARAMS["ability"]
    train_end = pd.Timestamp(splits["train_end"])
    val_start = pd.Timestamp(splits["val_start"])
    val_end = pd.Timestamp(splits["val_end"])
    prior_n = float(ability["min_balls_for_rating"])

    # ── Load snapshots ────────────────────────────────────────────────────
    snap_path = ROOT / "data" / "processed" / "snapshots" / fmt / gender / "snapshots.parquet"
    print(f"Loading snapshots from {snap_path}")
    snapshots = pd.read_parquet(snap_path)
    snapshots["snapshot_month"] = pd.to_datetime(snapshots["snapshot_month"])

    # ── Split ─────────────────────────────────────────────────────────────
    train_df = snapshots[snapshots["snapshot_month"] <= train_end].copy()
    val_df = snapshots[
        (snapshots["snapshot_month"] >= val_start) & (snapshots["snapshot_month"] <= val_end)
    ].copy()

    print(f"Train rows: {len(train_df):,}  |  Val rows: {len(val_df):,}")

    # ── Classify roles ────────────────────────────────────────────────────
    snapshots["role"] = classify_roles(snapshots)
    for df in (train_df, val_df):
        df["role"] = snapshots.loc[df.index, "role"].to_numpy()

    # ── Compute group priors on training data (used for the validation
    #    correlation report only, kept for continuity) ─────────────────────
    priors = compute_group_priors(train_df)
    print(f"Groups: {sum(len(v) for v in priors.values())} (role x format)")

    # ── Apply shrinkage ───────────────────────────────────────────────────
    train_ratings = apply_shrinkage(train_df, priors, prior_n)

    # ── Select output columns ─────────────────────────────────────────────
    out_cols = [
        "player_id",
        "snapshot_month",
        "format",
        "role",
        "bat_rating",
        "bat_uncertainty",
        "bowl_rating",
        "bowl_uncertainty",
    ]
    # ── Production ratings: EVERY snapshot month up to the latest data
    #    month, each shrunk toward priors computed from that month's own
    #    (as-of) snapshot rows. See apply_asof_shrinkage for why this is
    #    leak-free. The old behaviour (ratings only up to val_end) froze
    #    every post-2023 prediction at Dec-2023 ratings.
    asof_ratings, priors_by_month = apply_asof_shrinkage(snapshots, prior_n)
    all_ratings = asof_ratings[out_cols].reset_index(drop=True)
    print(
        f"As-of ratings for {all_ratings['snapshot_month'].nunique()} months, "
        f"{all_ratings['snapshot_month'].min().date()} .. {all_ratings['snapshot_month'].max().date()}"
    )

    # ── Save model artifacts ──────────────────────────────────────────────
    model_dir = ROOT / "data" / "processed" / "models" / "ability" / gender
    model_dir.mkdir(parents=True, exist_ok=True)

    fmt_path = model_dir / f"ratings_{fmt}.parquet"
    all_ratings.to_parquet(fmt_path, index=False, engine="pyarrow")
    print(f"Ratings written to {fmt_path}  ({len(all_ratings):,} rows)")

    # Merge this gender's format-specific ratings into a combined file
    parts = []
    for f in model_dir.glob("ratings_*.parquet"):
        parts.append(pd.read_parquet(f))
    if parts:
        merged = pd.concat(parts, ignore_index=True)
        merged.to_parquet(model_dir / "ratings.parquet", index=False, engine="pyarrow")
        print(f"Combined ratings ({gender}): {len(merged):,} rows across {len(parts)} format(s)")

    priors_path = model_dir / "group_priors.json"
    latest_month = max(priors_by_month) if priors_by_month else None
    with open(priors_path, "w") as fh:
        json.dump(
            {
                "train_window_priors": priors,
                "latest_month": latest_month,
                "latest_month_priors": priors_by_month.get(latest_month, {}),
                "prior_policy": "as-of: priors for snapshot month M use only month-M snapshot "
                "rows (deliveries strictly before M)",
            },
            fh,
            indent=2,
        )
    print(f"Group priors written to {priors_path}")

    # ── Evaluate ──────────────────────────────────────────────────────────
    metrics = evaluate_on_validation(train_ratings, val_df, prior_n, priors)
    metrics["format"] = fmt
    metrics["gender"] = gender
    metrics["prior_n"] = prior_n
    metrics["train_end"] = str(train_end.date())
    metrics["val_start"] = str(val_start.date())
    metrics["val_end"] = str(val_end.date())

    metrics_dir = ROOT / "data" / "processed" / "metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = metrics_dir / f"ability_{fmt}_{gender}.json"
    with open(metrics_path, "w") as fh:
        json.dump(metrics, fh, indent=2)
    # Also keep an unqualified "latest run" copy for simple default-lookups.
    with open(metrics_dir / "ability.json", "w") as fh:
        json.dump(metrics, fh, indent=2)
    print(f"Metrics written to {metrics_path}")
    print(f"  bat_rating_vs_sr_corr:  {metrics.get('bat_rating_vs_sr_corr')}")
    print(f"  bat_rating_vs_avg_corr: {metrics.get('bat_rating_vs_avg_corr')}")
    print(f"  bowl_rating_vs_econ_corr: {metrics.get('bowl_rating_vs_econ_corr')}")
    print(f"  bowl_rating_vs_sr_corr:   {metrics.get('bowl_rating_vs_sr_corr')}")


if __name__ == "__main__":
    main()
