from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from app.config import AppConfig
from app.data import get_provider
from app.data.fires import count_fire_detections
from app.engine.atmospheric import score_atmospheric
from app.engine.consequence import score_consequence
from app.engine.collision import detect_collisions
from app.engine.dry_lightning_classifier import classify_dry_lightning
from app.engine.fuel import score_fuel
from app.engine.routing import plan_routes
from app.models import BBox, StormCell
from app.utils.geo import Grid, generate_grid
from app.utils.time import to_iso


def _require(field, name: str):
    if field is None:
        raise ValueError(f"{name} unavailable for selected data_mode")
    return field


def _classify_storm_cells_dry_lightning(
    storm_cells: List[StormCell],
    cape: List[List[float]],
    dpd: List[List[float]],
    cbh_km: List[List[float]],
    rh: List[List[float]],
    precip_eff: List[List[float]],
    grid: Grid,
) -> Dict[str, float]:
    """
    Classify each storm cell for dry lightning probability using atmospheric
    data from the nearest grid point to the cell center. Providers give cloud
    base height in km; the classifier expects metres.

    Returns a dict mapping cell.id -> dry_lightning_probability.
    """
    probs: Dict[str, float] = {}

    for cell in storm_cells:
        # Find nearest grid row/col to cell center
        best_r, best_c = 0, 0
        best_dist = float("inf")
        for r, lat in enumerate(grid.lats):
            for c, lon in enumerate(grid.lons):
                d = abs(lat - cell.center_lat) + abs(lon - cell.center_lon)
                if d < best_dist:
                    best_dist = d
                    best_r, best_c = r, c

        result = classify_dry_lightning(
            cape=cape[best_r][best_c],
            dewpoint_depression=dpd[best_r][best_c],
            cloud_base_height_m=cbh_km[best_r][best_c] * 1000.0,
            low_level_rh=rh[best_r][best_c],
            precip_efficiency=precip_eff[best_r][best_c],
        )
        probs[cell.id] = result.dry_lightning_probability

    return probs


def compute_layers(
    bbox: BBox,
    when: datetime,
    data_mode: str,
    config: AppConfig,
) -> Tuple[
    Grid,
    Optional[List[List[float]]],   # fuel_score (None in ML mode)
    Optional[List[List[float]]],   # atmo_score (None in ML mode)
    List[List[float]],             # consequence_weight
    List[StormCell],               # storm_cells
    Optional[List[List[float]]],   # ignition_score (None in heuristic mode)
    Dict[str, float],              # dry_lightning_probs
]:
    provider = get_provider(data_mode)
    grid = generate_grid(bbox, config.grid_resolution_deg)

    # Always fetch raw data
    ndvi = _require(provider.get_ndvi(bbox, grid, when), "ndvi")
    slope = _require(provider.get_slope(bbox, grid, when), "slope")
    fuel_type = _require(provider.get_fuel_type(bbox, grid, when), "fuel_type")

    cape = _require(provider.get_cape(bbox, grid, when), "cape")
    dpd = _require(provider.get_dewpoint_depression(bbox, grid, when), "dewpoint_depression")
    cbh = _require(provider.get_cloud_base_height(bbox, grid, when), "cloud_base_height")
    rh = _require(provider.get_low_level_rh(bbox, grid, when), "low_level_rh")
    precip_eff = _require(provider.get_precip_efficiency(bbox, grid, when), "precip_efficiency")

    population = _require(provider.get_population_proximity(bbox, grid, when), "population_proximity")
    infrastructure = _require(provider.get_infrastructure_density(bbox, grid, when), "infrastructure_density")

    storm_cells = _require(provider.get_storm_cells(bbox, when), "storm_cells")

    consequence_weight = score_consequence(population, infrastructure, config)

    # Classify each storm cell for dry lightning probability
    dry_lightning_probs = _classify_storm_cells_dry_lightning(
        storm_cells, cape, dpd, cbh, rh, precip_eff, grid,
    )

    if config.use_ml_model:
        from app.engine.ml_scorer import score_grid_ml
        wind_speed = _require(provider.get_wind_speed(bbox, grid, when), "wind_speed")
        ignition = score_grid_ml(
            rows=grid.rows,
            cols=grid.cols,
            cape=cape,
            dewpoint_depression=dpd,
            cloud_base_height_km=cbh,
            low_level_rh=rh,
            wind_speed_kmh=wind_speed,
            precip_efficiency=precip_eff,
            ndvi_dryness=ndvi,
            slope=slope,
            fuel_type=fuel_type,
        )
        return grid, None, None, consequence_weight, storm_cells, ignition, dry_lightning_probs
    else:
        fuel_score = score_fuel(ndvi, slope, fuel_type, config)
        atmo_score = score_atmospheric(cape, dpd, cbh, rh, precip_eff, config)
        return grid, fuel_score, atmo_score, consequence_weight, storm_cells, None, dry_lightning_probs


def compute_threats(
    bbox: BBox,
    when: datetime,
    data_mode: str,
    config: AppConfig,
    threshold: float,
) -> Dict:
    return _detect(compute_layers(bbox, when, data_mode, config), config, threshold)


def _detect(layers: Tuple, config: AppConfig, threshold: float) -> Dict:
    grid, fuel_score, atmo_score, consequence_weight, storm_cells, ignition_score, dry_lightning_probs = layers
    return detect_collisions(
        grid, fuel_score, atmo_score, consequence_weight, storm_cells,
        config, threshold, ignition_score=ignition_score,
        dry_lightning_probs=dry_lightning_probs,
    )


def storm_summaries(storm_cells: List[StormCell], dry_lightning_probs: Dict[str, float]) -> List[Dict]:
    """Storm cells in the shape the dashboard draws."""
    return [
        {
            "cell_id": cell.id,
            "center_lat": cell.center_lat,
            "center_lon": cell.center_lon,
            "radius_km": cell.radius_km,
            "speed_kmh": cell.speed_kmh,
            "bearing_deg": cell.bearing_deg,
            "cape_max": cell.cape_max,
            "dry_lightning_probability": dry_lightning_probs[cell.id],
        }
        for cell in storm_cells
    ]


def compute_simulation(
    bbox: BBox,
    start: datetime,
    end: datetime,
    data_mode: str,
    config: AppConfig,
    threshold: float,
    step_hours: int,
) -> Dict:
    """
    Run the pipeline at every step from start to end.

    Every threat and route carries the timestamp of its step, so a cell under
    threat at several steps appears once for each. `steps` has one entry per
    step, including steps with no threats, with that step's storms and the
    satellite fire detections counted since the start.
    """
    if end < start:
        raise ValueError("end_time must be after start_time")
    if step_hours <= 0:
        raise ValueError("step_hours must be positive")

    threats: List[Dict] = []
    routes: List[Dict] = []
    steps: List[Dict] = []
    current = start
    while current <= end:
        timestamp = to_iso(current)
        layers = compute_layers(bbox, current, data_mode, config)
        step_threats = _detect(layers, config, threshold)
        step_routes = plan_routes(
            step_threats,
            config,
            top_n=config.routing_top_n,
            drone_count=config.routing_drone_count,
            speed_kmh=config.routing_speed_kmh,
            range_km=config.routing_range_km,
        )
        for collection, collected in ((step_threats, threats), (step_routes, routes)):
            for feature in collection["features"]:
                feature["properties"]["timestamp"] = timestamp
                collected.append(feature)

        *_, storm_cells, _, dry_lightning_probs = layers
        steps.append({
            "timestamp": timestamp,
            "storms": storm_summaries(storm_cells, dry_lightning_probs),
            "fires_detected": count_fire_detections(bbox, start, current),
        })
        current = current + timedelta(hours=step_hours)

    threats.sort(key=lambda f: f["properties"]["priority_score"], reverse=True)
    return {
        "threats": {"type": "FeatureCollection", "features": threats},
        "routes": {"type": "FeatureCollection", "features": routes},
        "steps": steps,
    }
