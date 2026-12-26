"""Checks that values shown to the user come from the engine and agree with each other."""
import asyncio
from datetime import datetime, timezone

import pandas as pd

from app.agent import build_context, run_agent
from app.config import AppConfig
from app.engine.dry_lightning_classifier import classify_dry_lightning
from app.engine.pipeline import _classify_storm_cells_dry_lightning
from app.engine.storm_tracker import STORM_CELLS_PATH
from app.main import get_storms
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


def test_agent_context_shows_routed_drones_as_deployed():
    context = build_context(config=AppConfig())
    fleet, routes = context.split("ACTIVE ROUTES")
    routed = [line.split()[0] for line in routes.splitlines() if "→" in line]
    assert routed
    for drone_id in routed:
        line = next(l for l in fleet.splitlines() if l.strip().startswith(drone_id))
        assert "DEPLOYED" in line


def test_scripted_agent_replies_say_so(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    async def first_event():
        async for event in run_agent("status", "", trigger="periodic_scan"):
            return event

    event = asyncio.run(first_event())
    assert "SCRIPTED REPLY" in event["content"]
    assert event["content"].endswith("\n")
