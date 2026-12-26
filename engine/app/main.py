import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import AppConfig, DEFAULT_BBOX, DEFAULT_END, DEFAULT_START, DEFAULT_TIME
from app.agent import nearest_zone
from app.engine.pipeline import compute_layers, compute_simulation, compute_threats, storm_summaries
from app.engine.routing import plan_routes
from app.models import BBox, SimRequest, AgentChatRequest, AgentTriggerRequest
from app.utils.geo import CALIFORNIA_LAND_POLYGON, point_in_polygon
from app.utils.time import parse_time, to_iso

app = FastAPI(title="ZeroStrike Backend", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
config = AppConfig()


def validate_bbox(bbox: BBox) -> None:
    if bbox.min_lat >= bbox.max_lat or bbox.min_lon >= bbox.max_lon:
        raise HTTPException(status_code=400, detail="Invalid bbox: min values must be less than max values")


def resolve_bbox(
    min_lon: Optional[float],
    min_lat: Optional[float],
    max_lon: Optional[float],
    max_lat: Optional[float],
) -> BBox:
    if None in (min_lon, min_lat, max_lon, max_lat):
        return BBox(
            min_lon=DEFAULT_BBOX[0],
            min_lat=DEFAULT_BBOX[1],
            max_lon=DEFAULT_BBOX[2],
            max_lat=DEFAULT_BBOX[3],
        )
    return BBox(min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat)


def resolve_threshold(value: Optional[float]) -> float:
    if value is None:
        return config.threat_threshold
    return value


def bbox_to_dict(bbox: BBox) -> dict:
    if hasattr(bbox, "model_dump"):
        return bbox.model_dump()
    return bbox.dict()


def resolve_data_mode(value: Optional[str]) -> str:
    if value in (None, ""):
        return "hybrid"
    if value not in {"hybrid", "real", "synthetic"}:
        raise HTTPException(status_code=400, detail="data_mode must be one of: hybrid, real, synthetic")
    return value


@app.get("/health")
def health():
    return {
        "status": "ok",
        "config": {
            "scoring_mode": "ml" if config.use_ml_model else "heuristic",
            "use_real_storms": config.use_real_storms,
            "grid_resolution_deg": config.grid_resolution_deg,
            "horizon_hours": config.horizon_hours,
            "threat_threshold": config.threat_threshold,
            "default_bbox": {
                "min_lon": DEFAULT_BBOX[0],
                "min_lat": DEFAULT_BBOX[1],
                "max_lon": DEFAULT_BBOX[2],
                "max_lat": DEFAULT_BBOX[3],
            },
            "default_start": DEFAULT_START,
            "default_end": DEFAULT_END,
            "default_time": DEFAULT_TIME,
        },
    }


@app.get("/layers")
def get_layers(
    min_lon: Optional[float] = Query(None),
    min_lat: Optional[float] = Query(None),
    max_lon: Optional[float] = Query(None),
    max_lat: Optional[float] = Query(None),
    time: Optional[str] = Query(None),
    data_mode: Optional[str] = Query("hybrid"),
):
    bbox = resolve_bbox(min_lon, min_lat, max_lon, max_lat)
    validate_bbox(bbox)

    when = parse_time(time, DEFAULT_TIME)
    mode = resolve_data_mode(data_mode)

    try:
        grid, fuel, atmo, consequence, _, ignition, _dry_probs = compute_layers(bbox, when, mode, config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    scoring_mode = "ml" if config.use_ml_model else "heuristic"
    meta = {
        "resolution_deg": grid.resolution_deg,
        "rows": grid.rows,
        "cols": grid.cols,
        "bbox": bbox_to_dict(bbox),
        "time": to_iso(when),
        "data_mode": mode,
        "scoring_mode": scoring_mode,
    }

    if config.use_ml_model:
        layers = {"ml_ignition": ignition, "consequence": consequence}
    else:
        layers = {"fuel": fuel, "atmospheric": atmo, "consequence": consequence}

    return {"meta": meta, "layers": layers}


@app.get("/threats")
def get_threats(
    min_lon: Optional[float] = Query(None),
    min_lat: Optional[float] = Query(None),
    max_lon: Optional[float] = Query(None),
    max_lat: Optional[float] = Query(None),
    time: Optional[str] = Query(None),
    data_mode: Optional[str] = Query("hybrid"),
    threshold: Optional[float] = Query(None),
):
    bbox = resolve_bbox(min_lon, min_lat, max_lon, max_lat)
    validate_bbox(bbox)

    when = parse_time(time, DEFAULT_TIME)
    mode = resolve_data_mode(data_mode)
    threat_threshold = resolve_threshold(threshold)

    try:
        return compute_threats(bbox, when, mode, config, threat_threshold)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/routes")
def get_routes(
    min_lon: Optional[float] = Query(None),
    min_lat: Optional[float] = Query(None),
    max_lon: Optional[float] = Query(None),
    max_lat: Optional[float] = Query(None),
    time: Optional[str] = Query(None),
    data_mode: Optional[str] = Query("hybrid"),
    threshold: Optional[float] = Query(None),
):
    bbox = resolve_bbox(min_lon, min_lat, max_lon, max_lat)
    validate_bbox(bbox)

    when = parse_time(time, DEFAULT_TIME)
    mode = resolve_data_mode(data_mode)
    threat_threshold = resolve_threshold(threshold)

    try:
        threats = compute_threats(bbox, when, mode, config, threat_threshold)
        return plan_routes(
            threats,
            config,
            top_n=config.routing_top_n,
            drone_count=config.routing_drone_count,
            speed_kmh=config.routing_speed_kmh,
            range_km=config.routing_range_km,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/simulate")
def simulate(request: SimRequest):
    bbox = request.bbox or BBox(
        min_lon=DEFAULT_BBOX[0],
        min_lat=DEFAULT_BBOX[1],
        max_lon=DEFAULT_BBOX[2],
        max_lat=DEFAULT_BBOX[3],
    )
    validate_bbox(bbox)

    start = parse_time(request.start_time, DEFAULT_START)
    end = parse_time(request.end_time, DEFAULT_END)
    mode = resolve_data_mode(request.data_mode)
    threat_threshold = resolve_threshold(request.threshold)
    step_hours = request.step_hours or config.simulate_step_hours

    try:
        return compute_simulation(bbox, start, end, mode, config, threat_threshold, step_hours)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/land-risk")
def get_land_risk(
    min_lon: Optional[float] = Query(None),
    min_lat: Optional[float] = Query(None),
    max_lon: Optional[float] = Query(None),
    max_lat: Optional[float] = Query(None),
    time: Optional[str] = Query(None),
    data_mode: Optional[str] = Query("hybrid"),
):
    """Return severity grid as GeoJSON polygons classified by risk level."""
    bbox = resolve_bbox(min_lon, min_lat, max_lon, max_lat)
    validate_bbox(bbox)
    when = parse_time(time, DEFAULT_TIME)
    mode = resolve_data_mode(data_mode)

    try:
        grid, fuel, atmo, consequence, _, ignition, _ = compute_layers(bbox, when, mode, config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Levels are relative: percentiles of severity over the land in view
    res = grid.resolution_deg
    half = res / 2.0
    severity_grid = []

    for r in range(grid.rows):
        row = []
        for c in range(grid.cols):
            if not point_in_polygon(grid.lons[c], grid.lats[r], CALIFORNIA_LAND_POLYGON):
                row.append(0.0)
                continue
            if config.use_ml_model and ignition is not None:
                s = (
                    config.fuel_layer_weight + config.atmospheric_layer_weight
                ) * ignition[r][c] + config.consequence_layer_weight * consequence[r][c]
            else:
                s = (
                    config.fuel_layer_weight * (fuel[r][c] if fuel else 0)
                    + config.atmospheric_layer_weight * (atmo[r][c] if atmo else 0)
                    + config.consequence_layer_weight * consequence[r][c]
                )
            row.append(s)
        severity_grid.append(row)

    # Determine thresholds from actual data distribution
    all_sevs = sorted(s for row in severity_grid for s in row if s > 0.15)
    if all_sevs:
        p90 = all_sevs[int(len(all_sevs) * 0.90)]
        p70 = all_sevs[int(len(all_sevs) * 0.70)]
        p40 = all_sevs[int(len(all_sevs) * 0.40)]
    else:
        p90, p70, p40 = 0.6, 0.4, 0.2

    features = []
    for r in range(grid.rows):
        for c in range(grid.cols):
            severity = severity_grid[r][c]

            if severity < p40:
                continue

            if severity >= p90:
                level = "critical"
            elif severity >= p70:
                level = "moderate"
            else:
                level = "elevated"

            lat = grid.lats[r]
            lon = grid.lons[c]
            features.append({
                "type": "Feature",
                "properties": {
                    "id": f"LR-r{r}c{c}",
                    "level": level,
                    "name": nearest_zone(lat, lon),
                    "severity": round(severity, 4),
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [lon - half, lat - half],
                        [lon + half, lat - half],
                        [lon + half, lat + half],
                        [lon - half, lat + half],
                        [lon - half, lat - half],
                    ]],
                },
            })

    return {"type": "FeatureCollection", "features": features}


@app.get("/storms")
def get_storms(
    min_lon: Optional[float] = Query(None),
    min_lat: Optional[float] = Query(None),
    max_lon: Optional[float] = Query(None),
    max_lat: Optional[float] = Query(None),
    time: Optional[str] = Query(None),
):
    """Return active storm cells with CAPE and dry lightning probability."""
    bbox = resolve_bbox(min_lon, min_lat, max_lon, max_lat)
    validate_bbox(bbox)
    when = parse_time(time, DEFAULT_TIME)

    *_, storm_cells, _, dry_probs = compute_layers(bbox, when, "hybrid", config)
    return storm_summaries(storm_cells, dry_probs)


# ── Model evaluation stats ──────────────────────────────────────────
_CV_RESULTS = Path(__file__).resolve().parent.parent / "model" / "evaluation" / "cv_results.json"


@app.get("/model-stats")
def model_stats():
    """Cross-validated results of the saved ignition model (see model/evaluation/README.md)."""
    cv = json.loads(_CV_RESULTS.read_text())
    return {
        "auc_pr": round(cv["aucpr_mean"], 3),
        "auc_roc": round(cv["aucroc_mean"], 3),
        "samples": cv["n_samples"],
        "fire_samples": cv["n_positives"],
    }


# ── Agent endpoints ──────────────────────────────────────────────────
from starlette.responses import StreamingResponse
from app.agent import gather_state, run_agent, trigger_to_message


async def _agent_sse_stream(message: str, state: dict):
    """Async generator that yields SSE-formatted events."""
    async for event in run_agent(message, state):
        yield f"data: {json.dumps(event)}\n\n"


def _agent_response(message: str, time: Optional[str], map_focus: Optional[dict]) -> StreamingResponse:
    state = gather_state(parse_time(time, DEFAULT_TIME), config, map_focus)
    return StreamingResponse(
        _agent_sse_stream(message, state),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/agent/chat")
def agent_chat(request: AgentChatRequest):
    focus = {"lat": request.map_focus.lat, "lon": request.map_focus.lon, "zoom": request.map_focus.zoom}
    return _agent_response(request.message, request.time, focus)


@app.post("/agent/trigger")
def agent_trigger(request: AgentTriggerRequest):
    message = trigger_to_message(request.trigger, request.data)
    return _agent_response(message, request.data.get("timestamp"), request.data.get("map_focus"))
