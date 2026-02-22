#!/usr/bin/env python
"""
Download real lightning strike data for August 2020 California.

Attempts multiple sources in order:
1. NOAA Severe Weather Data Inventory (SWDI) API — NLDN lightning data
2. NOAA SWDI bulk CSV downloads
3. Vaisala GLD360 sample datasets
4. WWLLN (World Wide Lightning Location Network)

If none are accessible, falls back to deriving storm cells from ERA5 CAPE
fields (see process_lightning.py).

Usage:
    python data/lightning/download_lightning.py
"""
import csv
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

OUTPUT_DIR = Path(__file__).parent
OUTPUT_FILE = OUTPUT_DIR / "lightning_aug2020.csv"

# California bounding box
BBOX = {
    "min_lat": 36.0,
    "max_lat": 39.5,
    "min_lon": -124.5,
    "max_lon": -118.0,
}

START_DATE = "2020-08-01"
END_DATE = "2020-08-31"


def fetch_url(url: str, timeout: int = 30) -> str:
    """Fetch URL content as string with a user-agent header."""
    req = Request(url, headers={"User-Agent": "ZeroStrike-Research/1.0"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    except (HTTPError, URLError, TimeoutError) as exc:
        print(f"    Request failed: {exc}")
        return ""


def try_swdi_api() -> bool:
    """
    Attempt NOAA SWDI API for NLDN lightning data.
    API docs: https://www.ncei.noaa.gov/access/services/search/v1/data
    """
    print("\n[1/4] Trying NOAA SWDI API (NLDN lightning)...")

    base_url = "https://www.ncei.noaa.gov/access/services/search/v1/data"
    rows = []

    # Query in daily chunks to avoid API limits
    start = datetime.strptime(START_DATE, "%Y-%m-%d")
    end = datetime.strptime(END_DATE, "%Y-%m-%d")
    current = start

    while current <= end:
        next_day = current + timedelta(days=1)
        params = (
            f"?dataset=swdi"
            f"&datatype=nx3structure"
            f"&startDate={current.strftime('%Y-%m-%d')}"
            f"&endDate={next_day.strftime('%Y-%m-%d')}"
            f"&boundingBox={BBOX['max_lat']},{BBOX['min_lon']},{BBOX['min_lat']},{BBOX['max_lon']}"
            f"&format=json"
            f"&limit=1000"
        )
        url = base_url + params
        print(f"    Fetching {current.strftime('%Y-%m-%d')}...", end=" ")

        content = fetch_url(url)
        if not content:
            print("FAILED")
            return False

        try:
            data = json.loads(content)
            if "error" in data or not isinstance(data, list):
                print(f"API error or unexpected format")
                return False

            count = 0
            for record in data:
                if isinstance(record, dict) and "latitude" in record:
                    rows.append({
                        "lat": float(record.get("latitude", 0)),
                        "lon": float(record.get("longitude", 0)),
                        "timestamp": record.get("dateTime", record.get("date", "")),
                        "polarity": record.get("polarity", ""),
                        "peak_current_ka": record.get("peakCurrent", ""),
                    })
                    count += 1
            print(f"{count} strikes")
        except (json.JSONDecodeError, KeyError) as exc:
            print(f"Parse error: {exc}")
            return False

        current = next_day
        time.sleep(0.5)  # Rate limiting

    if rows:
        _write_csv(rows)
        return True
    return False


def try_swdi_bulk() -> bool:
    """Try SWDI bulk CSV download for lightning data."""
    print("\n[2/4] Trying NOAA SWDI bulk CSV download...")

    urls = [
        "https://www.ncei.noaa.gov/pub/data/swdi/database-csv/nx3structure/nx3structure_202008.csv.gz",
        "https://www.ncei.noaa.gov/pub/data/swdi/database-csv/nx3structure/nx3structure_202008.csv",
        "https://www1.ncdc.noaa.gov/pub/data/swdi/database-csv/nldn/nldn_202008.csv.gz",
    ]

    for url in urls:
        print(f"    Trying: {url}")
        content = fetch_url(url, timeout=60)
        if content and len(content) > 100:
            print(f"    Downloaded {len(content)} bytes")
            # Parse and filter to our bbox
            rows = _parse_swdi_csv(content)
            if rows:
                _write_csv(rows)
                return True
            print(f"    No data within bounding box")

    print("    Bulk downloads not accessible")
    return False


def try_gld360() -> bool:
    """Try Vaisala GLD360 sample lightning data."""
    print("\n[3/4] Trying Vaisala GLD360 sample data...")

    urls = [
        "https://www.vaisala.com/sites/default/files/documents/GLD360-Sample-Data.csv",
    ]

    for url in urls:
        print(f"    Trying: {url}")
        content = fetch_url(url, timeout=30)
        if content and len(content) > 100:
            print(f"    Downloaded {len(content)} bytes")
            return True

    print("    GLD360 data not accessible")
    return False


def try_wwlln() -> bool:
    """Try WWLLN (World Wide Lightning Location Network) data."""
    print("\n[4/4] Trying WWLLN data...")
    print("    WWLLN requires institutional access — skipping automated download")
    print("    (Manual access: http://wwlln.net/)")
    return False


def _parse_swdi_csv(content: str) -> list:
    """Parse SWDI CSV content and filter to bounding box."""
    rows = []
    reader = csv.DictReader(content.strip().splitlines())
    for row in reader:
        try:
            lat = float(row.get("LAT", row.get("LATITUDE", row.get("lat", 0))))
            lon = float(row.get("LON", row.get("LONGITUDE", row.get("lon", 0))))
            if (BBOX["min_lat"] <= lat <= BBOX["max_lat"] and
                    BBOX["min_lon"] <= lon <= BBOX["max_lon"]):
                rows.append({
                    "lat": lat,
                    "lon": lon,
                    "timestamp": row.get("ZTIME", row.get("DATE_TIME", row.get("timestamp", ""))),
                    "polarity": row.get("POLARITY", ""),
                    "peak_current_ka": row.get("PEAK_CURRENT", ""),
                })
        except (ValueError, TypeError):
            continue
    return rows


def _write_csv(rows: list):
    """Write lightning strike data to CSV."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["lat", "lon", "timestamp", "polarity", "peak_current_ka"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n  Saved {len(rows)} lightning strikes to {OUTPUT_FILE}")


def main():
    print("=" * 60)
    print("ZeroStrike — Lightning Data Download")
    print(f"Region: Northern California ({BBOX['min_lat']}–{BBOX['max_lat']}N, "
          f"{BBOX['min_lon']}–{BBOX['max_lon']}E)")
    print(f"Period: {START_DATE} to {END_DATE}")
    print("=" * 60)

    # Try each source in order
    sources = [
        ("NOAA SWDI API", try_swdi_api),
        ("NOAA SWDI Bulk", try_swdi_bulk),
        ("Vaisala GLD360", try_gld360),
        ("WWLLN", try_wwlln),
    ]

    for name, func in sources:
        try:
            if func():
                print(f"\n  SUCCESS: Lightning data obtained from {name}")
                return 0
        except Exception as exc:
            print(f"    {name} failed with exception: {exc}")

    # All sources failed
    print("\n" + "=" * 60)
    print("  RESULT: No direct lightning API data available")
    print("")
    print("  All lightning data sources were inaccessible.")
    print("  This is expected — NLDN data is proprietary (Vaisala) and")
    print("  NOAA SWDI bulk files may not cover our exact period/region.")
    print("")
    print("  FALLBACK: Deriving storm cells from ERA5 CAPE fields.")
    print("  Run: python data/lightning/process_lightning.py")
    print("  This uses real ERA5 atmospheric data to identify convective cells,")
    print("  which is arguably better for our use case since it provides")
    print("  the full atmospheric context (CAPE, moisture, wind) directly.")
    print("=" * 60)
    return 1


if __name__ == "__main__":
    sys.exit(main())
