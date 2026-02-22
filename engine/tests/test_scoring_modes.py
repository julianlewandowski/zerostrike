"""
Test that both heuristic and ML scoring modes produce valid pipeline output.
"""
import asyncio
import dataclasses

import httpx

from app.config import AppConfig, DEFAULT_START, DEFAULT_END
from app.main import app
import app.main as main_module


# ----------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------

def _make_config(use_ml: bool) -> AppConfig:
    return dataclasses.replace(AppConfig(), use_ml_model=use_ml)


async def _get(path: str, config: AppConfig):
    original = main_module.config
    main_module.config = config
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)
    finally:
        main_module.config = original


async def _post(path: str, body: dict, config: AppConfig):
    original = main_module.config
    main_module.config = config
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(path, json=body)
    finally:
        main_module.config = original


# ----------------------------------------------------------------
# Core properties present in both modes
# ----------------------------------------------------------------

REQUIRED_PROPS = {
    "cell_id",
    "severity_score",
    "priority_score",
    "time_to_collision_hours",
    "response_priority",
    "consequence_weight",
    "forecast_hour",
}


# ----------------------------------------------------------------
# Heuristic mode tests
# ----------------------------------------------------------------

def test_heuristic_threats_valid():
    config = _make_config(use_ml=False)
    resp = asyncio.run(_get("/threats?threshold=0.10", config))
    assert resp.status_code == 200

    data = resp.json()
    assert data["type"] == "FeatureCollection"
    features = data["features"]
    assert len(features) >= 1

    for f in features:
        props = f["properties"]
        assert REQUIRED_PROPS.issubset(props.keys())
        assert "fuel_score" in props
        assert "atmo_score" in props
        assert "ignition_score" not in props
        assert 0.0 <= props["severity_score"] <= 1.0
        assert props["priority_score"] > 0


def test_heuristic_simulate_valid():
    config = _make_config(use_ml=False)
    resp = asyncio.run(_post(
        "/simulate",
        {"start_time": DEFAULT_START, "end_time": DEFAULT_END},
        config,
    ))
    assert resp.status_code == 200
    data = resp.json()
    assert "threats" in data
    assert "routes" in data
    assert len(data["threats"]["features"]) >= 1


# ----------------------------------------------------------------
# ML mode tests
# ----------------------------------------------------------------

def test_ml_threats_valid():
    config = _make_config(use_ml=True)
    resp = asyncio.run(_get("/threats?threshold=0.10", config))
    assert resp.status_code == 200

    data = resp.json()
    assert data["type"] == "FeatureCollection"
    features = data["features"]
    assert len(features) >= 1

    for f in features:
        props = f["properties"]
        assert REQUIRED_PROPS.issubset(props.keys())
        assert "ignition_score" in props
        assert "fuel_score" not in props
        assert "atmo_score" not in props
        assert 0.0 <= props["severity_score"] <= 1.0
        assert 0.0 <= props["ignition_score"] <= 1.0
        assert props["priority_score"] > 0


def test_ml_simulate_valid():
    config = _make_config(use_ml=True)
    resp = asyncio.run(_post(
        "/simulate",
        {"start_time": DEFAULT_START, "end_time": DEFAULT_END, "threshold": 0.10},
        config,
    ))
    assert resp.status_code == 200
    data = resp.json()
    assert "threats" in data
    assert "routes" in data
    assert len(data["threats"]["features"]) >= 1


# ----------------------------------------------------------------
# Health endpoint
# ----------------------------------------------------------------

def test_health_heuristic_mode():
    config = _make_config(use_ml=False)
    resp = asyncio.run(_get("/health", config))
    assert resp.status_code == 200
    data = resp.json()
    assert data["config"]["scoring_mode"] == "heuristic"


def test_health_ml_mode():
    config = _make_config(use_ml=True)
    resp = asyncio.run(_get("/health", config))
    assert resp.status_code == 200
    data = resp.json()
    assert data["config"]["scoring_mode"] == "ml"


# ----------------------------------------------------------------
# /layers endpoint
# ----------------------------------------------------------------

def test_layers_heuristic_has_fuel_atmospheric():
    config = _make_config(use_ml=False)
    resp = asyncio.run(_get("/layers", config))
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["scoring_mode"] == "heuristic"
    assert "fuel" in data["layers"]
    assert "atmospheric" in data["layers"]
    assert "consequence" in data["layers"]


def test_layers_ml_has_ignition():
    config = _make_config(use_ml=True)
    resp = asyncio.run(_get("/layers", config))
    assert resp.status_code == 200
    data = resp.json()
    assert data["meta"]["scoring_mode"] == "ml"
    assert "ml_ignition" in data["layers"]
    assert "consequence" in data["layers"]
    assert "fuel" not in data["layers"]
    assert "atmospheric" not in data["layers"]
