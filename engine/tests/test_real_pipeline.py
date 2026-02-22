"""
Integration tests for the full real-data pipeline:
Real fire model (Prediction 1) + Real storm cells (Prediction 2)
→ dry lightning classification → collision detection → drone routing.
"""
import asyncio
import dataclasses

import httpx

from app.config import AppConfig, DEFAULT_BBOX, DEFAULT_START, DEFAULT_END
from app.main import app
import app.main as main_module


def _make_config(use_ml: bool = False) -> AppConfig:
    return dataclasses.replace(AppConfig(), use_ml_model=use_ml, use_real_storms=True)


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
# Health endpoint shows real storms config
# ----------------------------------------------------------------

def test_health_shows_real_storms():
    config = _make_config()
    resp = asyncio.run(_get("/health", config))
    assert resp.status_code == 200
    data = resp.json()
    assert data["config"]["use_real_storms"] is True


# ----------------------------------------------------------------
# Full pipeline: threats include dry_lightning_probability
# ----------------------------------------------------------------

def test_threats_have_dry_lightning_probability():
    """Threats from real storm cells should include dry_lightning_probability."""
    config = _make_config(use_ml=False)
    resp = asyncio.run(_get("/threats?threshold=0.10", config))
    assert resp.status_code == 200

    data = resp.json()
    features = data.get("features", [])
    assert len(features) >= 1

    # At least some features should have dry_lightning_probability
    has_dry_prob = [
        f for f in features
        if "dry_lightning_probability" in f.get("properties", {})
    ]
    assert len(has_dry_prob) > 0, "No features have dry_lightning_probability"

    for f in has_dry_prob:
        prob = f["properties"]["dry_lightning_probability"]
        assert 0.0 <= prob <= 1.0, f"dry_lightning_probability {prob} out of range"


def test_threats_ml_mode_with_real_storms():
    """ML mode with real storms should produce valid threats."""
    config = _make_config(use_ml=True)
    resp = asyncio.run(_get("/threats?threshold=0.10", config))
    assert resp.status_code == 200

    data = resp.json()
    features = data.get("features", [])
    assert len(features) >= 1

    for f in features:
        props = f["properties"]
        assert "ignition_score" in props
        assert "severity_score" in props
        assert 0.0 <= props["severity_score"] <= 1.0


# ----------------------------------------------------------------
# Simulation: siege vs baseline
# ----------------------------------------------------------------

def test_simulate_siege_vs_baseline():
    """
    The siege period (Aug 15-19) should produce more threats than
    a baseline period (Aug 1-5).
    """
    config = _make_config(use_ml=False)

    # Baseline simulation
    resp_baseline = asyncio.run(_post(
        "/simulate",
        {
            "start_time": "2020-08-01T00:00:00Z",
            "end_time": "2020-08-05T00:00:00Z",
            "threshold": 0.20,
        },
        config,
    ))
    assert resp_baseline.status_code == 200
    baseline_threats = resp_baseline.json()["threats"]["features"]

    # Siege simulation
    resp_siege = asyncio.run(_post(
        "/simulate",
        {
            "start_time": DEFAULT_START,
            "end_time": DEFAULT_END,
            "threshold": 0.20,
        },
        config,
    ))
    assert resp_siege.status_code == 200
    siege_threats = resp_siege.json()["threats"]["features"]

    assert len(siege_threats) >= len(baseline_threats), (
        f"Expected more threats during siege ({len(siege_threats)}) "
        f"than baseline ({len(baseline_threats)})"
    )


# ----------------------------------------------------------------
# Full simulate with routes
# ----------------------------------------------------------------

def test_full_simulate_with_routes():
    """Full simulation produces threats and routes."""
    config = _make_config(use_ml=False)
    resp = asyncio.run(_post(
        "/simulate",
        {
            "start_time": DEFAULT_START,
            "end_time": DEFAULT_END,
            "threshold": 0.20,
        },
        config,
    ))
    assert resp.status_code == 200
    data = resp.json()

    assert "threats" in data
    assert "routes" in data
    assert data["threats"]["type"] == "FeatureCollection"
    assert len(data["threats"]["features"]) >= 1

    # Verify priority ordering
    scores = [f["properties"]["priority_score"] for f in data["threats"]["features"]]
    assert all(scores[i] >= scores[i + 1] for i in range(len(scores) - 1))


def test_full_simulate_ml_mode():
    """Full simulation in ML mode with real storms."""
    config = _make_config(use_ml=True)
    resp = asyncio.run(_post(
        "/simulate",
        {
            "start_time": DEFAULT_START,
            "end_time": DEFAULT_END,
            "threshold": 0.10,
        },
        config,
    ))
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["threats"]["features"]) >= 1

    for f in data["threats"]["features"]:
        props = f["properties"]
        assert "ignition_score" in props
        assert "timestamp" in props
