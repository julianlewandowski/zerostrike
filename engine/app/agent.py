"""
ZeroStrike AI Agent — single-file proof of concept.

Takes a user message (or system trigger) + dashboard context,
sends it to Claude, streams the response as SSE events.
Without Claude it replies with a plain summary of the same engine data.
"""

import json
import logging
import os
from collections import Counter
from datetime import datetime
from typing import AsyncGenerator

from app.config import AppConfig, DEFAULT_BBOX
from app.engine.pipeline import compute_threats
from app.engine.routing import plan_routes, prepare_drones, DEFAULT_DEPOTS
from app.models import BBox
from app.utils.time import to_iso

logger = logging.getLogger(__name__)

# ── California landmarks ─────────────────────────────────────────────
_LANDMARKS = [
    ("Mendocino NF", 39.5, -122.9),
    ("SCU Complex", 37.5, -121.5),
    ("Diablo Range", 37.4, -121.5),
    ("Santa Cruz Mtns", 37.1, -122.1),
    ("LNU Complex", 38.8, -122.5),
    ("Sacramento Valley", 38.6, -121.5),
    ("Sierra Foothills", 38.4, -120.8),
    ("Central Valley", 37.3, -120.5),
    ("Sequoia NF", 36.4, -118.8),
]


def nearest_zone(lat: float, lon: float) -> str:
    best = _LANDMARKS[0][0]
    best_dist = float("inf")
    for name, la, lo in _LANDMARKS:
        d = (la - lat) ** 2 + (lo - lon) ** 2
        if d < best_dist:
            best_dist = d
            best = name
    return best


# ── System prompt ─────────────────────────────────────────────────────

SYSTEM_PROMPT_TEMPLATE = """You are ZeroStrike's autonomous threat analysis agent. You analyse wildfire threats across Northern California during the August 2020 lightning siege, using historical weather replayed through the ZeroStrike engine.

Current system state:
{context}

You are direct, precise, and operationally focused. When analyzing threats, reference specific cell IDs, severity scores, and locations. When recommending actions, specify which drone from which depot and the expected ETA. Use only figures given above; if something is not listed, say it is not available. You can recommend a dispatch but cannot carry one out. Think step-by-step about developing situations.

Format your response as a series of short operational statements, each prefixed with a type tag:
[SCAN] — when observing the current state
[ANALYSIS] — when reasoning about a threat
[DECISION] — when recommending an action
[ALERT] — when flagging something urgent
[STATUS] — when reporting system health

Keep each statement to 1-2 sentences. Be concise like a military operator, not verbose like an assistant."""


# ── Context assembly ──────────────────────────────────────────────────

def gather_state(when: datetime, config: AppConfig, map_focus: dict | None = None) -> dict:
    """Threats, routes and fleet at one moment, as shown on the dashboard."""
    bbox = BBox(
        min_lon=DEFAULT_BBOX[0], min_lat=DEFAULT_BBOX[1],
        max_lon=DEFAULT_BBOX[2], max_lat=DEFAULT_BBOX[3],
    )
    threats = compute_threats(bbox, when, "hybrid", config, config.threat_threshold)
    routes = plan_routes(
        threats, config,
        top_n=config.routing_top_n,
        drone_count=config.routing_drone_count,
        speed_kmh=config.routing_speed_kmh,
        range_km=config.routing_range_km,
    )

    top_threats = []
    for feature in threats["features"][:5]:
        props = feature["properties"]
        ring = feature["geometry"]["coordinates"][0][:-1]
        lon = sum(p[0] for p in ring) / len(ring)
        lat = sum(p[1] for p in ring) / len(ring)
        top_threats.append({
            "cell_id": props["cell_id"],
            "severity": round(props["severity_score"], 3),
            "priority": props["response_priority"],
            "location": nearest_zone(lat, lon),
            "ttc_hours": props["time_to_collision_hours"],
        })

    focus = {"lat": 37.8, "lon": -121.5, "zoom": 6.0, **(map_focus or {})}
    return {
        "time": to_iso(when),
        "threat_count": len(threats["features"]),
        "by_priority": dict(Counter(f["properties"]["response_priority"] for f in threats["features"])),
        "top_threats": top_threats,
        "routes": [
            {
                "drone": r["properties"]["drone_id"],
                "depot": r["properties"]["depot_name"],
                "target": r["properties"]["target_cell_id"],
                "eta_min": r["properties"]["eta_minutes"],
            }
            for r in routes["features"]
        ],
        "drones": [
            {"id": drone_id, "depot": depot.name}
            for drone_id, depot in prepare_drones(config.routing_drone_count, DEFAULT_DEPOTS)
        ],
        "focus": {**focus, "region": nearest_zone(focus["lat"], focus["lon"])},
    }


def format_context(state: dict) -> str:
    """The state as text for Claude's system prompt."""
    assigned = {r["drone"] for r in state["routes"]}
    threat_lines = [
        f"  {t['cell_id']} | severity={t['severity']} | priority={t['priority']} "
        f"| location={t['location']} | time_to_collision={t['ttc_hours']}h"
        for t in state["top_threats"]
    ]
    fleet_lines = [
        f"  {d['id']} @ {d['depot']} — {'ASSIGNED' if d['id'] in assigned else 'STANDBY'}"
        for d in state["drones"]
    ]
    route_lines = [
        f"  {r['drone']} from {r['depot']} → {r['target']} | ETA {r['eta_min']} min"
        for r in state["routes"]
    ]
    focus = state["focus"]
    newline = "\n"
    return f"""TIME SHOWN: {state['time']}

THREAT SUMMARY
  Total active threats: {state['threat_count']}
  By priority: {json.dumps(state['by_priority'])}
  Top threats:
{newline.join(threat_lines) or '  None at this time'}

FLEET STATUS
{newline.join(fleet_lines)}

PLANNED ROUTES
{newline.join(route_lines) or '  None'}

MAP FOCUS
  Operator viewing: {focus['region']} ({focus['lat']:.4f}°N, {abs(focus['lon']):.4f}°W)
  Zoom level: {focus['zoom']}"""


# ── Trigger → message mapping ────────────────────────────────────────

def trigger_to_message(trigger: str, data: dict) -> str:
    if trigger == "periodic_scan":
        return "Perform a routine scan of the current threat landscape."
    elif trigger == "new_critical_threat":
        details = data.get("details", "unknown zone")
        return f"A new critical threat zone has appeared: {details}. Assess and recommend."
    elif trigger == "metric_change":
        old = data.get("old", "?")
        new = data.get("new", "?")
        return f"Threat count has changed from {old} to {new}. Analyze the shift."
    elif trigger == "zone_focus":
        lat = data.get("lat", 37.8)
        lon = data.get("lon", -121.5)
        region = data.get("region_name", nearest_zone(lat, lon))
        return f"Operator is now focused on {region} at coordinates {lat}, {lon}. Brief me on this area."
    elif trigger == "zone_analysis":
        cell_id = data.get("cell_id", "unknown")
        severity = data.get("severity", 0)
        lat = data.get("lat", 37.8)
        lon = data.get("lon", -121.5)
        region = nearest_zone(lat, lon)
        return (
            f"Operator requests full analysis of threat zone {cell_id} in {region}. "
            f"Severity: {severity}. Coordinates: {lat}, {lon}. "
            "Provide scan, analysis and recommendation."
        )
    elif trigger == "replay_start":
        return (
            "Historical replay mode activated. We are reviewing the August 2020 "
            "Northern California Lightning Siege — one of the most destructive dry "
            "lightning events in California history. Provide initial briefing."
        )
    elif trigger == "replay_update":
        ts = data.get("timestamp", "")
        threat_count = data.get("threat_count", 0)
        index = data.get("index", 0)
        return (
            f"Replay update at timestamp {ts}. {threat_count} active threat zones detected. "
            f"Timeline position: step {index}. Provide situational commentary."
        )
    return "Provide a status update."


# ── Reply without Claude ─────────────────────────────────────────────

def engine_summary(state: dict, reason: str) -> list[str]:
    """Plain summary of the engine's output, used when Claude cannot reply."""
    lines = [f"[STATUS] {reason}. Showing an engine summary for {state['time']}."]
    if not state["top_threats"]:
        return lines + ["[SCAN] No active threats at this time."]

    counts = ", ".join(
        f"{state['by_priority'][p]} {p}"
        for p in ("critical", "high", "medium", "low") if p in state["by_priority"]
    )
    top = state["top_threats"][0]
    lines.append(f"[SCAN] {state['threat_count']} active threats: {counts}.")
    lines.append(
        f"[ANALYSIS] Highest priority: {top['cell_id']} near {top['location']}, "
        f"severity {top['severity']}, storm arrives in {top['ttc_hours']}h."
    )
    for route in state["routes"][:3]:
        lines.append(
            f"[DECISION] {route['drone']} from {route['depot']} → {route['target']}, ETA {route['eta_min']} min."
        )
    return lines


# ── Agent runner ─────────────────────────────────────────────────────

async def run_agent(message: str, state: dict) -> AsyncGenerator[dict, None]:
    """
    Stream agent response as dicts: {"type": "thinking", "content": "..."}
    Final event: {"type": "done"}
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    if api_key:
        try:
            async for event in _stream_claude(message, format_context(state), api_key):
                yield event
            return
        except Exception:
            logger.exception("Claude request failed; sending an engine summary")
            reason = "Claude request failed"
    else:
        reason = "Claude is not connected (no ANTHROPIC_API_KEY)"

    for line in engine_summary(state, reason):
        yield {"type": "thinking", "content": line + "\n"}

    yield {"type": "done"}


async def _stream_claude(
    message: str, context: str, api_key: str,
) -> AsyncGenerator[dict, None]:
    """Stream from Claude API using anthropic SDK."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=api_key)
    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(context=context)

    async with client.messages.stream(
        model="claude-sonnet-5-6",
        max_tokens=8000,  # includes thinking, which this model always does
        output_config={"effort": "low"},  # replies are a few short lines
        system=system_prompt,
        messages=[{"role": "user", "content": message}],
    ) as stream:
        async for text in stream.text_stream:
            yield {"type": "thinking", "content": text}

    yield {"type": "done"}
