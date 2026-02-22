#!/usr/bin/env python
"""
Process ERA5 GRIB files into a feature parquet for model training.

Usage:
    # After downloading GRIB files:
    python data/era5/process_era5.py

    # Generate synthetic ERA5 features (if GRIB not yet downloaded):
    python data/era5/process_era5.py --synthetic

Output:
    data/era5/processed/era5_features_aug2020.parquet
    Columns: lat, lon, timestamp, cape, dewpoint_depression,
             cloud_base_height_m, low_level_rh, wind_speed_kmh,
             wind_direction_deg, precip_efficiency
"""
import argparse
import math
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd


def build_target_grid(resolution: float = 0.05):
    """Build the 0.05-degree target grid for Northern California."""
    west, south, east, north = -124.5, 36.0, -118.0, 39.5
    lat_vals = np.arange(south + resolution / 2, north, resolution)
    lon_vals = np.arange(west + resolution / 2, east, resolution)
    return lat_vals, lon_vals


def wind_direction(u, v):
    """Meteorological wind direction (degrees from which wind blows)."""
    return (np.degrees(np.arctan2(u, v)) + 180) % 360


def _open_grib_var(path: str, filter_keys: dict, label: str):
    """Open a single variable from a GRIB file using filter_by_keys."""
    import xarray as xr

    try:
        ds = xr.open_dataset(
            path,
            engine="cfgrib",
            backend_kwargs={"filter_by_keys": filter_keys},
        )
        print(f"  {label}... OK  {dict(ds.sizes)}")
        return ds
    except Exception:
        # Retry without index cache
        try:
            ds = xr.open_dataset(
                path,
                engine="cfgrib",
                backend_kwargs={
                    "filter_by_keys": filter_keys,
                    "indexpath": "",
                },
            )
            print(f"  {label}... OK (reindexed)  {dict(ds.sizes)}")
            return ds
        except Exception as exc:
            print(f"  {label}... FAILED: {exc}")
            return None


def _fix_longitude(ds):
    """Convert 0-360 longitude convention to -180-180 if needed."""
    if "longitude" in ds.dims and float(ds.longitude.max()) > 180:
        lon = ((ds.longitude + 180) % 360) - 180
        ds = ds.assign_coords(longitude=lon).sortby("longitude")
    return ds


def process_grib(pressure_path: str, single_path: str, resolution: float) -> pd.DataFrame:
    """Process real ERA5 GRIB files into a feature dataframe."""
    import xarray as xr

    lat_vals, lon_vals = build_target_grid(resolution)

    # ------------------------------------------------------------------
    # Pressure-level variables — open each separately to avoid conflicts
    # ------------------------------------------------------------------
    print("\nLoading pressure-level variables...")

    ds_u = _open_grib_var(
        pressure_path,
        {"shortName": "u", "typeOfLevel": "isobaricInhPa"},
        "U-wind (u)",
    )
    ds_v = _open_grib_var(
        pressure_path,
        {"shortName": "v", "typeOfLevel": "isobaricInhPa"},
        "V-wind (v)",
    )

    if ds_u is None or ds_v is None:
        raise RuntimeError(
            "Could not load wind components from pressure-level GRIB.\n"
            "  Try: python data/era5/process_era5.py --synthetic"
        )

    ds_u = _fix_longitude(ds_u)
    ds_v = _fix_longitude(ds_v)

    # ------------------------------------------------------------------
    # Single-level variables — open each independently to avoid the
    # dimension conflict between accumulated fields (tp has step dim)
    # and instantaneous fields (t2m, d2m, cape, sp).
    # ------------------------------------------------------------------
    print("\nLoading single-level variables...")

    ds_cape = _open_grib_var(single_path, {"shortName": "cape"}, "CAPE")
    ds_t2m = _open_grib_var(single_path, {"shortName": "2t"}, "2m temperature (2t)")
    ds_d2m = _open_grib_var(single_path, {"shortName": "2d"}, "2m dewpoint (2d)")
    ds_sp = _open_grib_var(single_path, {"shortName": "sp"}, "Surface pressure (sp)")

    # tp is accumulated and may have step dimension — load separately, optional
    ds_tp = _open_grib_var(single_path, {"shortName": "tp"}, "Total precipitation (tp)")

    # Verify we have the essential fields
    missing = []
    for name, ds in [("CAPE", ds_cape), ("2m temp", ds_t2m), ("2m dewpoint", ds_d2m)]:
        if ds is None:
            missing.append(name)
    if missing:
        raise RuntimeError(
            f"Could not load essential single-level fields: {missing}\n"
            "  Try: python data/era5/process_era5.py --synthetic"
        )

    # Fix longitude on all datasets
    for ds in [ds_cape, ds_t2m, ds_d2m, ds_sp, ds_tp]:
        if ds is not None:
            ds = _fix_longitude(ds)

    # Match latitude orientation of source data
    if float(ds_t2m.latitude[0]) > float(ds_t2m.latitude[-1]):
        lat_vals = lat_vals[::-1]

    # ------------------------------------------------------------------
    # Interpolate each dataset to target grid
    # ------------------------------------------------------------------
    print("\nInterpolating to target grid...")

    def interp(ds):
        return ds.interp(latitude=lat_vals, longitude=lon_vals)

    ds_u_i = interp(ds_u)
    ds_v_i = interp(ds_v)
    ds_cape_i = interp(ds_cape)
    ds_t2m_i = interp(ds_t2m)
    ds_d2m_i = interp(ds_d2m)

    print(f"  Grid: {len(lat_vals)} lats x {len(lon_vals)} lons")

    # ------------------------------------------------------------------
    # Derive features
    # ------------------------------------------------------------------
    print("\nDeriving features...")

    # CAPE — already in J/kg
    cape_var = _find_var(ds_cape_i, ["cape"])
    cape = ds_cape_i[cape_var]
    print(f"  CAPE: {float(cape.min()):.0f} to {float(cape.max()):.0f} J/kg")

    # Temperature and dewpoint
    t2m_var = _find_var(ds_t2m_i, ["t2m", "2t"])
    d2m_var = _find_var(ds_d2m_i, ["d2m", "2d"])
    t2m = ds_t2m_i[t2m_var] - 273.15  # K -> C
    d2m = ds_d2m_i[d2m_var] - 273.15  # K -> C

    # Dewpoint depression
    dewpoint_dep = t2m - d2m
    print(f"  Dewpoint depression: {float(dewpoint_dep.min()):.1f} to {float(dewpoint_dep.max()):.1f} °C")

    # Cloud base height (Espy formula)
    cloud_base_height = 125.0 * dewpoint_dep  # meters
    print(f"  Cloud base height: {float(cloud_base_height.min()):.0f} to {float(cloud_base_height.max()):.0f} m")

    # Relative humidity (Magnus formula)
    rh = 100.0 * (
        np.exp((17.625 * d2m) / (243.04 + d2m))
        / np.exp((17.625 * t2m) / (243.04 + t2m))
    )
    rh = rh.clip(0.0, 100.0)
    print(f"  Low-level RH: {float(rh.min()):.1f} to {float(rh.max()):.1f} %")

    # Wind from 850 hPa
    # Find the pressure level dimension name
    plev_dim = _find_plev_dim(ds_u_i)
    u850 = ds_u_i["u"].sel(**{plev_dim: 850})
    v850 = ds_v_i["v"].sel(**{plev_dim: 850})
    wind_speed = np.sqrt(u850**2 + v850**2) * 3.6  # m/s -> km/h
    wind_dir = wind_direction(u850, v850)
    print(f"  Wind speed (850 hPa): {float(wind_speed.min()):.1f} to {float(wind_speed.max()):.1f} km/h")

    # Precipitation efficiency — optional, uses tp
    precip_eff = _derive_precip_efficiency(ds_tp, cape, lat_vals, lon_vals)
    print(f"  Precip efficiency: {float(precip_eff.min()):.3f} to {float(precip_eff.max()):.3f}")

    # ------------------------------------------------------------------
    # Combine into output
    # ------------------------------------------------------------------
    print("\nBuilding output dataset...")

    ds_out = xr.Dataset({
        "cape": cape,
        "dewpoint_depression": dewpoint_dep,
        "cloud_base_height_m": cloud_base_height,
        "low_level_rh": rh,
        "wind_speed_kmh": wind_speed,
        "wind_direction_deg": wind_dir,
        "precip_efficiency": precip_eff,
    })

    df = ds_out.to_dataframe().reset_index()

    # Drop any extra coordinate columns that aren't needed
    drop_cols = [c for c in df.columns if c in (
        "step", "number", "surface", "isobaricInhPa",
        "heightAboveGround", "depthBelowLandLayer", "valid_time",
    )]
    if drop_cols:
        df = df.drop(columns=drop_cols)

    # Rename coordinate columns — cfgrib may use 'time', 'valid_time', etc.
    rename_map = {}
    for col in df.columns:
        cl = col.lower()
        if cl in ("latitude",):
            rename_map[col] = "lat"
        elif cl in ("longitude",):
            rename_map[col] = "lon"
        elif cl in ("time",):
            rename_map[col] = "timestamp"
    df = df.rename(columns=rename_map)

    # Keep only the columns we need
    keep = ["lat", "lon", "timestamp", "cape", "dewpoint_depression",
            "cloud_base_height_m", "low_level_rh", "wind_speed_kmh",
            "wind_direction_deg", "precip_efficiency"]
    df = df[[c for c in keep if c in df.columns]]
    df = df.dropna()

    # Round coordinates for grid alignment
    df["lat"] = df["lat"].round(4)
    df["lon"] = df["lon"].round(4)

    # Add source marker
    df["_source"] = "real_era5"

    return df


def _find_var(ds, candidates: list) -> str:
    """Find the first matching variable name in a dataset."""
    for name in candidates:
        if name in ds.data_vars:
            return name
    # Fall back to the first data variable
    return list(ds.data_vars)[0]


def _find_plev_dim(ds) -> str:
    """Find the pressure level dimension name (varies by cfgrib version)."""
    for name in ["isobaricInhPa", "pressure", "level", "plev"]:
        if name in ds.dims:
            return name
    raise RuntimeError(f"No pressure level dimension found. Dims: {list(ds.dims)}")


def _derive_precip_efficiency(ds_tp, cape, lat_vals, lon_vals):
    """
    Derive precipitation efficiency from total_precipitation and CAPE.
    If tp is unavailable, returns a constant 0.3 for all cells.

    ERA5 tp is an accumulated field with dims (time, step, lat, lon) where
    valid_time = time + step. We flatten (time × step) → valid_time to get
    hourly values, then align with cape's time dimension.
    """
    import xarray as xr

    if ds_tp is None:
        print("  WARNING: total_precipitation unavailable — using constant precip_efficiency=0.3")
        return xr.full_like(cape, 0.3)

    try:
        ds_tp_i = ds_tp.interp(latitude=lat_vals, longitude=lon_vals)
        tp_var = _find_var(ds_tp_i, ["tp"])
        tp_data = ds_tp_i[tp_var]

        if "step" in tp_data.dims and "valid_time" in ds_tp_i.coords:
            # valid_time has shape (time, step) — stack into a flat time axis
            vt = ds_tp_i["valid_time"].values  # (n_time, n_step)
            tp_vals = tp_data.values            # (n_time, n_step, n_lat, n_lon)

            n_time, n_step = vt.shape
            n_lat = tp_vals.shape[2]
            n_lon = tp_vals.shape[3]

            # Flatten time × step → flat_time
            flat_vt = vt.reshape(-1)
            flat_tp = tp_vals.reshape(n_time * n_step, n_lat, n_lon)

            # Build an xarray with valid_time as the sole time dimension
            tp_flat = xr.DataArray(
                flat_tp,
                dims=["time", "latitude", "longitude"],
                coords={
                    "time": flat_vt,
                    "latitude": ds_tp_i.latitude.values,
                    "longitude": ds_tp_i.longitude.values,
                },
            )

            # De-duplicate: if multiple (base_time, step) combos give
            # the same valid_time, keep the last (longest accumulation)
            _, unique_idx = np.unique(tp_flat.time.values, return_index=True)
            tp_flat = tp_flat.isel(time=sorted(unique_idx))

            # Reindex to cape's time coordinate
            cape_times = cape.time.values
            tp_aligned = tp_flat.reindex(time=cape_times, method="nearest",
                                         tolerance=np.timedelta64(1, "h"))
            tp_mm = tp_aligned * 1000.0  # m -> mm
        elif "step" in tp_data.dims:
            # No valid_time coord — just take first step
            tp_mm = tp_data.isel(step=0, drop=True) * 1000.0
        else:
            tp_mm = tp_data * 1000.0

        ratio = tp_mm / np.maximum(cape, 1.0)
        ratio_min = float(ratio.min())
        ratio_max = float(ratio.max())
        precip_eff = (ratio - ratio_min) / (ratio_max - ratio_min + 1e-9)
        precip_eff = precip_eff.clip(0.0, 1.0)
        return precip_eff

    except Exception as exc:
        print(f"  WARNING: Failed to process total_precipitation: {exc}")
        print(f"           Using constant precip_efficiency=0.3")
        return xr.full_like(cape, 0.3)


def generate_synthetic_era5(resolution: float = 0.05, seed: int = 42) -> pd.DataFrame:
    """
    Generate synthetic ERA5-like features matching realistic value ranges
    for Northern California, August 2020.

    The synthetic data models the dry lightning conditions with:
    - High CAPE buildup Aug 15-19 (the siege period)
    - Spatial correlation via smooth fields
    - Diurnal CAPE cycling
    """
    rng = random.Random(seed)
    np_rng = np.random.RandomState(seed)

    lat_vals, lon_vals = build_target_grid(resolution)
    n_lats, n_lons = len(lat_vals), len(lon_vals)

    # Generate hourly timestamps for Aug 1-31
    start = datetime(2020, 8, 1, 0, 0)
    timestamps = [start + timedelta(hours=h) for h in range(31 * 24)]

    rows = []
    for ts in timestamps:
        day = ts.day
        hour = ts.hour

        # Temporal patterns: buildup to siege Aug 15-19
        if 15 <= day <= 19:
            cape_base = 1200.0 + 400.0 * math.sin((day - 15) / 4 * math.pi)
            dpd_base = 18.0
            rh_base = 25.0
        elif 12 <= day <= 14:
            cape_base = 600.0 + (day - 12) * 200.0
            dpd_base = 12.0
            rh_base = 40.0
        else:
            cape_base = 300.0
            dpd_base = 8.0
            rh_base = 55.0

        # Diurnal CAPE cycle (peaks afternoon ~15:00 local = 22:00 UTC)
        diurnal = 0.3 * math.sin((hour - 6) / 24 * 2 * math.pi)
        cape_base *= (1.0 + diurnal)

        # Spatial fields with smooth variation
        for i, lat in enumerate(lat_vals):
            for j, lon in enumerate(lon_vals):
                # Spatial modulation: higher instability in Central Valley / inland
                inland_factor = 1.0 + 0.3 * max(0, (lon + 121.0) / 3.0)

                cape = max(0.0, cape_base * inland_factor + np_rng.normal(0, 80))
                dpd = max(0.5, dpd_base + 3.0 * inland_factor + np_rng.normal(0, 1.5))
                cbh = 125.0 * dpd  # Espy formula
                low_rh = max(5.0, min(100.0, rh_base - 10.0 * inland_factor + np_rng.normal(0, 4)))

                # Monsoonal wind from south/southwest during siege
                if 15 <= day <= 19:
                    ws = max(5.0, np_rng.normal(35.0, 8.0))
                    wd = np_rng.normal(220.0, 20.0) % 360
                else:
                    ws = max(2.0, np_rng.normal(15.0, 5.0))
                    wd = np_rng.normal(270.0, 40.0) % 360

                # Precip efficiency: low during dry lightning
                if 15 <= day <= 19:
                    pe = max(0.0, min(1.0, np_rng.normal(0.1, 0.05)))
                else:
                    pe = max(0.0, min(1.0, np_rng.normal(0.4, 0.1)))

                rows.append({
                    "lat": round(float(lat), 4),
                    "lon": round(float(lon), 4),
                    "timestamp": ts,
                    "cape": round(cape, 1),
                    "dewpoint_depression": round(dpd, 2),
                    "cloud_base_height_m": round(cbh, 1),
                    "low_level_rh": round(low_rh, 1),
                    "wind_speed_kmh": round(ws, 1),
                    "wind_direction_deg": round(wd, 1),
                    "precip_efficiency": round(pe, 4),
                })

    df = pd.DataFrame(rows)
    df["_source"] = "synthetic"
    return df


def main():
    parser = argparse.ArgumentParser(description="Process ERA5 GRIB to feature parquet.")
    parser.add_argument("--pressure", default="data/era5/raw/era5_pressure_aug2020.grib")
    parser.add_argument("--single", default="data/era5/raw/era5_single_aug2020.grib")
    parser.add_argument("--out", default="data/era5/processed/era5_features_aug2020.parquet")
    parser.add_argument("--resolution", type=float, default=0.05)
    parser.add_argument("--synthetic", action="store_true",
                        help="Generate synthetic ERA5 features instead of processing GRIB")
    args = parser.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.synthetic:
        print("Generating synthetic ERA5 features...")
        print("  This models the Aug 2020 dry lightning siege conditions.")
        df = generate_synthetic_era5(args.resolution)
    else:
        pressure_path = Path(args.pressure)
        single_path = Path(args.single)
        if not pressure_path.exists() or not single_path.exists():
            print("ERA5 GRIB files not found. Generating synthetic features instead.")
            print(f"  (Expected: {pressure_path} and {single_path})")
            print("  Run data/era5/download_era5.py first for real data.")
            df = generate_synthetic_era5(args.resolution)
        else:
            print(f"Processing ERA5 GRIB files...")
            print(f"  Pressure levels: {pressure_path} ({pressure_path.stat().st_size / 1e6:.1f} MB)")
            print(f"  Single levels:   {single_path} ({single_path.stat().st_size / 1e6:.1f} MB)")
            df = process_grib(str(pressure_path), str(single_path), args.resolution)

    df.to_parquet(out_path, index=False)

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    source = df["_source"].iloc[0] if "_source" in df.columns else "unknown"
    feature_cols = ["cape", "dewpoint_depression", "cloud_base_height_m",
                    "low_level_rh", "wind_speed_kmh", "wind_direction_deg",
                    "precip_efficiency"]

    print(f"\n{'='*60}")
    print(f"  Saved: {out_path}")
    print(f"  Source: {source}")
    print(f"  Total rows: {len(df):,}")
    print(f"  Columns: {list(df.columns)}")
    print(f"  Lat range: {df['lat'].min():.4f} to {df['lat'].max():.4f}")
    print(f"  Lon range: {df['lon'].min():.4f} to {df['lon'].max():.4f}")
    print(f"  Date range: {df['timestamp'].min()} to {df['timestamp'].max()}")
    print(f"{'='*60}")

    print(f"\nFeature ranges (sanity check for California August):")
    for col in feature_cols:
        if col in df.columns:
            print(f"  {col:25s}  min={df[col].min():10.2f}  max={df[col].max():10.2f}  mean={df[col].mean():10.2f}")

    print(f"\nSample rows (first 5):")
    sample_cols = ["lat", "lon", "timestamp"] + [c for c in feature_cols if c in df.columns]
    print(df[sample_cols].head(5).to_string(index=False))

    print(f"\nNext step: retrain the model with real ERA5 data:")
    print(f"  python model/train.py")
    print(f"Then verify feature importance — cape and dewpoint_depression should rank higher than before.")


if __name__ == "__main__":
    main()
