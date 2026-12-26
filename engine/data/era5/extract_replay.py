#!/usr/bin/env python
"""
Cut the replay window (Aug 15-19, 2020) out of the full ERA5 feature table.

The full table is 310 MB and stays out of git. This slice is small enough to
commit, and is what the engine scores with.

Usage:
    python data/era5/extract_replay.py
"""
import argparse
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DECIMALS = {
    "cape": 0,
    "dewpoint_depression": 1,
    "cloud_base_height_m": 0,
    "low_level_rh": 1,
    "wind_speed_kmh": 1,
    "precip_efficiency": 5,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--src", default=HERE / "processed" / "era5_features_aug2020.parquet")
    parser.add_argument("--out", default=HERE / "era5_replay_aug2020.parquet")
    args = parser.parse_args()

    df = pd.read_parquet(
        args.src,
        filters=[
            ("timestamp", ">=", pd.Timestamp("2020-08-15")),
            ("timestamp", "<", pd.Timestamp("2020-08-20")),
        ],
    )
    sources = set(df["_source"])
    if sources != {"real_era5"}:
        raise SystemExit(f"Expected real ERA5 data, found {sources}")

    df = df[["timestamp", "lat", "lon", *DECIMALS]].sort_values(["timestamp", "lat", "lon"])
    df = df.round({"lat": 4, "lon": 4, **DECIMALS}).astype({c: "float32" for c in DECIMALS})
    df.to_parquet(args.out, index=False, compression="brotli")
    print(f"{len(df):,} rows -> {args.out}")


if __name__ == "__main__":
    main()
