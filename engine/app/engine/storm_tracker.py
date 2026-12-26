"""
Storm Tracker — loads processed storm cell data and provides
real storm cells for collision detection.

This module replaces synthetic storm cell generation with cells
derived from real atmospheric observations (ERA5 CAPE fields or
NLDN lightning data).

Usage:
    from app.engine.storm_tracker import get_real_storm_cells
    cells = get_real_storm_cells(bbox, timestamp)
"""
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

import pandas as pd

from app.models import BBox, StormCell

STORM_CELLS_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "lightning" / "storm_cells_aug2020.parquet"

# Cache loaded data
_cached_df: Optional[pd.DataFrame] = None


def _load_storm_cells() -> pd.DataFrame:
    """Load and cache the storm cell parquet file."""
    global _cached_df
    if _cached_df is not None:
        return _cached_df

    if not STORM_CELLS_PATH.exists():
        raise FileNotFoundError(
            f"Storm cell data not found at {STORM_CELLS_PATH}. "
            "Run: python data/lightning/process_lightning.py"
        )

    df = pd.read_parquet(STORM_CELLS_PATH)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    _cached_df = df
    return _cached_df


def get_real_storm_cells(
    bbox: BBox,
    timestamp: datetime,
    time_window_hours: float = 1.0,
) -> List[StormCell]:
    """
    Return storm cells active at a given time within the bounding box.

    This is the integration interface — when wired into the main pipeline,
    it replaces the synthetic get_storm_cells() provider method.

    Args:
        bbox: Geographic bounding box to filter cells.
        timestamp: Target time to query cells for.
        time_window_hours: Window around timestamp to include cells (±hours).

    Returns:
        List of StormCell objects matching the spatial and temporal filters.
    """
    df = _load_storm_cells()

    ts = pd.Timestamp(timestamp)
    # Ensure tz-naive comparison (parquet timestamps are tz-naive)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    window = timedelta(hours=time_window_hours)

    # Temporal filter
    mask_time = (df["timestamp"] >= ts - window) & (df["timestamp"] <= ts + window)

    # Spatial filter — cell center within bbox
    mask_space = (
        (df["center_lat"] >= bbox.min_lat) &
        (df["center_lat"] <= bbox.max_lat) &
        (df["center_lon"] >= bbox.min_lon) &
        (df["center_lon"] <= bbox.max_lon)
    )

    filtered = df[mask_time & mask_space]

    # Deduplicate: if a cell has multiple observations in the window,
    # use the one closest to the target timestamp
    if not filtered.empty:
        filtered = filtered.copy()
        filtered["_time_diff"] = (filtered["timestamp"] - ts).abs()
        filtered = filtered.sort_values("_time_diff").drop_duplicates(
            subset=["cell_id"], keep="first"
        )

    cells = []
    for _, row in filtered.iterrows():
        speed = row["speed_kmh"]
        bearing = row["bearing_deg"]

        # For first observations (speed=0), assign a default
        # based on prevailing wind in the region (SW flow ~230°, ~25 km/h)
        if speed == 0:
            speed = 25.0
            bearing = 230.0

        cells.append(StormCell(
            id=str(row["cell_id"]),
            center_lat=float(row["center_lat"]),
            center_lon=float(row["center_lon"]),
            radius_km=float(row["radius_km"]),
            speed_kmh=float(speed),
            bearing_deg=float(bearing),
            cape_max=float(row["cape_max"]),
        ))

    return cells


def get_storm_cell_stats() -> dict:
    """Return summary statistics about the loaded storm cell dataset."""
    df = _load_storm_cells()

    moving = df[df["speed_kmh"] > 0]

    return {
        "total_observations": len(df),
        "unique_cells": df["cell_id"].nunique(),
        "date_range": (str(df["timestamp"].min()), str(df["timestamp"].max())),
        "speed_stats": {
            "mean": round(moving["speed_kmh"].mean(), 1) if not moving.empty else 0,
            "median": round(moving["speed_kmh"].median(), 1) if not moving.empty else 0,
            "max": round(moving["speed_kmh"].max(), 1) if not moving.empty else 0,
        },
        "cape_stats": {
            "mean": round(df["cape_max"].mean(), 0),
            "max": round(df["cape_max"].max(), 0),
        },
    }
