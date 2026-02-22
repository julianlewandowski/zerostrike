from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

from app.data.base import BaseProvider
from app.models import BBox, StormCell
from app.utils.geo import Grid

TERRAIN_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "terrain"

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


class RealProvider(BaseProvider):
    """
    Provider for real data sources.
    Loads terrain parquets from data/terrain/ when available.
    Returns None for unavailable data so hybrid mode falls back to synthetic.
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
        return None

    def get_dewpoint_depression(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_cloud_base_height(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_low_level_rh(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_precip_efficiency(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_wind_speed(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_population_proximity(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_infrastructure_density(self, bbox: BBox, grid: Grid, when: datetime) -> Optional[List[List[float]]]:
        return None

    def get_storm_cells(self, bbox: BBox, when: datetime) -> Optional[List[StormCell]]:
        try:
            from app.engine.storm_tracker import get_real_storm_cells
            cells = get_real_storm_cells(bbox, when)
            return cells if cells else None
        except (FileNotFoundError, ImportError):
            return None
