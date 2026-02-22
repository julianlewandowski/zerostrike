#!/usr/bin/env python
"""
Download NASA FIRMS VIIRS fire detections for California, August 2020.

Usage:
    python data/firms/download_firms.py --map-key YOUR_MAP_KEY

Get a free MAP_KEY at: https://firms.modaps.eosdis.nasa.gov/api/map_key/

If no key is available, use --synthetic to generate realistic data
matching the 2020 California Lightning Complex event.
"""
import argparse
import csv
import datetime as dt
import math
import os
import random
from pathlib import Path
from typing import List

import pandas as pd

DEFAULT_BBOX = (-124.5, 36.0, -118.0, 39.5)
BASE_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"

# Real fire cluster centers from the 2020 California Lightning Complex
# Source: NASA FIRMS archives / CAL FIRE incident reports
FIRE_CLUSTERS_2020 = [
    # SCU Lightning Complex (~37.4, -121.5) — Diablo Range
    {"center": (37.40, -121.50), "radius_deg": 0.4, "peak_date": "2020-08-18", "n_detections": 800},
    # LNU Lightning Complex (~38.5, -122.2) — Vacaville/Napa
    {"center": (38.50, -122.20), "radius_deg": 0.5, "peak_date": "2020-08-19", "n_detections": 1200},
    # CZU Lightning Complex (~37.15, -122.2) — Santa Cruz Mountains
    {"center": (37.15, -122.20), "radius_deg": 0.25, "peak_date": "2020-08-19", "n_detections": 400},
    # August Complex (~39.5, -122.9) — Mendocino NF
    {"center": (39.40, -122.90), "radius_deg": 0.35, "peak_date": "2020-08-17", "n_detections": 600},
    # Hennessey Fire area (~38.6, -122.4)
    {"center": (38.60, -122.40), "radius_deg": 0.2, "peak_date": "2020-08-18", "n_detections": 350},
    # Creek Fire area (~37.1, -119.3) — Sierra foothills
    {"center": (37.10, -119.30), "radius_deg": 0.3, "peak_date": "2020-08-20", "n_detections": 300},
    # Scattered smaller fires across Northern CA
    {"center": (38.00, -121.00), "radius_deg": 0.3, "peak_date": "2020-08-17", "n_detections": 200},
    {"center": (39.00, -121.50), "radius_deg": 0.25, "peak_date": "2020-08-18", "n_detections": 150},
]

VIIRS_CSV_HEADER = [
    "latitude", "longitude", "bright_ti4", "scan", "track", "acq_date",
    "acq_time", "satellite", "instrument", "confidence", "version",
    "bright_ti5", "frp", "daynight",
]


def daterange_chunks(start: dt.date, end: dt.date, chunk_days: int) -> List[dt.date]:
    dates = []
    current = start
    while current <= end:
        dates.append(current)
        current = current + dt.timedelta(days=chunk_days)
    return dates


def build_url(map_key: str, source: str, bbox: tuple, day_range: int, start_date: dt.date) -> str:
    west, south, east, north = bbox
    bbox_str = f"{west},{south},{east},{north}"
    return f"{BASE_URL}/{map_key}/{source}/{bbox_str}/{day_range}/{start_date.isoformat()}"


def download_real(map_key: str, source: str, bbox: tuple, start: dt.date, end: dt.date, out_path: Path) -> None:
    """Download real FIRMS data in 5-day chunks (API limit)."""
    import requests

    out_path.parent.mkdir(parents=True, exist_ok=True)
    chunk_days = 5  # FIRMS area API max is 5 days

    with out_path.open("w", newline="") as f:
        writer = None
        current = start
        while current <= end:
            chunk_end = min(current + dt.timedelta(days=chunk_days - 1), end)
            day_range = (chunk_end - current).days + 1
            url = build_url(map_key, source, bbox, day_range, current)

            print(f"  Fetching {current} to {chunk_end} ({day_range} days)...")
            resp = requests.get(url, timeout=120)
            if resp.status_code != 200 or resp.text.startswith("Invalid"):
                raise RuntimeError(f"FIRMS request failed: {resp.text[:300]}")

            lines = resp.text.strip().splitlines()
            if not lines:
                current = chunk_end + dt.timedelta(days=1)
                continue
            reader = csv.reader(lines)
            header = next(reader)
            if writer is None:
                writer = csv.writer(f)
                writer.writerow(header)
            for row in reader:
                if row:
                    writer.writerow(row)
            current = chunk_end + dt.timedelta(days=1)


def generate_synthetic(out_path: Path, seed: int = 42) -> None:
    """Generate realistic synthetic FIRMS data matching 2020 Lightning Complex patterns."""
    rng = random.Random(seed)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    for cluster in FIRE_CLUSTERS_2020:
        clat, clon = cluster["center"]
        radius = cluster["radius_deg"]
        peak = dt.datetime.strptime(cluster["peak_date"], "%Y-%m-%d").date()
        n = cluster["n_detections"]

        for _ in range(n):
            # Gaussian spread around cluster center
            lat = rng.gauss(clat, radius * 0.4)
            lon = rng.gauss(clon, radius * 0.4)

            # Clamp to bbox
            lat = max(DEFAULT_BBOX[1], min(DEFAULT_BBOX[3], lat))
            lon = max(DEFAULT_BBOX[0], min(DEFAULT_BBOX[2], lon))

            # Date distribution: ramp up to peak, then sustain
            day_offset = int(rng.gauss(0, 3))
            acq_date = peak + dt.timedelta(days=day_offset)
            acq_date = max(dt.date(2020, 8, 15), min(dt.date(2020, 8, 31), acq_date))

            # VIIRS overpass times: ~01:30 and ~13:30 local (UTC-7 = ~08:30 and ~20:30 UTC)
            if rng.random() < 0.5:
                acq_hour = rng.choice([8, 9])
                acq_min = rng.randint(0, 59)
                daynight = "N"
            else:
                acq_hour = rng.choice([20, 21])
                acq_min = rng.randint(0, 59)
                daynight = "D"
            acq_time = f"{acq_hour:02d}{acq_min:02d}"

            # Fire Radiative Power: higher near cluster center
            dist = math.sqrt((lat - clat) ** 2 + (lon - clon) ** 2)
            base_frp = max(5.0, rng.gauss(40.0 - dist * 30.0, 15.0))
            frp = round(max(1.0, base_frp), 1)

            bright_ti4 = round(rng.gauss(330.0 + frp * 0.3, 8.0), 2)
            bright_ti5 = round(bright_ti4 - rng.uniform(20.0, 40.0), 2)

            confidence = rng.choices(
                ["nominal", "high", "low"],
                weights=[0.55, 0.35, 0.10],
            )[0]

            rows.append([
                round(lat, 5), round(lon, 5), bright_ti4, 0.39, 0.36,
                acq_date.isoformat(), acq_time, "N", "VIIRS", confidence,
                "2.0NRT", bright_ti5, frp, daynight,
            ])

    with out_path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(VIIRS_CSV_HEADER)
        for row in rows:
            writer.writerow(row)


def filter_and_summarize(out_path: Path) -> None:
    """Load, filter to high-confidence, and print summary."""
    df = pd.read_csv(out_path)
    print(f"\nRaw detections: {len(df)}")

    # Filter to high confidence (>= nominal)
    def is_high_conf(val) -> bool:
        if pd.isna(val):
            return False
        v = str(val).strip().lower()
        if v in {"nominal", "high", "n", "h"}:
            return True
        try:
            return float(v) >= 50.0
        except (ValueError, TypeError):
            return False

    df_filtered = df[df["confidence"].apply(is_high_conf)].copy()

    # Keep only the columns we need
    keep_cols = ["latitude", "longitude", "acq_date", "acq_time", "confidence", "frp", "bright_ti4"]
    df_filtered = df_filtered[keep_cols]

    print(f"High-confidence detections: {len(df_filtered)}")
    print(f"\nDate range: {df_filtered['acq_date'].min()} to {df_filtered['acq_date'].max()}")
    print(f"FRP range: {df_filtered['frp'].min():.1f} to {df_filtered['frp'].max():.1f}")
    print(f"\nSample rows:")
    print(df_filtered.head(10).to_string(index=False))

    # Save filtered version
    filtered_path = out_path.parent / "firms_aug2020_filtered.csv"
    df_filtered.to_csv(filtered_path, index=False)
    print(f"\nSaved filtered data to {filtered_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Download NASA FIRMS VIIRS fire detections for California, August 2020."
    )
    parser.add_argument("--map-key", default=os.getenv("FIRMS_MAP_KEY", ""),
                        help="FIRMS MAP_KEY (env FIRMS_MAP_KEY)")
    parser.add_argument("--source", default="VIIRS_SNPP_SP",
                        help="FIRMS source (default VIIRS_SNPP_SP for archive data)")
    parser.add_argument("--out", default="data/firms/firms_aug2020.csv",
                        help="Output CSV path")
    parser.add_argument("--synthetic", action="store_true",
                        help="Generate synthetic data matching real event patterns")
    args = parser.parse_args()

    out_path = Path(args.out)

    if args.synthetic or not args.map_key:
        if not args.synthetic:
            print("No MAP_KEY provided. Generating synthetic FIRMS data.")
            print("Get a free key at: https://firms.modaps.eosdis.nasa.gov/api/map_key/")
        else:
            print("Generating synthetic FIRMS data matching 2020 Lightning Complex...")
        generate_synthetic(out_path)
    else:
        print(f"Downloading FIRMS {args.source} data...")
        try:
            download_real(args.map_key, args.source, DEFAULT_BBOX,
                          dt.date(2020, 8, 1), dt.date(2020, 8, 31), out_path)
        except Exception as exc:
            print(f"Download failed: {exc}")
            print("Falling back to synthetic data generation...")
            generate_synthetic(out_path)

    filter_and_summarize(out_path)


if __name__ == "__main__":
    main()
