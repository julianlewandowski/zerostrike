#!/usr/bin/env python
"""
Train XGBoost ignition model for ZeroStrike.

Usage:
    python model/train.py

Requires:
    - data/firms/firms_aug2020.csv (run data/firms/download_firms.py)
    - data/era5/processed/era5_features_aug2020.parquet (run data/era5/process_era5.py)

Outputs:
    - model/zerostrike_xgb.json (trained model)
    - model/evaluation/classification_report.json
    - model/evaluation/confusion_matrix.json
"""
import argparse
import json
import os
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    roc_auc_score,
    classification_report,
    confusion_matrix,
)
from sklearn.model_selection import StratifiedKFold
from xgboost import XGBClassifier

# Add project root to path so we can import app modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import DEFAULT_BBOX
from app.data.synthetic import SyntheticProvider
from app.models import BBox
from app.utils.geo import generate_grid

# Physical ignition features ONLY — no consequence/proximity signals.
# Population proximity and infrastructure density are post-prediction
# prioritization signals applied in the consequence layer (collision.py),
# NOT fire ignition predictors.
FEATURE_COLUMNS = [
    "cape",
    "dewpoint_depression",
    "cloud_base_height_m",
    "low_level_rh",
    "wind_speed_kmh",
    "precip_efficiency",
    "ndvi_dryness",
    "slope",
    "fuel_type",
]


def snap_to_grid(value: float, min_val: float, resolution: float) -> float:
    """Snap a coordinate to the nearest grid center."""
    idx = round((value - (min_val + resolution / 2)) / resolution)
    return round(min_val + resolution / 2 + idx * resolution, 4)


def prepare_firms_labels(firms_path: Path, bbox: BBox, resolution: float) -> pd.DataFrame:
    """Load FIRMS CSV and snap fire detections to grid cells."""
    df = pd.read_csv(firms_path)

    # Keep only needed columns, handle missing
    keep = ["latitude", "longitude", "acq_date", "acq_time", "confidence", "frp", "bright_ti4"]
    df = df[[c for c in keep if c in df.columns]]

    # Filter to high-confidence only
    def is_high_conf(val):
        if pd.isna(val):
            return False
        v = str(val).strip().lower()
        if v in {"nominal", "high", "n", "h"}:
            return True
        try:
            return float(v) >= 50.0
        except (ValueError, TypeError):
            return False

    df = df[df["confidence"].apply(is_high_conf)].copy()

    # Parse timestamp
    df["acq_time"] = df["acq_time"].astype(str).str.zfill(4)
    df["timestamp"] = pd.to_datetime(
        df["acq_date"] + " " + df["acq_time"].str[:2] + ":" + df["acq_time"].str[2:],
    )
    df["timestamp"] = df["timestamp"].dt.round("h")

    # Snap to grid
    df["lat"] = df["latitude"].apply(lambda v: snap_to_grid(v, bbox.min_lat, resolution))
    df["lon"] = df["longitude"].apply(lambda v: snap_to_grid(v, bbox.min_lon, resolution))

    # Filter to bbox
    df = df[
        (df["lat"] >= bbox.min_lat) & (df["lat"] <= bbox.max_lat)
        & (df["lon"] >= bbox.min_lon) & (df["lon"] <= bbox.max_lon)
    ]

    # Deduplicate: one label per grid cell per hour
    positives = df[["lat", "lon", "timestamp"]].drop_duplicates()
    positives["label"] = 1
    print(f"  Positive samples (unique grid-cell-hours): {len(positives)}")
    return positives


def sample_negatives(positives: pd.DataFrame, bbox: BBox, resolution: float, seed: int = 42) -> pd.DataFrame:
    """Sample negative examples: 10x per timestamp from non-fire grid cells."""
    grid = generate_grid(bbox, resolution)
    all_cells = [(round(lat, 4), round(lon, 4)) for lat in grid.lats for lon in grid.lons]

    rng = random.Random(seed)
    negatives = []

    for timestamp, group in positives.groupby("timestamp"):
        pos_cells = set(zip(group["lat"].round(4), group["lon"].round(4)))
        candidates = [c for c in all_cells if c not in pos_cells]
        sample_size = min(len(candidates), len(group) * 10)
        if sample_size == 0:
            continue
        sampled = rng.sample(candidates, sample_size)
        for lat, lon in sampled:
            negatives.append({"lat": lat, "lon": lon, "timestamp": timestamp, "label": 0})

    neg_df = pd.DataFrame(negatives)
    print(f"  Negative samples: {len(neg_df)}")
    return neg_df


def load_terrain_features(bbox: BBox, resolution: float, seed: int = 42) -> pd.DataFrame:
    """
    Load static terrain features for all grid cells.
    Checks for real terrain parquets in data/terrain/ first, falls back to SyntheticProvider.
    """
    from datetime import datetime

    terrain_dir = Path("data/terrain")
    slope_path = terrain_dir / "slope_california.parquet"
    ndvi_path = terrain_dir / "ndvi_california_aug2020.parquet"
    fuel_path = terrain_dir / "fueltype_california.parquet"

    sources = {}

    if slope_path.exists() and ndvi_path.exists() and fuel_path.exists():
        slope_df = pd.read_parquet(slope_path)[["lat", "lon", "slope_degrees"]]
        slope_df = slope_df.rename(columns={"slope_degrees": "slope"})
        ndvi_df = pd.read_parquet(ndvi_path)[["lat", "lon", "ndvi_dryness"]]
        fuel_df = pd.read_parquet(fuel_path)[["lat", "lon", "fuel_type"]]

        for df in [slope_df, ndvi_df, fuel_df]:
            df["lat"] = df["lat"].round(4)
            df["lon"] = df["lon"].round(4)

        terrain = slope_df.merge(ndvi_df, on=["lat", "lon"]).merge(fuel_df, on=["lat", "lon"])

        # Read source metadata
        for path, name in [(slope_path, "slope"), (ndvi_path, "ndvi"), (fuel_path, "fuel_type")]:
            df_check = pd.read_parquet(path)
            if "_source" in df_check.columns:
                sources[name] = df_check["_source"].iloc[0]
            else:
                sources[name] = "parquet (unknown source)"

        print(f"  Loaded real terrain parquets: {sources}")
        print(f"  Terrain grid cells: {len(terrain):,}")
        return terrain
    else:
        print("  Terrain parquets not found — using SyntheticProvider")
        provider = SyntheticProvider(seed=seed)
        grid = generate_grid(bbox, resolution)

        ref_time = datetime(2020, 8, 15, 0, 0)
        ndvi = provider.get_ndvi(bbox, grid, ref_time)
        slope = provider.get_slope(bbox, grid, ref_time)
        fuel = provider.get_fuel_type(bbox, grid, ref_time)

        records = []
        for i, lat in enumerate(grid.lats):
            for j, lon in enumerate(grid.lons):
                records.append({
                    "lat": round(lat, 4),
                    "lon": round(lon, 4),
                    "ndvi_dryness": ndvi[i][j],
                    "slope": slope[i][j],
                    "fuel_type": fuel[i][j],
                })

        print(f"  Terrain sources: all synthetic")
        return pd.DataFrame(records)


def main():
    parser = argparse.ArgumentParser(description="Train XGBoost ignition model.")
    parser.add_argument("--firms", default="data/firms/firms_aug2020.csv")
    parser.add_argument("--era5", default="data/era5/processed/era5_features_aug2020.parquet")
    parser.add_argument("--out-model", default="model/zerostrike_xgb.json")
    parser.add_argument("--out-eval", default="model/evaluation")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--resolution", type=float, default=0.05)
    args = parser.parse_args()

    firms_path = Path(args.firms)
    era5_path = Path(args.era5)
    if not firms_path.exists():
        raise SystemExit(f"Missing FIRMS CSV: {firms_path}\n  Run: python data/firms/download_firms.py")
    if not era5_path.exists():
        raise SystemExit(f"Missing ERA5 parquet: {era5_path}\n  Run: python data/era5/process_era5.py --synthetic")

    bbox = BBox(
        min_lon=DEFAULT_BBOX[0], min_lat=DEFAULT_BBOX[1],
        max_lon=DEFAULT_BBOX[2], max_lat=DEFAULT_BBOX[3],
    )

    # Step 1: Prepare labels
    print("\n[1/5] Preparing FIRMS labels...")
    positives = prepare_firms_labels(firms_path, bbox, args.resolution)
    negatives = sample_negatives(positives, bbox, args.resolution, seed=args.seed)
    labels = pd.concat([positives, negatives], ignore_index=True)
    print(f"  Total labeled samples: {len(labels)}")

    # Step 2: Load ERA5 features
    print("\n[2/5] Loading ERA5 features...")
    era5 = pd.read_parquet(era5_path)
    era5["timestamp"] = pd.to_datetime(era5["timestamp"]).dt.tz_localize(None)
    era5["lat"] = era5["lat"].round(4)
    era5["lon"] = era5["lon"].round(4)
    era5_timestamps = era5["timestamp"].nunique()
    print(f"  ERA5 rows: {len(era5):,} ({era5_timestamps} unique timestamps)")
    if "_source" in era5.columns:
        print(f"  ERA5 source: {era5['_source'].iloc[0]}")
    else:
        print(f"  ERA5 source: parquet (unknown — check process_era5.py output)")

    # Step 3: Load terrain features (static, computed once)
    print("\n[3/5] Loading terrain features...")
    terrain = load_terrain_features(bbox, args.resolution, seed=args.seed)
    print(f"  Terrain grid cells: {len(terrain):,}")

    # Step 4: Merge everything
    print("\n[4/5] Merging features...")
    labels["lat"] = labels["lat"].round(4)
    labels["lon"] = labels["lon"].round(4)
    labels["timestamp"] = pd.to_datetime(labels["timestamp"]).dt.tz_localize(None)

    # Merge ERA5 (on lat, lon, timestamp)
    merged = labels.merge(era5, on=["lat", "lon", "timestamp"], how="left")
    # Merge terrain (on lat, lon only — terrain is static)
    merged = merged.merge(terrain, on=["lat", "lon"], how="left")

    before = len(merged)
    missing_era5 = merged[["cape", "dewpoint_depression"]].isna().any(axis=1).sum()
    missing_terrain = merged[["slope", "ndvi_dryness"]].isna().any(axis=1).sum()
    print(f"  ERA5 join misses: {missing_era5} rows (no matching lat/lon/timestamp)")
    print(f"  Terrain join misses: {missing_terrain} rows (no matching lat/lon)")
    merged = merged.dropna(subset=FEATURE_COLUMNS)
    print(f"  Merged samples: {before} -> {len(merged)} after dropping NaN")
    print(f"  Label distribution: {merged['label'].value_counts().to_dict()}")

    if len(merged) < 100:
        raise SystemExit("Too few samples after merge. Check ERA5/FIRMS data alignment.")

    X = merged[FEATURE_COLUMNS].to_numpy()
    y = merged["label"].to_numpy()

    # Step 5: Train XGBoost
    print("\n[5/5] Training XGBoost (5-fold CV)...")
    model = XGBClassifier(
        objective="binary:logistic",
        eval_metric="aucpr",
        scale_pos_weight=10,
        max_depth=6,
        learning_rate=0.1,
        n_estimators=200,
        n_jobs=-1,
        random_state=args.seed,
    )

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=args.seed)
    aucprs = []
    aucrocs = []
    for fold, (train_idx, test_idx) in enumerate(skf.split(X, y), 1):
        model.fit(X[train_idx], y[train_idx])
        probs = model.predict_proba(X[test_idx])[:, 1]
        ap = average_precision_score(y[test_idx], probs)
        auc = roc_auc_score(y[test_idx], probs)
        aucprs.append(ap)
        aucrocs.append(auc)
        print(f"  Fold {fold}: AUC-PR={ap:.4f}, AUC-ROC={auc:.4f}")

    print(f"\n  Mean AUC-PR:  {np.mean(aucprs):.4f} (+/- {np.std(aucprs):.4f})")
    print(f"  Mean AUC-ROC: {np.mean(aucrocs):.4f} (+/- {np.std(aucrocs):.4f})")

    # Final model on all data
    print("\nTraining final model on all data...")
    model.fit(X, y)

    out_model = Path(args.out_model)
    out_model.parent.mkdir(parents=True, exist_ok=True)
    model.save_model(str(out_model))
    print(f"  Saved model: {out_model}")

    # Feature importance
    importances = model.feature_importances_
    ranking = sorted(zip(FEATURE_COLUMNS, importances), key=lambda x: x[1], reverse=True)
    print("\nFeature importance:")
    for name, score in ranking:
        print(f"  {name}: {score:.4f}")

    # Evaluation on full dataset
    preds = model.predict(X)
    report = classification_report(y, preds, output_dict=True)
    cm = confusion_matrix(y, preds).tolist()

    out_eval = Path(args.out_eval)
    out_eval.mkdir(parents=True, exist_ok=True)
    (out_eval / "classification_report.json").write_text(json.dumps(report, indent=2))
    (out_eval / "confusion_matrix.json").write_text(json.dumps({"matrix": cm}, indent=2))
    print(f"\nSaved evaluation to {out_eval}/")

    # Save CV results too
    cv_results = {
        "aucpr_mean": float(np.mean(aucprs)),
        "aucpr_std": float(np.std(aucprs)),
        "aucroc_mean": float(np.mean(aucrocs)),
        "aucroc_std": float(np.std(aucrocs)),
        "feature_importance": {name: float(score) for name, score in ranking},
        "n_samples": len(merged),
        "n_positives": int(y.sum()),
        "n_negatives": int((1 - y).sum()),
    }
    (out_eval / "cv_results.json").write_text(json.dumps(cv_results, indent=2))

    print("\nDone!")


if __name__ == "__main__":
    main()
