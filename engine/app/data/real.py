from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.data.base import BaseProvider
from app.models import BBox, StormCell
from app.utils.geo import Grid

TERRAIN_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "terrain"
WEATHER_PATH = TERRAIN_DIR.parent / "era5" / "era5_replay_aug2020.parquet"

# Cache loaded parquets as dicts keyed by (lat, lon)
_terrain_cache: Dict[str, Dict[Tuple[float, float], float]] = {}


def _load_terrain(filename: str, value_col: str) -> Optional[Dict[Tuple[float, float], float]]:
    """Load a terrain parquet into a (lat, lon) -> value lookup dict."""
    cache_key = filename
    if cache_key in _terrain_cache:
        return _terrain_cache[cache_key]

    path = TERRAIN_DIR / filename
    if not path.exists():
        return None

    df = pd.read_parquet(path)
    if value_col not in df.columns:
        return None

    lookup = {}
    for _, row in df.iterrows():
        key = (round(float(row["lat"]), 4), round(float(row["lon"]), 4))
        lookup[key] = float(row[value_col])

    _terrain_cache[cache_key] = lookup
    return lookup


def _terrain_to_grid(
    lookup: Optional[Dict[Tuple[float, float], float]],
    grid: Grid,
    default: float = 0.0,
) -> Optional[List[List[float]]]:
    """Map a terrain lookup dict onto a Grid, returning 2D list or None."""
    if lookup is None:
        return None

    values = []
    for lat in grid.lats:
        row = []
        for lon in grid.lons:
            key = (round(lat, 4), round(lon, 4))
            row.append(lookup.get(key, default))
        values.append(row)
    return values


@lru_cache(maxsize=1)
def _load_weather() -> Optional[dict]:
    """Load the ERA5 replay slice as {column: array[hour, lat, lon]} plus its axes."""
    if not WEATHER_PATH.exists():
        return None
    df = pd.read_parquet(WEATHER_PATH)  # sorted by timestamp, lat, lon
    axes = {name: np.sort(df[name].unique()) for name in ("timestamp", "lat", "lon")}
    shape = tuple(len(axis) for axis in axes.values())
    fields = {c: df[c].to_numpy().reshape(shape) for c in df.columns if c not in axes}
    return {**axes, **fields}


def _covers(when: datetime) -> bool:
    """True if `when` falls in the replay window, where "no storms" is a real observation."""
    weather = _load_weather()
    if weather is None:
        return False
    ts = pd.Timestamp(when).tz_convert("UTC").tz_localize(None).to_datetime64()
    return bool(weather["timestamp"][0] <= ts <= weather["timestamp"][-1])


def _nearest(axis: np.ndarray, values: List[float]) -> Optional[np.ndarray]:
    """Index of the closest axis point to each value, or None if any lies off the axis."""
    values = np.asarray(values)
    idx = np.abs(axis[None, :] - values[:, None]).argmin(axis=1)
    if (np.abs(axis[idx] - values) > (axis[1] - axis[0])).any():
        return None
    return idx


def _weather_to_grid(
    column: str, grid: Grid, when: datetime, scale: float = 1.0,
) -> Optional[List[List[float]]]:
    """ERA5 values for the hour nearest `when`, or None outside the file's area or dates."""
    weather = _load_weather()
    if weather is None:
        return None
    hour = pd.Timestamp(when).tz_convert("UTC").tz_localize(None).round("h").to_datetime64()
    match = np.flatnonzero(weather["timestamp"] == hour)
    rows, cols = _nearest(weather["lat"], grid.lats), _nearest(weather["lon"], grid.lons)
    if len(match) == 0 or rows is None or cols is None:
        return None
    return (weather[column][match[0]][np.ix_(rows, cols)] * float(scale)).tolist()


class RealProvider(BaseProvider):
    """
    Provider for real data sources.
    Terrain comes from data/terrain/, weather from the ERA5 replay slice (Aug 15-19,
    2020) and storm cells from data/lightning/. Returns None for anything else, so
    hybrid mode falls back to synthetic.
    """

    def get_ndvi(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        lookup = _load_terrain("ndvi_california_aug2020.parquet", "ndvi_dryness")
        return _terrain_to_grid(lookup, grid)

    def get_slope(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        lookup = _load_terrain("slope_california.parquet", "slope_degrees")
        return _terrain_to_grid(lookup, grid)

    def get_fuel_type(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        lookup = _load_terrain("fueltype_california.parquet", "fuel_type")
        return _terrain_to_grid(lookup, grid)

    def get_cape(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return _weather_to_grid("cape", grid, when)

    def get_dewpoint_depression(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return _weather_to_grid("dewpoint_depression", grid, when)

    def get_cloud_base_height(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        # Providers return km; the file is in metres.
        return _weather_to_grid("cloud_base_height_m", grid, when, scale=0.001)

    def get_low_level_rh(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return _weather_to_grid("low_level_rh", grid, when)

    def get_precip_efficiency(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return _weather_to_grid("precip_efficiency", grid, when)

    def get_wind_speed(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return _weather_to_grid("wind_speed_kmh", grid, when)

    def get_population_proximity(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_infrastructure_density(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_storm_cells(self, bbox: BBox, when: datetime) -> Optional[List[StormCell]]:
        try:
            from app.engine.storm_tracker import get_real_storm_cells
            cells = get_real_storm_cells(bbox, when)
            if cells or _covers(when):
                return cells
            return None
        except (FileNotFoundError, ImportError):
            return None
