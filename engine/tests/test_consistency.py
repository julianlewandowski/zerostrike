"""Checks that values shown to the user come from the engine and agree with each other."""
import asyncio
from datetime import datetime, timezone

import pandas as pd

from app.agent import engine_summary, format_context, gather_state, run_agent
from app.config import AppConfig
from app.engine.dry_lightning_classifier import classify_dry_lightning
from app.engine.pipeline import _classify_storm_cells_dry_lightning
from app.engine.storm_tracker import STORM_CELLS_PATH
from app.main import get_storms, get_threats
from app.models import BBox, StormCell
from app.utils.geo import generate_grid


def test_cloud_base_is_converted_to_metres_for_the_classifier():
    grid = generate_grid(BBox(min_lon=-121.0, min_lat=38.0, max_lon=-120.95, max_lat=38.05), 0.05)
    cell = StormCell(id="s", center_lat=38.02, center_lon=-120.98, radius_km=10, speed_kmh=10, bearing_deg=0)
    probs = _classify_storm_cells_dry_lightning(
        [cell], cape=[[1500.0]], dpd=[[20.0]], cbh_km=[[3.5]], rh=[[15.0]], precip_eff=[[0.05]], grid=grid,
    )
    expected = classify_dry_lightning(1500.0, 20.0, 3500.0, 15.0, 0.05)
    assert expected.criteria_met == 5
    assert probs["s"] == expected.dry_lightning_probability


def test_storms_report_observed_cape():
    when = datetime(2020, 8, 17, 6, tzinfo=timezone.utc)
    storms = get_storms(None, None, None, None, time=when.isoformat())
    assert storms

    observed = pd.read_parquet(STORM_CELLS_PATH)
    for storm in storms:
        cape = observed.loc[observed["cell_id"] == storm["cell_id"], "cape_max"]
        assert storm["cape_max"] in set(cape)
        assert 0.0 <= storm["dry_lightning_probability"] <= 1.0


SIEGE = datetime(2020, 8, 16, 18, tzinfo=timezone.utc)


def test_agent_sees_the_same_threats_as_the_dashboard():
    state = gather_state(SIEGE, AppConfig())
    threats = get_threats(None, None, None, None, time=SIEGE.isoformat(), data_mode="hybrid", threshold=None)["features"]
    assert state["threat_count"] == len(threats) > 0
    assert sum(state["by_priority"].values()) == len(threats)
    assert state["top_threats"][0]["cell_id"] == threats[0]["properties"]["cell_id"]


def test_agent_context_shows_routed_drones_as_assigned():
    fleet, routes = format_context(gather_state(SIEGE, AppConfig())).split("PLANNED ROUTES")
    routed = [line.split()[0] for line in routes.splitlines() if "→" in line]
    assert routed
    for drone_id in routed:
        line = next(l for l in fleet.splitlines() if l.strip().startswith(drone_id))
        assert "ASSIGNED" in line


def test_agent_without_a_key_replies_with_engine_figures(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    state = gather_state(SIEGE, AppConfig())

    async def collect():
        return [event async for event in run_agent("status", state)]

    events = asyncio.run(collect())
    text = "".join(e.get("content", "") for e in events)
    assert events[-1] == {"type": "done"}
    assert "Claude is not connected" in text
    assert f"{state['threat_count']} active threats" in text
    assert state["top_threats"][0]["cell_id"] in text


def test_agent_summary_with_no_threats():
    quiet = gather_state(datetime(2020, 8, 15, 6, tzinfo=timezone.utc), AppConfig())
    assert engine_summary(quiet, "test")[1:] == ["[SCAN] No active threats at this time."]
