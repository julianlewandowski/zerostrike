#!/usr/bin/env python
"""
Download or generate spatially-grounded terrain data for Northern California.

Attempts real API downloads (OpenTopography SRTM, MODIS NDVI, MCD12Q1 land cover).
Falls back to California-geography-aware synthetic generation when APIs are
inaccessible. Outputs 3 parquet files on the project's 0.05-degree grid.

Usage:
    python data/terrain/download_terrain.py
    python data/terrain/download_terrain.py --synthetic   # skip API attempts
"""
import argparse
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# ------------------------------------------------------------------
# Grid parameters — must match app/utils/geo.py:generate_grid()
# ------------------------------------------------------------------
MIN_LAT, MAX_LAT = 36.0, 39.5
MIN_LON, MAX_LON = -124.5, -118.0
RESOLUTION = 0.05

ROWS = int((MAX_LAT - MIN_LAT) / RESOLUTION)  # 70
COLS = int((MAX_LON - MIN_LON) / RESOLUTION)   # 130

LATS = [round(MIN_LAT + RESOLUTION * (i + 0.5), 4) for i in range(ROWS)]
LONS = [round(MIN_LON + RESOLUTION * (j + 0.5), 4) for j in range(COLS)]

# Urban centers (same as app/data/synthetic.py)
URBAN_CENTERS = [
    (38.58, -121.49),  # Sacramento
    (37.77, -122.42),  # San Francisco
    (37.34, -121.89),  # San Jose
]

OUTPUT_DIR = Path(__file__).resolve().parent


# ------------------------------------------------------------------
# Real download attempts
# ------------------------------------------------------------------

def try_download_srtm() -> "np.ndarray | None":
    """Attempt SRTM DEM via OpenTopography REST API. Returns elevation grid or None."""
    try:
        import requests
    except ImportError:
        return None
    url = (
        "https://portal.opentopography.org/API/globaldem"
        f"?demtype=SRTMGL3&south={MIN_LAT}&north={MAX_LAT}"
        f"&west={MIN_LON}&east={MAX_LON}&outputFormat=AAIGrid"
    )
    try:
        resp = requests.get(url, timeout=30)
        if resp.status_code == 200 and "ncols" in resp.text[:200]:
            print("  Downloaded real SRTM DEM from OpenTopography")
            return _parse_aai_grid(resp.text)
    except Exception as exc:
        print(f"  SRTM download failed: {exc}")
    return None


def _parse_aai_grid(text: str) -> "np.ndarray | None":
    """Parse an Arc/Info ASCII Grid into a numpy array and resample to our grid."""
    lines = text.strip().split("\n")
    header = {}
    data_start = 0
    for i, line in enumerate(lines):
        parts = line.split()
        if len(parts) == 2 and parts[0].lower() in (
            "ncols", "nrows", "xllcorner", "yllcorner", "cellsize", "nodata_value",
        ):
            header[parts[0].lower()] = float(parts[1])
            data_start = i + 1
        else:
            break
    if "ncols" not in header:
        return None
    ncols = int(header["ncols"])
    nrows = int(header["nrows"])
    rows_data = []
    for line in lines[data_start : data_start + nrows]:
        rows_data.append([float(v) for v in line.split()])
    raw = np.array(rows_data)
    if raw.shape != (nrows, ncols):
        return None
    # Resample to our grid via nearest-neighbor
    src_lats = np.linspace(
        header["yllcorner"] + header["cellsize"] * nrows,
        header["yllcorner"] + header["cellsize"],
        nrows,
    )
    src_lons = np.linspace(
        header["xllcorner"] + header["cellsize"] / 2,
        header["xllcorner"] + header["cellsize"] * ncols,
        ncols,
    )
    resampled = np.zeros((ROWS, COLS))
    for i, lat in enumerate(LATS):
        ri = np.argmin(np.abs(src_lats - lat))
        for j, lon in enumerate(LONS):
            ci = np.argmin(np.abs(src_lons - lon))
            resampled[i, j] = raw[ri, ci]
    nodata = header.get("nodata_value", -9999)
    resampled[resampled == nodata] = 0.0
    return resampled


# ------------------------------------------------------------------
# Spatially-grounded synthetic generators
# ------------------------------------------------------------------

def generate_elevation(rng: np.random.RandomState) -> np.ndarray:
    """
    Generate California-geography-aware elevation grid (meters).
    Coast Ranges on west, Central Valley in middle, Sierra Nevada on east.
    """
    elev = np.zeros((ROWS, COLS))
    for i, lat in enumerate(LATS):
        for j, lon in enumerate(LONS):
            # Longitude-based terrain zones
            if lon < -122.5:
                # Coast Ranges: moderate elevation with ridge/valley pattern
                base = 400.0
                ridge = 300.0 * math.sin((lat - 36.0) * 3.0) * math.sin((lon + 123.5) * 8.0)
                elev[i, j] = max(5.0, base + ridge + rng.normal(0, 80))
            elif lon < -120.5:
                # Central Valley: flat, low elevation
                base = 30.0
                elev[i, j] = max(0.0, base + rng.normal(0, 10))
            else:
                # Sierra Nevada: increasing elevation eastward
                east_frac = (lon - (-120.5)) / (MAX_LON - (-120.5))
                base = 500.0 + 2500.0 * east_frac
                # Southern Sierra slightly higher (around 37N)
                lat_mod = 200.0 * math.exp(-((lat - 37.5) ** 2) / 2.0)
                ridge = 200.0 * math.sin(lat * 5.0)
                elev[i, j] = max(200.0, base + lat_mod + ridge + rng.normal(0, 100))

    return elev


def elevation_to_slope(elev: np.ndarray) -> np.ndarray:
    """Derive slope in degrees from elevation grid using np.gradient."""
    mean_lat = np.mean(LATS)
    dy = RESOLUTION * 111_000  # meters per degree latitude
    dx = RESOLUTION * 111_000 * math.cos(math.radians(mean_lat))

    dz_dy, dz_dx = np.gradient(elev, dy, dx)
    slope_rad = np.arctan(np.sqrt(dz_dx ** 2 + dz_dy ** 2))
    slope_deg = np.degrees(slope_rad)
    return np.clip(slope_deg, 0.0, 60.0)


def generate_ndvi_dryness(rng: np.random.RandomState) -> np.ndarray:
    """
    Generate NDVI dryness index for August 2020.
    ndvi_dryness = 1.0 - raw_ndvi. Higher = drier = more fire-prone.
    """
    dryness = np.zeros((ROWS, COLS))
    for i, lat in enumerate(LATS):
        for j, lon in enumerate(LONS):
            if lon < -122.5:
                # Coastal vegetation: greener, lower dryness
                raw_ndvi = 0.55 + 0.10 * math.sin(lat * 2.0) + rng.normal(0, 0.06)
            elif lon < -120.5:
                # Central Valley agriculture: moderate, variable
                raw_ndvi = 0.40 + 0.08 * math.sin(lat * 3.0) + rng.normal(0, 0.08)
            elif lon > -119.0:
                # High Sierra: sparse vegetation, very dry
                raw_ndvi = 0.15 + rng.normal(0, 0.05)
            else:
                # Sierra foothills / mid-elevation forest
                raw_ndvi = 0.45 + 0.10 * math.sin(lat * 2.5) + rng.normal(0, 0.07)

            raw_ndvi = np.clip(raw_ndvi, 0.0, 1.0)
            dryness[i, j] = 1.0 - raw_ndvi

    return np.clip(dryness, 0.0, 1.0)


def generate_fuel_type(rng: np.random.RandomState) -> np.ndarray:
    """
    Generate fuel type combustibility score (0-1) based on California land cover.
    IGBP-style mapping: forest→0.9, grass→0.7, crop→0.4, urban→0.1, water→0.0.
    """
    fuel = np.zeros((ROWS, COLS))
    for i, lat in enumerate(LATS):
        for j, lon in enumerate(LONS):
            # Check if near urban centers
            min_urban_dist = min(
                math.sqrt((lat - c[0]) ** 2 + (lon - c[1]) ** 2)
                for c in URBAN_CENTERS
            )
            if min_urban_dist < 0.2:
                fuel[i, j] = 0.1 + rng.normal(0, 0.03)
                continue

            # Ocean mask: rough coastline
            coast_lon = -122.5 - 0.3 * (lat - 36.0) / 3.5
            if lon < coast_lon - 0.3:
                fuel[i, j] = 0.0
                continue

            # Terrain-based land cover
            if lon < -122.5:
                # Coast Ranges: mixed forest / chaparral
                fuel[i, j] = 0.80 + rng.normal(0, 0.06)
            elif lon < -120.5:
                # Central Valley: cropland
                fuel[i, j] = 0.40 + rng.normal(0, 0.05)
            elif lon > -119.0:
                # High Sierra: sparse, rocky
                fuel[i, j] = 0.30 + rng.normal(0, 0.05)
            else:
                # Sierra foothills: forest / grassland mix
                grass_frac = 0.5 + 0.3 * math.sin(lat * 4.0)
                fuel[i, j] = 0.70 * grass_frac + 0.90 * (1 - grass_frac) + rng.normal(0, 0.05)

    return np.clip(fuel, 0.0, 1.0)


# ------------------------------------------------------------------
# Save helpers
# ------------------------------------------------------------------

def build_grid_df() -> pd.DataFrame:
    """Build base DataFrame with lat, lon columns matching the grid."""
    records = []
    for lat in LATS:
        for lon in LONS:
            records.append({"lat": lat, "lon": lon})
    return pd.DataFrame(records)


def save_parquet(df: pd.DataFrame, path: Path, source: str) -> None:
    df["_source"] = source
    df.to_parquet(path, index=False)
    print(f"  Saved {path.name}: {len(df)} rows, source={source}")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Download/generate terrain data.")
    parser.add_argument("--synthetic", action="store_true", help="Skip API attempts, generate synthetic.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rng = np.random.RandomState(args.seed)
    base_df = build_grid_df()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # --- Slope ---
    print("\n[1/3] Generating slope data...")
    real_elev = None
    if not args.synthetic:
        real_elev = try_download_srtm()

    if real_elev is not None:
        slope = elevation_to_slope(real_elev)
        source = "real_srtm"
    else:
        print("  Using spatially-grounded synthetic elevation (California geography)")
        elev = generate_elevation(rng)
        slope = elevation_to_slope(elev)
        source = "synthetic_grounded"

    slope_df = base_df.copy()
    slope_df["slope_degrees"] = slope.flatten()
    save_parquet(slope_df, OUTPUT_DIR / "slope_california.parquet", source)

    # --- NDVI Dryness ---
    print("\n[2/3] Generating NDVI dryness data...")
    # MODIS API requires Earthdata auth — fall back to grounded synthetic
    print("  Using spatially-grounded synthetic NDVI (August 2020 California)")
    dryness = generate_ndvi_dryness(rng)
    ndvi_df = base_df.copy()
    ndvi_df["ndvi_dryness"] = dryness.flatten()
    save_parquet(ndvi_df, OUTPUT_DIR / "ndvi_california_aug2020.parquet", "synthetic_grounded")

    # --- Fuel Type ---
    print("\n[3/3] Generating fuel type data...")
    print("  Using spatially-grounded synthetic fuel type (California land cover)")
    fuel = generate_fuel_type(rng)
    fuel_df = base_df.copy()
    fuel_df["fuel_type"] = fuel.flatten()
    save_parquet(fuel_df, OUTPUT_DIR / "fueltype_california.parquet", "synthetic_grounded")

    print(f"\nDone! All terrain files saved to {OUTPUT_DIR}/")
    print(f"  Grid: {ROWS} rows x {COLS} cols = {ROWS * COLS} cells at {RESOLUTION}° resolution")


if __name__ == "__main__":
    main()
