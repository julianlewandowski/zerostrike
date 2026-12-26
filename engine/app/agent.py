"""
ZeroStrike AI Agent — single-file proof of concept.

Takes a user message (or system trigger) + dashboard context,
sends it to Claude, streams the response as SSE events.
Falls back to scripted replies, labelled as such, when Claude is unavailable.
"""

import asyncio
import json
import logging
import os
import random
from datetime import datetime, timezone
from typing import AsyncGenerator

from app.config import AppConfig, DEFAULT_BBOX, DEFAULT_START
from app.engine.pipeline import compute_threats
from app.engine.routing import plan_routes, prepare_drones, DEFAULT_DEPOTS
from app.models import BBox
from app.utils.time import parse_time

logger = logging.getLogger(__name__)

# ── California landmarks (reused from main.py) ───────────────────────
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


def _nearest_zone(lat: float, lon: float) -> str:
    best = _LANDMARKS[0][0]
    best_dist = float("inf")
    for name, la, lo in _LANDMARKS:
        d = (la - lat) ** 2 + (lo - lon) ** 2
        if d < best_dist:
            best_dist = d
            best = name
    return best


# ── System prompt ─────────────────────────────────────────────────────

SYSTEM_PROMPT_TEMPLATE = """You are ZeroStrike's autonomous threat analysis agent. You monitor the wildfire threat landscape across Northern California and provide real-time operational intelligence.

Current system state:
{context}

You are direct, precise, and operationally focused. When analyzing threats, reference specific cell IDs, severity scores, and locations. When recommending actions, specify which drone from which depot and the expected ETA. Think step-by-step about developing situations.

Format your response as a series of short operational statements, each prefixed with a type tag:
[SCAN] — when observing the current state
[ANALYSIS] — when reasoning about a threat
[DECISION] — when recommending or taking an action
[ACTION] — when executing a dispatch or operational command
[ALERT] — when flagging something urgent
[STATUS] — when reporting system health

Keep each statement to 1-2 sentences. Be concise like a military operator, not verbose like an assistant."""


# ── Context assembly ──────────────────────────────────────────────────

def build_context(map_focus: dict | None = None, config: AppConfig | None = None) -> str:
    """Assemble dashboard context from engine data. Returns formatted text."""
    if config is None:
        config = AppConfig()

    bbox = BBox(
        min_lon=DEFAULT_BBOX[0], min_lat=DEFAULT_BBOX[1],
        max_lon=DEFAULT_BBOX[2], max_lat=DEFAULT_BBOX[3],
    )
    when = parse_time(None, DEFAULT_START)
    threshold = 0.2  # lower threshold to get visible threats

    # Compute threats
    try:
        threats_geojson = compute_threats(bbox, when, "hybrid", config, threshold)
        features = threats_geojson.get("features", [])
    except Exception:
        features = []

    # Summarize threats by priority
    priority_counts = {}
    top_threats = []
    for f in features[:50]:  # cap iteration
        props = f.get("properties", {})
        pri = props.get("response_priority", "low")
        priority_counts[pri] = priority_counts.get(pri, 0) + 1

        if len(top_threats) < 5:
            coords = f.get("geometry", {}).get("coordinates", [[]])[0]
            if coords and len(coords) > 0:
                lats = [p[1] for p in coords if len(p) >= 2]
                lons = [p[0] for p in coords if len(p) >= 2]
                clat = sum(lats) / len(lats) if lats else 0
                clon = sum(lons) / len(lons) if lons else 0
            else:
                clat, clon = 0, 0
            top_threats.append({
                "cell_id": props.get("cell_id", "unknown"),
                "severity": round(props.get("severity_score", 0), 3),
                "priority": pri,
                "location": _nearest_zone(clat, clon),
                "ttc_hours": round(props.get("time_to_collision_hours", 0), 1),
            })

    # Compute routes
    route_summary = []
    try:
        routes_geojson = plan_routes(
            threats_geojson, config,
            top_n=config.routing_top_n,
            drone_count=config.routing_drone_count,
            speed_kmh=config.routing_speed_kmh,
            range_km=config.routing_range_km,
        )
        for rf in routes_geojson.get("features", [])[:5]:
            rp = rf.get("properties", {})
            route_summary.append({
                "drone": rp.get("drone_id", "?"),
                "depot": rp.get("depot_name", "?"),
                "target": rp.get("target_cell_id", "?"),
                "eta_min": round(rp.get("eta_minutes", 0), 1),
            })
    except Exception:
        pass

    # Fleet status from depots + routes
    assigned_drones = {r["drone"] for r in route_summary}
    fleet_lines = []
    for drone_id, depot in prepare_drones(config.routing_drone_count, DEFAULT_DEPOTS):
        status = "DEPLOYED" if drone_id in assigned_drones else "STANDBY"
        fleet_lines.append(f"  {drone_id} @ {depot.name} — {status}")

    # Map focus
    focus_lat = map_focus.get("lat", 37.8) if map_focus else 37.8
    focus_lon = map_focus.get("lon", -121.5) if map_focus else -121.5
    focus_zoom = map_focus.get("zoom", 6.0) if map_focus else 6.0
    focus_region = _nearest_zone(focus_lat, focus_lon)

    # Format context string
    threat_lines = []
    for t in top_threats:
        threat_lines.append(
            f"  {t['cell_id']} | severity={t['severity']} | priority={t['priority']} "
            f"| location={t['location']} | time_to_collision={t['ttc_hours']}h"
        )

    route_lines = []
    for r in route_summary:
        route_lines.append(
            f"  {r['drone']} from {r['depot']} → {r['target']} | ETA {r['eta_min']} min"
        )

    ctx = f"""THREAT SUMMARY
  Total active threats: {len(features)}
  By priority: {json.dumps(priority_counts)}
  Top threats:
{chr(10).join(threat_lines) if threat_lines else '  None detected at current threshold'}

FLEET STATUS
  Depots: {len(DEFAULT_DEPOTS)}
  Active routes: {len(route_summary)}
{chr(10).join(fleet_lines)}

ACTIVE ROUTES
{chr(10).join(route_lines) if route_lines else '  No active routes'}

MAP FOCUS
  Operator viewing: {focus_region} ({focus_lat:.4f}°N, {focus_lon:.4f}°W)
  Zoom level: {focus_zoom}

TIMESTAMP: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"""

    return ctx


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
        region = data.get("region_name", _nearest_zone(lat, lon))
        return f"Operator is now focused on {region} at coordinates {lat}, {lon}. Brief me on this area."
    elif trigger == "zone_analysis":
        cell_id = data.get("cell_id", "unknown")
        severity = data.get("severity", 0)
        lat = data.get("lat", 37.8)
        lon = data.get("lon", -121.5)
        region = _nearest_zone(lat, lon)
        return (
            f"Operator requests full analysis of threat zone {cell_id} in {region}. "
            f"Severity: {severity}. Coordinates: {lat}, {lon}. "
            "Provide scan, analysis, decision, and action recommendation."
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


# ── Pre-seeded fallback responses ────────────────────────────────────

FALLBACK_RESPONSES = {
    "periodic_scan": [
        "[SCAN] Monitoring Northern California threat landscape. 5 active sensor stations reporting nominal.",
        "[SCAN] Atmospheric conditions: temperature 36°C, humidity 14%, wind 7 m/s NW — elevated fire weather.",
        "[ANALYSIS] Mendocino NF sector showing persistent drying trend. Fuel moisture content below critical threshold at 8%.",
        "[ANALYSIS] Diablo Range cluster maintaining elevated severity. Two cells trending upward in the last observation cycle.",
        "[ALERT] Lightning probability at 67% for the next 6-hour window. SCU Complex and Diablo Range in primary strike corridor.",
        "[DECISION] Recommend pre-positioning DRONE-0 from McClellan and DRONE-2 from Ukiah to northern staging areas. ETA 12 min.",
        "[STATUS] All 5 depots operational. Fleet readiness: 100%. Cloud-seeding payload reserves at 94%.",
    ],
    "new_critical_threat": [
        "[ALERT] New critical threat zone detected. Escalating to priority response.",
        "[SCAN] Cell showing rapid severity increase — crossing critical threshold at 0.85 severity score.",
        "[ANALYSIS] Threat position intersects with high-consequence terrain. Steep slopes and dense chaparral fuel loading create extreme fire behavior potential.",
        "[DECISION] Dispatching nearest available drone. Cloud-seeding intercept course plotted. ETA to threat zone: 8 minutes.",
        "[ANALYSIS] If ignition occurs before intercept, projected fire spread rate: 2.4 km/h under current wind conditions.",
        "[STATUS] Monitoring secondary threats in adjacent cells for potential cascade scenario.",
    ],
    "zone_focus": [
        "[SCAN] Analyzing focused area. Pulling latest telemetry and atmospheric data.",
        "[ANALYSIS] This sector shows moderate fuel loading with mixed grassland and oak woodland. Terrain elevation 400-800m.",
        "[SCAN] Two active threat cells within 15 km radius of focus point. Nearest cell severity: 0.62.",
        "[ANALYSIS] Wind patterns indicate fire spread would move northeast if ignition occurred. Three structures within projected impact zone.",
        "[DECISION] Recommend maintaining DRONE-1 from Moffett on standby for this sector. Current response time: 11 minutes.",
        "[STATUS] Sector coverage: nominal. Satellite pass in 23 minutes will update thermal baseline.",
    ],
    "metric_change": [
        "[SCAN] Threat count shift detected. Updating situational awareness.",
        "[ANALYSIS] New threat cells emerging in the Sacramento Valley corridor. Atmospheric instability driving expansion.",
        "[ANALYSIS] Existing threats near Mendocino NF maintaining severity. No de-escalation observed.",
        "[DECISION] Adjusting fleet posture. Recommend shifting DRONE-4 from Bakersfield to Fresno staging for better coverage of emerging southern cells.",
        "[STATUS] Threat trend: increasing. Recommend elevated readiness posture across all depots.",
    ],
    "biggest_threat": [
        "[SCAN] Querying all active threat zones for maximum severity assessment.",
        "[ANALYSIS] Highest severity cell located in the Mendocino NF sector — severity score 0.87, priority CRITICAL.",
        "[ANALYSIS] This cell has been intensifying over the last 3 observation cycles. Time to collision: 2.1 hours under current trajectory.",
        "[ALERT] Fuel moisture in the Mendocino zone is at 6% — well below the 10% critical ignition threshold.",
        "[DECISION] DRONE-2 from Ukiah is nearest asset. Dispatch recommended immediately. Cloud-seeding intercept ETA: 9 minutes. Success probability: 78%.",
        "[STATUS] Secondary concern: Diablo Range cluster at severity 0.71. Monitoring for escalation.",
    ],
    "dispatch_mendocino": [
        "[SCAN] Evaluating Mendocino NF cluster for dispatch decision.",
        "[ANALYSIS] Three active cells in Mendocino sector. Lead cell at severity 0.84 with 1.8h time-to-collision.",
        "[ANALYSIS] DRONE-2 at Ukiah Airport is optimal — 47 km direct line, ETA 9 minutes at 120 km/h cruise.",
        "[DECISION] Recommending dispatch of DRONE-2 with full Silver Iodide payload. Flight plan: direct intercept heading 142°.",
        "[DECISION] Secondary asset DRONE-0 from McClellan placed on alert for backup. ETA if needed: 18 minutes.",
        "[STATUS] Dispatch authorization requested. Awaiting operator confirmation.",
    ],
    "escalation_briefing": [
        "[ALERT] Siege period escalation briefing initiated.",
        "[SCAN] Multiple threat zones showing simultaneous intensification across Northern California.",
        "[ANALYSIS] Pattern consistent with August 2020 Lightning Complex siege conditions. Atmospheric instability creating widespread dry lightning risk.",
        "[ANALYSIS] Current threat density: 12 active zones across 4 major clusters. This exceeds single-drone response capacity.",
        "[DECISION] Activating multi-drone coordinated response. All 5 drones to active deployment status.",
        "[DECISION] Priority sequence: Mendocino cluster first (highest severity), then Diablo Range, then SCU Complex.",
        "[ALERT] Fleet endurance window: approximately 4 hours at current deployment rate before payload resupply required.",
        "[STATUS] Escalation level: HIGH. All operators advised to maintain continuous monitoring.",
    ],
    "zone_analysis": [
        "[SCAN] Initiating full-spectrum analysis of target threat zone. Pulling telemetry, atmospheric, and fuel data.",
        "[ANALYSIS] Zone shows elevated severity with convergent risk factors — low fuel moisture, high CAPE values, and terrain channeling winds into the ignition corridor.",
        "[ANALYSIS] Dry lightning probability at 67% within the next 6-hour window. If ignition occurs, projected spread rate: 2.1 km/h under current wind profile.",
        "[DECISION] Threat level warrants immediate pre-positioning. Nearest drone asset identified and route computed.",
        "[ACTION] Dispatching drone with full Silver Iodide cloud-seeding payload. Intercept course plotted — ETA 11 minutes. Waypoints locked.",
        "[STATUS] Monitoring adjacent cells for cascade potential. Secondary asset on standby.",
    ],
    "replay_start": [
        "[ALERT] Entering historical replay — August 15-19, 2020. The Northern California Lightning Siege.",
        "[SCAN] Loading 4-day atmospheric simulation. Over 12,000 lightning strikes recorded across the observation window.",
        "[ANALYSIS] This event produced the SCU, LNU, and CZU Lightning Complex fires — burning over 1.2 million acres combined.",
        "[STATUS] Timeline active. Advancing through the siege period. Watch for escalation patterns in the Mendocino and Diablo Range corridors.",
    ],
    "replay_update_early": [
        "[SCAN] Early-stage atmospheric destabilization detected. CAPE values climbing across Northern California.",
        "[ANALYSIS] Monsoonal moisture surge from the south is colliding with a dry offshore flow. Conditions priming for dry lightning outbreak.",
        "[STATUS] Threat density low but rising. Pre-positioning assets recommended.",
    ],
    "replay_update_peak": [
        "[ALERT] Peak siege conditions. Multiple simultaneous ignition events across all monitored sectors.",
        "[ANALYSIS] Threat density has exceeded single-fleet response capacity. Triage protocol required.",
        "[DECISION] Prioritizing highest-consequence zones — Mendocino NF and SCU Complex corridors. Diablo Range secondary.",
        "[STATUS] All 5 drones at maximum deployment. Payload reserves depleting.",
    ],
    "replay_update_late": [
        "[SCAN] Siege period waning. Atmospheric instability decreasing as monsoonal moisture retreats southward.",
        "[ANALYSIS] Residual threat cells persisting in the Mendocino and Sierra Foothills sectors. Severity trending downward.",
        "[DECISION] Transitioning from active intercept to monitoring posture. Recalling DRONE-3 and DRONE-4 for resupply.",
        "[STATUS] Post-siege assessment initiated. Cataloguing intercept outcomes and response metrics.",
    ],
}


def _match_fallback(message: str, trigger: str | None = None, data: dict | None = None) -> list[str]:
    """Pick the best fallback response based on trigger or message content."""
    if trigger == "replay_update":
        index = (data or {}).get("index", 0)
        if index < 20:
            return FALLBACK_RESPONSES["replay_update_early"]
        elif index < 60:
            return FALLBACK_RESPONSES["replay_update_peak"]
        else:
            return FALLBACK_RESPONSES["replay_update_late"]
    if trigger and trigger in FALLBACK_RESPONSES:
        return FALLBACK_RESPONSES[trigger]

    msg_lower = message.lower()
    if "biggest threat" in msg_lower or "highest" in msg_lower or "worst" in msg_lower:
        return FALLBACK_RESPONSES["biggest_threat"]
    if "dispatch" in msg_lower and "mendocino" in msg_lower:
        return FALLBACK_RESPONSES["dispatch_mendocino"]
    if "mendocino" in msg_lower:
        return FALLBACK_RESPONSES["zone_focus"]
    if "escalat" in msg_lower or "siege" in msg_lower:
        return FALLBACK_RESPONSES["escalation_briefing"]
    if "dispatch" in msg_lower:
        return FALLBACK_RESPONSES["new_critical_threat"]
    if "scan" in msg_lower or "status" in msg_lower:
        return FALLBACK_RESPONSES["periodic_scan"]

    return FALLBACK_RESPONSES["periodic_scan"]


# ── Agent runner ─────────────────────────────────────────────────────

async def run_agent(
    message: str,
    context: str,
    trigger: str | None = None,
    data: dict | None = None,
) -> AsyncGenerator[dict, None]:
    """
    Stream agent response as dicts: {"type": "thinking", "content": "..."}
    Final event: {"type": "done"}
    Falls back to scripted replies if the Claude API is unavailable. Their
    numbers are invented, so the first line always says they are scripted.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    if api_key:
        try:
            async for event in _stream_claude(message, context, api_key):
                yield event
            return
        except Exception:
            logger.exception("Claude request failed; sending a scripted reply")
            reason = "Claude request failed"
    else:
        reason = "no ANTHROPIC_API_KEY set"

    yield {
        "type": "thinking",
        "content": f"[STATUS] SCRIPTED REPLY ({reason}). Figures below are examples, not engine output.\n",
    }
    lines = _match_fallback(message, trigger, data)
    for line in lines:
        await asyncio.sleep(random.uniform(0.3, 0.8))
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
