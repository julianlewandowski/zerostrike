#!/usr/bin/env python
"""
Download ERA5 reanalysis data for ZeroStrike (August 2020, California).

Usage:
    # Using environment variable:
    export CDSAPI_KEY="your-personal-access-token"
    python data/era5/download_era5.py

    # Using command line:
    python data/era5/download_era5.py --key "your-personal-access-token"

    # Using ~/.cdsapirc file (created automatically if --key is provided):
    # url: https://cds.climate.copernicus.eu/api
    # key: your-personal-access-token

Get your Personal Access Token from:
    https://cds.climate.copernicus.eu/profile
    (under "Personal Access Tokens")

This downloads two GRIB files (~2-5GB total, may take 30-60 minutes):
    data/era5/raw/era5_pressure_aug2020.grib  (pressure-level fields)
    data/era5/raw/era5_single_aug2020.grib    (single-level fields)
"""
import argparse
import os
from pathlib import Path

import cdsapi

# CDS area format: [North, West, South, East]
AREA = [39.5, -124.5, 36.0, -118.0]

PRESSURE_LEVELS = ["1000", "925", "850", "700", "500", "300"]
PRESSURE_VARIABLES = [
    "temperature",
    "specific_humidity",
    "u_component_of_wind",
    "v_component_of_wind",
    "geopotential",
]
SINGLE_VARIABLES = [
    "2m_temperature",
    "2m_dewpoint_temperature",
    "convective_available_potential_energy",
    "total_precipitation",
    "surface_pressure",
]


def build_time_list():
    return [f"{hour:02d}:00" for hour in range(24)]


def build_day_list():
    return [f"{day:02d}" for day in range(1, 32)]


def setup_cdsapirc(key: str, url: str):
    """Write ~/.cdsapirc so cdsapi.Client() picks up credentials."""
    rc_path = Path.home() / ".cdsapirc"
    if rc_path.exists():
        content = rc_path.read_text()
        if key in content:
            print(f"  ~/.cdsapirc already configured.")
            return
        print(f"  Updating ~/.cdsapirc with provided key...")
    else:
        print(f"  Creating ~/.cdsapirc...")

    rc_path.write_text(f"url: {url}\nkey: {key}\n")


def main():
    parser = argparse.ArgumentParser(
        description="Download ERA5 data for ZeroStrike (August 2020, California)."
    )
    parser.add_argument(
        "--key",
        default=os.getenv("CDSAPI_KEY", ""),
        help="CDS Personal Access Token (or set CDSAPI_KEY env var)",
    )
    parser.add_argument(
        "--url",
        default=os.getenv("CDSAPI_URL", "https://cds.climate.copernicus.eu/api"),
        help="CDS API URL",
    )
    parser.add_argument("--out", default="data/era5/raw", help="Output directory")
    args = parser.parse_args()

    if not args.key:
        # Check if ~/.cdsapirc already exists
        rc_path = Path.home() / ".cdsapirc"
        if not rc_path.exists():
            raise SystemExit(
                "Missing CDS API key.\n"
                "  Provide --key YOUR_TOKEN or set CDSAPI_KEY env var.\n"
                "  Get your token at: https://cds.climate.copernicus.eu/profile"
            )
        print("Using existing ~/.cdsapirc credentials.")
    else:
        setup_cdsapirc(args.key, args.url)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Initialize CDS API client (reads from ~/.cdsapirc)
    client = cdsapi.Client()

    pressure_target = out_dir / "era5_pressure_aug2020.grib"
    single_target = out_dir / "era5_single_aug2020.grib"

    # Download pressure-level data
    print("\n[1/2] Downloading ERA5 pressure-level data...")
    print(f"  Variables: {PRESSURE_VARIABLES}")
    print(f"  Pressure levels: {PRESSURE_LEVELS}")
    print(f"  This may take 15-30 minutes...")
    client.retrieve(
        "reanalysis-era5-pressure-levels",
        {
            "product_type": "reanalysis",
            "format": "grib",
            "variable": PRESSURE_VARIABLES,
            "pressure_level": PRESSURE_LEVELS,
            "year": "2020",
            "month": "08",
            "day": build_day_list(),
            "time": build_time_list(),
            "area": AREA,
        },
        str(pressure_target),
    )
    print(f"  Saved: {pressure_target} ({pressure_target.stat().st_size / 1e6:.1f} MB)")

    # Download single-level data
    print("\n[2/2] Downloading ERA5 single-level data...")
    print(f"  Variables: {SINGLE_VARIABLES}")
    print(f"  This may take 10-20 minutes...")
    client.retrieve(
        "reanalysis-era5-single-levels",
        {
            "product_type": "reanalysis",
            "format": "grib",
            "variable": SINGLE_VARIABLES,
            "year": "2020",
            "month": "08",
            "day": build_day_list(),
            "time": build_time_list(),
            "area": AREA,
        },
        str(single_target),
    )
    print(f"  Saved: {single_target} ({single_target.stat().st_size / 1e6:.1f} MB)")

    print("\nDone! Now run: python data/era5/process_era5.py")


if __name__ == "__main__":
    main()
