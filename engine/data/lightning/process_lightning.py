#!/usr/bin/env python
"""
Process lightning data or ERA5 atmospheric fields into storm cell tracks.

Two modes:
1. Lightning mode: If data/lightning/lightning_aug2020.csv exists, cluster
   strikes within 30km / 1-hour windows into storm cells and track movement.
2. ERA5 mode (default fallback): Load processed ERA5 features, threshold
   CAPE > 500 J/kg, cluster spatially with DBSCAN, and track clusters
   across hourly timesteps to derive speed and bearing.

Output:
    data/lightning/storm_cells_aug2020.parquet
    Columns: cell_id, timestamp, center_lat, center_lon, radius_km,
             speed_kmh, bearing_deg, cape_max, strike_count

Usage:
    python data/lightning/process_lightning.py
    python data/lightning/process_lightning.py --mode era5
    python data/lightning/process_lightning.py --mode lightning
"""
import argparse
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).parent
ERA5_PARQUET = Path(__file__).resolve().parent.parent / "era5" / "processed" / "era5_features_aug2020.parquet"
LIGHTNING_CSV = DATA_DIR / "lightning_aug2020.csv"
OUTPUT_FILE = DATA_DIR / "storm_cells_aug2020.parquet"

# Physical thresholds
CAPE_THRESHOLD = 500.0       # J/kg — convective potential
DBSCAN_EPS_KM = 30.0         # Spatial clustering radius
MIN_CLUSTER_POINTS = 3       # Minimum grid cells per storm
TRACKING_MAX_DIST_KM = 80.0  # Max distance for cell-to-cell matching across hours
TRACKING_MAX_HOURS = 2        # Max gap for matching


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points in km."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return R * 2 * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    """Bearing from point 1 to point 2 in degrees (0=N, 90=E)."""
    dlon = math.radians(lon2 - lon1)
    lat1_r = math.radians(lat1)
    lat2_r = math.radians(lat2)
    x = math.sin(dlon) * math.cos(lat2_r)
    y = (math.cos(lat1_r) * math.sin(lat2_r) -
         math.sin(lat1_r) * math.cos(lat2_r) * math.cos(dlon))
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def cluster_dbscan(lats, lons, eps_km):
    """Simple DBSCAN clustering using haversine distance."""
    n = len(lats)
    labels = [-1] * n
    cluster_id = 0
    visited = [False] * n

    for i in range(n):
        if visited[i]:
            continue
        visited[i] = True

        # Find neighbors
        neighbors = []
        for j in range(n):
            if haversine_km(lats[i], lons[i], lats[j], lons[j]) <= eps_km:
                neighbors.append(j)

        if len(neighbors) < MIN_CLUSTER_POINTS:
            continue

        labels[i] = cluster_id
        seed_set = list(neighbors)
        k = 0
        while k < len(seed_set):
            q = seed_set[k]
            if not visited[q]:
                visited[q] = True
                q_neighbors = []
                for j in range(n):
                    if haversine_km(lats[q], lons[q], lats[j], lons[j]) <= eps_km:
                        q_neighbors.append(j)
                if len(q_neighbors) >= MIN_CLUSTER_POINTS:
                    seed_set.extend(q_neighbors)
            if labels[q] == -1:
                labels[q] = cluster_id
            k += 1

        cluster_id += 1

    return labels


def process_era5() -> pd.DataFrame:
    """
    Derive storm cells from ERA5 CAPE fields.

    1. Load processed ERA5 features
    2. Threshold CAPE > 500 J/kg per timestep
    3. Cluster adjacent high-CAPE cells spatially using DBSCAN
    4. Track clusters across consecutive hours to derive speed and bearing
    """
    print("Loading ERA5 features...")
    df = pd.read_parquet(ERA5_PARQUET)
    print(f"  Loaded {len(df):,} rows, columns: {df.columns.tolist()}")
    print(f"  Date range: {df['timestamp'].min()} to {df['timestamp'].max()}")
    print(f"  CAPE range: {df['cape'].min():.0f} to {df['cape'].max():.0f} J/kg")

    # Filter to high-CAPE cells
    high_cape = df[df["cape"] >= CAPE_THRESHOLD].copy()
    print(f"\n  High-CAPE cells (>= {CAPE_THRESHOLD} J/kg): {len(high_cape):,} "
          f"({100 * len(high_cape) / len(df):.1f}%)")

    if high_cape.empty:
        print("  ERROR: No high-CAPE cells found. Cannot derive storm cells.")
        return pd.DataFrame()

    # Ensure timestamp is datetime
    high_cape["timestamp"] = pd.to_datetime(high_cape["timestamp"])

    # Get unique timestamps
    timestamps = sorted(high_cape["timestamp"].unique())
    print(f"  Timestamps with convective activity: {len(timestamps)}")

    # Cluster per timestamp
    print("\nClustering storm cells per timestep...")
    all_clusters = []

    for ts in timestamps:
        ts_data = high_cape[high_cape["timestamp"] == ts]
        if len(ts_data) < MIN_CLUSTER_POINTS:
            continue

        lats = ts_data["lat"].values
        lons = ts_data["lon"].values
        capes = ts_data["cape"].values

        labels = cluster_dbscan(lats.tolist(), lons.tolist(), DBSCAN_EPS_KM)

        # Build cluster summaries
        unique_labels = set(l for l in labels if l >= 0)
        for cl in unique_labels:
            mask = [i for i, l in enumerate(labels) if l == cl]
            cl_lats = lats[mask]
            cl_lons = lons[mask]
            cl_capes = capes[mask]

            # Compute centroid and radius
            center_lat = float(np.mean(cl_lats))
            center_lon = float(np.mean(cl_lons))

            # Radius = max distance from centroid to any member
            max_dist = 0.0
            for i in mask:
                d = haversine_km(center_lat, center_lon, lats[i], lons[i])
                max_dist = max(max_dist, d)
            radius_km = max(max_dist, 10.0)  # Minimum 10 km

            all_clusters.append({
                "timestamp": pd.Timestamp(ts),
                "center_lat": center_lat,
                "center_lon": center_lon,
                "radius_km": round(radius_km, 1),
                "cape_max": float(np.max(cl_capes)),
                "n_cells": len(mask),
            })

    if not all_clusters:
        print("  ERROR: No clusters formed.")
        return pd.DataFrame()

    clusters_df = pd.DataFrame(all_clusters)
    print(f"  Total cluster observations: {len(clusters_df):,}")

    # Track clusters across time
    print("\nTracking storm cells across timesteps...")
    return _track_clusters(clusters_df)


def _track_clusters(clusters_df: pd.DataFrame) -> pd.DataFrame:
    """
    Match clusters across consecutive timesteps to form cell tracks.
    Uses nearest-centroid matching within TRACKING_MAX_DIST_KM.
    """
    timestamps = sorted(clusters_df["timestamp"].unique())
    next_cell_id = 0
    active_tracks = {}  # cell_id -> last observation dict
    all_records = []

    for ts in timestamps:
        ts_clusters = clusters_df[clusters_df["timestamp"] == ts].to_dict("records")

        # Try to match each cluster to an existing track
        matched_clusters = set()
        matched_tracks = set()

        # Build distance matrix
        matches = []
        for ci, cluster in enumerate(ts_clusters):
            for cell_id, last_obs in active_tracks.items():
                if cell_id in matched_tracks:
                    continue
                hours_gap = (cluster["timestamp"] - last_obs["timestamp"]).total_seconds() / 3600
                if hours_gap > TRACKING_MAX_HOURS or hours_gap <= 0:
                    continue
                dist = haversine_km(
                    last_obs["center_lat"], last_obs["center_lon"],
                    cluster["center_lat"], cluster["center_lon"],
                )
                if dist <= TRACKING_MAX_DIST_KM:
                    matches.append((dist, ci, cell_id, hours_gap))

        # Greedy matching: closest first
        matches.sort()
        for dist, ci, cell_id, hours_gap in matches:
            if ci in matched_clusters or cell_id in matched_tracks:
                continue

            cluster = ts_clusters[ci]
            last_obs = active_tracks[cell_id]

            # Compute speed and bearing from previous position
            speed = dist / hours_gap  # km/h
            brng = bearing_deg(
                last_obs["center_lat"], last_obs["center_lon"],
                cluster["center_lat"], cluster["center_lon"],
            )

            record = {
                "cell_id": cell_id,
                "timestamp": cluster["timestamp"],
                "center_lat": cluster["center_lat"],
                "center_lon": cluster["center_lon"],
                "radius_km": cluster["radius_km"],
                "speed_kmh": round(speed, 1),
                "bearing_deg": round(brng, 1),
                "cape_max": cluster["cape_max"],
                "strike_count": 0,
            }
            all_records.append(record)
            active_tracks[cell_id] = cluster
            matched_clusters.add(ci)
            matched_tracks.add(cell_id)

        # New tracks for unmatched clusters
        for ci, cluster in enumerate(ts_clusters):
            if ci in matched_clusters:
                continue
            cell_id = f"storm-{next_cell_id:04d}"
            next_cell_id += 1

            record = {
                "cell_id": cell_id,
                "timestamp": cluster["timestamp"],
                "center_lat": cluster["center_lat"],
                "center_lon": cluster["center_lon"],
                "radius_km": cluster["radius_km"],
                "speed_kmh": 0.0,  # No movement info for first observation
                "bearing_deg": 0.0,
                "cape_max": cluster["cape_max"],
                "strike_count": 0,
            }
            all_records.append(record)
            active_tracks[cell_id] = cluster

        # Expire old tracks
        expired = [
            cid for cid, obs in active_tracks.items()
            if (ts - obs["timestamp"]).total_seconds() / 3600 > TRACKING_MAX_HOURS
        ]
        for cid in expired:
            del active_tracks[cid]

    result = pd.DataFrame(all_records)
    return result


def process_lightning() -> pd.DataFrame:
    """
    Process raw lightning strike CSV into storm cell tracks.

    1. Load strikes from CSV
    2. Cluster strikes within 30km / 1-hour windows
    3. Track clusters across time to derive speed and bearing
    """
    print("Loading lightning strike data...")
    df = pd.read_csv(LIGHTNING_CSV)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    print(f"  Loaded {len(df):,} strikes")

    # Round timestamps to nearest hour for grouping
    df["hour"] = df["timestamp"].dt.floor("h")

    all_clusters = []
    for hour, group in df.groupby("hour"):
        if len(group) < MIN_CLUSTER_POINTS:
            continue

        lats = group["lat"].values
        lons = group["lon"].values

        labels = cluster_dbscan(lats.tolist(), lons.tolist(), DBSCAN_EPS_KM)

        unique_labels = set(l for l in labels if l >= 0)
        for cl in unique_labels:
            mask = [i for i, l in enumerate(labels) if l == cl]
            cl_lats = lats[mask]
            cl_lons = lons[mask]

            center_lat = float(np.mean(cl_lats))
            center_lon = float(np.mean(cl_lons))

            max_dist = max(
                haversine_km(center_lat, center_lon, lats[i], lons[i])
                for i in mask
            )
            radius_km = max(max_dist, 10.0)

            all_clusters.append({
                "timestamp": pd.Timestamp(hour),
                "center_lat": center_lat,
                "center_lon": center_lon,
                "radius_km": round(radius_km, 1),
                "cape_max": 0.0,  # Not available from lightning data alone
                "n_cells": len(mask),
                "strike_count": len(mask),
            })

    if not all_clusters:
        print("  No clusters formed from lightning data.")
        return pd.DataFrame()

    clusters_df = pd.DataFrame(all_clusters)
    print(f"  Formed {len(clusters_df)} cluster observations")

    return _track_clusters(clusters_df)


def _print_summary(df: pd.DataFrame):
    """Print summary statistics for processed storm cells."""
    if df.empty:
        print("  No storm cells to summarize.")
        return

    print(f"\n{'=' * 60}")
    print(f"  STORM CELL TRACKING SUMMARY")
    print(f"{'=' * 60}")
    print(f"  Output: {OUTPUT_FILE}")
    print(f"  Total observations: {len(df):,}")

    unique_cells = df["cell_id"].nunique()
    print(f"  Unique storm cells: {unique_cells}")

    # Track length distribution
    track_lengths = df.groupby("cell_id").size()
    print(f"  Track length (observations):")
    print(f"    min={track_lengths.min()}, median={track_lengths.median():.0f}, "
          f"max={track_lengths.max()}, mean={track_lengths.mean():.1f}")

    # Speed distribution (exclude first observations with speed=0)
    moving = df[df["speed_kmh"] > 0]
    if not moving.empty:
        print(f"\n  Speed distribution (km/h) [{len(moving)} moving obs]:")
        print(f"    min={moving['speed_kmh'].min():.1f}, "
              f"median={moving['speed_kmh'].median():.1f}, "
              f"max={moving['speed_kmh'].max():.1f}, "
              f"mean={moving['speed_kmh'].mean():.1f}")

    # Bearing distribution
    if not moving.empty:
        print(f"  Bearing distribution (deg):")
        print(f"    min={moving['bearing_deg'].min():.1f}, "
              f"median={moving['bearing_deg'].median():.1f}, "
              f"max={moving['bearing_deg'].max():.1f}")

    # CAPE distribution
    if "cape_max" in df.columns and df["cape_max"].max() > 0:
        print(f"\n  CAPE max distribution (J/kg):")
        print(f"    min={df['cape_max'].min():.0f}, "
              f"median={df['cape_max'].median():.0f}, "
              f"max={df['cape_max'].max():.0f}")

    # Temporal distribution
    df_ts = df.copy()
    df_ts["date"] = pd.to_datetime(df_ts["timestamp"]).dt.date
    daily_counts = df_ts.groupby("date")["cell_id"].nunique()
    print(f"\n  Daily cell counts:")

    # Show key periods
    siege_dates = [d for d in daily_counts.index
                   if hasattr(d, "day") and 15 <= d.day <= 19 and hasattr(d, "month") and d.month == 8]
    pre_siege = [d for d in daily_counts.index
                 if hasattr(d, "day") and 1 <= d.day <= 10 and hasattr(d, "month") and d.month == 8]

    if pre_siege:
        avg_pre = daily_counts[pre_siege].mean()
        print(f"    Aug 1–10 (baseline):  avg {avg_pre:.1f} cells/day")
    if siege_dates:
        avg_siege = daily_counts[siege_dates].mean()
        print(f"    Aug 15–19 (siege):    avg {avg_siege:.1f} cells/day")

    # Radius distribution
    print(f"\n  Radius distribution (km):")
    print(f"    min={df['radius_km'].min():.1f}, "
          f"median={df['radius_km'].median():.1f}, "
          f"max={df['radius_km'].max():.1f}")

    print(f"{'=' * 60}")


def main():
    parser = argparse.ArgumentParser(description="Process lightning/ERA5 data into storm cell tracks.")
    parser.add_argument("--mode", choices=["auto", "era5", "lightning"], default="auto",
                        help="Data source mode (default: auto-detect)")
    args = parser.parse_args()

    print("=" * 60)
    print("ZeroStrike — Storm Cell Processing Pipeline")
    print("=" * 60)

    mode = args.mode

    if mode == "auto":
        if LIGHTNING_CSV.exists():
            print(f"  Found lightning data: {LIGHTNING_CSV}")
            mode = "lightning"
        elif ERA5_PARQUET.exists():
            print(f"  Found ERA5 features: {ERA5_PARQUET}")
            mode = "era5"
        else:
            print("  ERROR: No data source found.")
            print(f"    Expected: {LIGHTNING_CSV}")
            print(f"         or: {ERA5_PARQUET}")
            print("  Run download_lightning.py or process_era5.py first.")
            return 1

    if mode == "lightning":
        print(f"\nMode: Lightning strike clustering")
        df = process_lightning()
    else:
        print(f"\nMode: ERA5 CAPE-derived storm cells")
        df = process_era5()

    if df.empty:
        print("  No storm cells produced. Check input data.")
        return 1

    # Save output
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUTPUT_FILE, index=False)
    print(f"\n  Saved to {OUTPUT_FILE}")

    _print_summary(df)
    return 0


if __name__ == "__main__":
    sys.exit(main())
