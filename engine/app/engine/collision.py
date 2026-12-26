import math
from typing import Dict, List, Optional

from app.config import AppConfig
from app.models import StormCell
from app.utils.geo import (
    CALIFORNIA_LAND_POLYGON,
    Grid,
    cell_polygon,
    grid_cell_id,
    haversine_km,
    destination_point,
    point_in_polygon,
)


def priority_score(severity: float, time_to_collision_hours: float) -> float:
    return severity / math.sqrt(max(time_to_collision_hours, 0.25))


def priority_label(score: float, config: AppConfig) -> str:
    if score >= config.priority_critical:
        return "critical"
    if score >= config.priority_high:
        return "high"
    if score >= config.priority_medium:
        return "medium"
    return "low"


def detect_collisions(
    grid: Grid,
    fuel_score: Optional[List[List[float]]],
    atmo_score: Optional[List[List[float]]],
    consequence_weight: List[List[float]],
    storm_cells: List[StormCell],
    config: AppConfig,
    threshold: float,
    ignition_score: Optional[List[List[float]]] = None,
    dry_lightning_probs: Optional[Dict[str, float]] = None,
) -> Dict:
    """
    Detect collisions between storm cells and high-risk grid cells.

    When ignition_score is provided (ML mode), severity uses:
        severity = 0.8 * ignition_score + 0.2 * consequence_weight

    When ignition_score is None (heuristic mode), severity uses:
        severity = 0.4 * fuel_score + 0.4 * atmo_score + 0.2 * consequence_weight

    When dry_lightning_probs is provided, each storm cell's contribution
    to threat is scaled by its dry lightning probability. A cell with
    dry_prob=0.8 poses much more fire ignition risk than one at 0.2.
    """
    rows, cols = grid.rows, grid.cols
    ml_mode = ignition_score is not None

    severity = []
    for r in range(rows):
        row = []
        for c in range(cols):
            if ml_mode:
                value = (
                    0.8 * ignition_score[r][c]
                    + config.consequence_layer_weight * consequence_weight[r][c]
                )
            else:
                value = (
                    config.fuel_layer_weight * fuel_score[r][c]
                    + config.atmospheric_layer_weight * atmo_score[r][c]
                    + config.consequence_layer_weight * consequence_weight[r][c]
                )
            row.append(value)
        severity.append(row)

    earliest = [[None for _ in range(cols)] for _ in range(rows)]
    storm_weight = [[1.0 for _ in range(cols)] for _ in range(rows)]

    for hour in range(1, config.horizon_hours + 1):
        projected = []
        for cell in storm_cells:
            distance_km = cell.speed_kmh * hour
            proj_lat, proj_lon = destination_point(cell.center_lat, cell.center_lon, cell.bearing_deg, distance_km)
            dry_prob = (dry_lightning_probs or {}).get(cell.id, 1.0)
            projected.append((proj_lat, proj_lon, cell.radius_km, dry_prob))

        for r, lat in enumerate(grid.lats):
            for c, lon in enumerate(grid.lons):
                if earliest[r][c] is not None:
                    continue
                if severity[r][c] < threshold:
                    continue
                hits = [
                    dry_prob
                    for p_lat, p_lon, radius, dry_prob in projected
                    if haversine_km(lat, lon, p_lat, p_lon) <= radius
                ]
                if hits:
                    earliest[r][c] = hour
                    storm_weight[r][c] = max(hits)

    features = []
    for r, lat in enumerate(grid.lats):
        for c, lon in enumerate(grid.lons):
            time_to_collision = earliest[r][c]
            if time_to_collision is None:
                continue

            sev = severity[r][c] * storm_weight[r][c]
            if not point_in_polygon(lon, lat, CALIFORNIA_LAND_POLYGON):
                continue

            polygon = cell_polygon(lon, lat, grid.resolution_deg)
            if not all(point_in_polygon(p_lon, p_lat, CALIFORNIA_LAND_POLYGON) for p_lon, p_lat in polygon):
                continue

            prio_score = priority_score(sev, time_to_collision)
            label = priority_label(prio_score, config)
            if consequence_weight[r][c] < 0.05:
                label = "low"

            props = {
                "cell_id": grid_cell_id(r, c),
                "severity_score": round(sev, 4),
                "priority_score": round(prio_score, 4),
                "time_to_collision_hours": time_to_collision,
                "response_priority": label,
                "consequence_weight": round(consequence_weight[r][c], 4),
                "forecast_hour": time_to_collision,
            }

            if dry_lightning_probs:
                props["dry_lightning_probability"] = round(storm_weight[r][c], 4)

            if ml_mode:
                props["ignition_score"] = round(ignition_score[r][c], 4)
            else:
                props["fuel_score"] = round(fuel_score[r][c], 4)
                props["atmo_score"] = round(atmo_score[r][c], 4)

            feature = {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [polygon],
                },
                "properties": props,
            }
            features.append(feature)

    features.sort(key=lambda f: f["properties"]["priority_score"], reverse=True)

    return {"type": "FeatureCollection", "features": features}
