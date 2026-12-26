"""Checks that the engine's answers are right, not only well formed."""
import csv
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig, DEFAULT_BBOX, DEFAULT_TIME
from app.data import get_provider
from app.data.fires import FIRES_PATH
from app.data.real import WEATHER_PATH
from app.engine.pipeline import compute_layers
from app.main import app
from app.models import BBox
from app.utils.geo import destination_point, generate_grid, haversine_km

client = TestClient(app)
CONFIG = AppConfig()
BOX = BBox(**dict(zip(("min_lon", "min_lat", "max_lon", "max_lat"), DEFAULT_BBOX)))
SIEGE = datetime(2020, 8, 16, 18, tzinfo=timezone.utc)
QUIET = datetime(2020, 8, 15, 6, tzinfo=timezone.utc)


def centre(feature):
    ring = feature["geometry"]["coordinates"][0][:4]
    return sum(p[1] for p in ring) / 4, sum(p[0] for p in ring) / 4


def threats_at(when):
    response = client.get("/threats", params={"time": when.isoformat()})
    assert response.status_code == 200
    return response.json()["features"]


@pytest.fixture(scope="module")
def simulation():
    response = client.post("/simulate", json={})
    assert response.status_code == 200
    return response.json()


# ── Inputs ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("getter, column, scale", [
    ("get_cape", "cape", 1.0),
    ("get_dewpoint_depression", "dewpoint_depression", 1.0),
    ("get_cloud_base_height", "cloud_base_height_m", 0.001),
    ("get_low_level_rh", "low_level_rh", 1.0),
    ("get_wind_speed", "wind_speed_kmh", 1.0),
    ("get_precip_efficiency", "precip_efficiency", 1.0),
])
def test_scoring_uses_the_recorded_weather(getter, column, scale):
    grid = generate_grid(BOX, 0.05)
    field = getattr(get_provider("hybrid"), getter)(BOX, grid, SIEGE)

    recorded = pd.read_parquet(WEATHER_PATH, filters=[("timestamp", "==", pd.Timestamp("2020-08-16 18:00"))])
    for r, c in ((5, 60), (30, 50), (60, 110)):
        at_cell = recorded[
            np.isclose(recorded["lat"], grid.lats[r], atol=0.02) & np.isclose(recorded["lon"], grid.lons[c], atol=0.02)
        ]
        assert len(at_cell) == 1
        assert field[r][c] == pytest.approx(float(at_cell[column].iloc[0]) * scale)


def test_weather_outside_the_recorded_days_is_not_passed_off_as_real():
    grid = generate_grid(BOX, 0.05)
    outside = datetime(2020, 9, 1, tzinfo=timezone.utc)
    assert get_provider("real").get_cape(BOX, grid, outside) is None
    assert get_provider("hybrid").get_cape(BOX, grid, outside) is not None


# ── Threats ──────────────────────────────────────────────────────────

def test_storms_over_dry_ground_raise_critical_threats_and_no_storms_raise_none():
    assert not client.get("/storms", params={"time": "2020-08-15T12:00:00Z"}).json()
    assert threats_at(datetime(2020, 8, 15, 12, tzinfo=timezone.utc)) == []

    siege = [t["properties"]["response_priority"] for t in threats_at(SIEGE)]
    assert siege.count("critical") >= 50


def test_every_threat_is_dangerous_ground_that_a_storm_reaches():
    storms = client.get("/storms", params={"time": SIEGE.isoformat()}).json()
    grid, _, _, consequence, _, ignition, _ = compute_layers(BOX, SIEGE, "hybrid", CONFIG)

    for threat in threats_at(SIEGE):
        props = threat["properties"]
        lat, lon = centre(threat)
        hours = props["time_to_collision_hours"]

        def reached(h):
            return [
                s for s in storms
                if haversine_km(lat, lon, *destination_point(
                    s["center_lat"], s["center_lon"], s["bearing_deg"], s["speed_kmh"] * h)) <= s["radius_km"] + 0.01
            ]

        assert reached(hours)
        r = int(np.argmin(np.abs(np.array(grid.lats) - lat)))
        c = int(np.argmin(np.abs(np.array(grid.lons) - lon)))
        ground = 0.8 * ignition[r][c] + 0.2 * consequence[r][c]
        assert ground >= CONFIG.threat_threshold
        dry = max(s["dry_lightning_probability"] for s in reached(hours))
        assert props["severity_score"] == pytest.approx(ground * dry, abs=1e-3)


def test_model_scores_ground_that_burned_above_ground_that_did_not():
    """A sanity check only: the model was trained on this month."""
    grid, *_, ignition, _ = compute_layers(BOX, SIEGE, "hybrid", CONFIG)
    burned = np.zeros((grid.rows, grid.cols), dtype=bool)
    with open(FIRES_PATH) as f:
        for row in csv.DictReader(f):
            if "2020-08-17" <= row["acq_date"] <= "2020-08-19":
                r = int((float(row["latitude"]) - BOX.min_lat) / grid.resolution_deg)
                c = int((float(row["longitude"]) - BOX.min_lon) / grid.resolution_deg)
                if 0 <= r < grid.rows and 0 <= c < grid.cols:
                    burned[r][c] = True
    scores = np.array(ignition)
    assert burned.sum() > 50
    assert scores[burned].mean() > 1.5 * scores[~burned].mean()


def test_land_risk_stays_on_land():
    features = client.get("/land-risk").json()["features"]
    assert features
    for feature in features:
        lat, lon = centre(feature)
        assert not (lat < 37.0 and lon < -122.5), "cell in the Pacific"


# ── Replay ───────────────────────────────────────────────────────────

def test_replay_shows_each_step_as_the_engine_sees_it(simulation):
    assert len(simulation["steps"]) == 20
    for when in (SIEGE, QUIET, datetime(2020, 8, 17, 12, tzinfo=timezone.utc)):
        stamp = when.strftime("%Y-%m-%dT%H:%M:%SZ")
        assert stamp in [s["timestamp"] for s in simulation["steps"]]
        replayed = {
            f["properties"]["cell_id"] for f in simulation["threats"]["features"]
            if f["properties"]["timestamp"] == stamp
        }
        assert replayed == {f["properties"]["cell_id"] for f in threats_at(when)}


def test_replay_counts_real_fire_detections(simulation):
    start = datetime(2020, 8, 15, tzinfo=timezone.utc)
    detections = []
    with open(FIRES_PATH) as f:
        for row in csv.DictReader(f):
            clock = int(row["acq_time"])
            day = datetime.strptime(row["acq_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            detections.append(day + timedelta(hours=clock // 100, minutes=clock % 100))
    for step in simulation["steps"]:
        end = datetime.fromisoformat(step["timestamp"].replace("Z", "+00:00"))
        assert step["fires_detected"] == sum(start <= t <= end for t in detections)
    assert simulation["steps"][-1]["fires_detected"] > 1000


def test_replay_sends_each_drone_to_one_threat_in_range(simulation):
    threats = {(f["properties"]["timestamp"], f["properties"]["cell_id"]) for f in simulation["threats"]["features"]}
    seen = set()
    for route in simulation["routes"]["features"]:
        p = route["properties"]
        assert (p["timestamp"], p["target_cell_id"]) in threats
        assert p["distance_km"] <= CONFIG.routing_range_km
        for key in ((p["timestamp"], p["drone_id"]), (p["timestamp"], p["target_cell_id"])):
            assert key not in seen
            seen.add(key)


def test_drones_go_to_urgent_threats_before_low_ones():
    priority = {t["properties"]["cell_id"]: t["properties"]["response_priority"] for t in threats_at(SIEGE)}
    routes = client.get("/routes", params={"time": SIEGE.isoformat()}).json()["features"]
    assert routes
    assert all(priority[r["properties"]["target_cell_id"]] == "critical" for r in routes)


# ── Defaults ─────────────────────────────────────────────────────────

def test_defaults_are_the_trained_model_at_the_siege():
    health = client.get("/health").json()["config"]
    assert health["scoring_mode"] == "ml"
    assert health["use_real_storms"] is True
    assert health["default_time"] == DEFAULT_TIME
    assert client.get("/threats").json()["features"] == threats_at(SIEGE)


def test_model_stats_are_the_cross_validated_ones():
    assert client.get("/model-stats").json() == {
        "auc_pr": 0.782, "auc_roc": 0.965, "samples": 31922, "fire_samples": 2902,
    }
