"""Real fire detections from NASA FIRMS (VIIRS satellite, August 2020)."""
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import pandas as pd

from app.models import BBox

FIRES_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "firms" / "firms_aug2020_filtered.csv"


@lru_cache(maxsize=1)
def _load_fires() -> pd.DataFrame:
    df = pd.read_csv(FIRES_PATH)
    # acq_time is HHMM in UTC without leading zeros: 918 is 09:18
    clock = df["acq_time"].astype(int).astype(str).str.zfill(4)
    df["time"] = pd.to_datetime(df["acq_date"] + " " + clock, format="%Y-%m-%d %H%M", utc=True)
    return df


def count_fire_detections(bbox: BBox, start: datetime, end: datetime) -> int:
    """
    Satellite detections in the box from start to end. One fire is usually
    detected many times, so this is not a count of separate fires.
    """
    df = _load_fires()
    return int((
        df["time"].between(start, end)
        & df["latitude"].between(bbox.min_lat, bbox.max_lat)
        & df["longitude"].between(bbox.min_lon, bbox.max_lon)
    ).sum())
