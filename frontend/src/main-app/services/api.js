// ── ZeroStrike API Service Layer ──────────────────────────────────────
// Talks to the FastAPI engine (/api → localhost:8000 through the Vite proxy) and
// turns its GeoJSON into the shapes the pages use. Every value shown comes from
// the engine; nothing here fills in missing data.

const BASE_URL = import.meta.env.VITE_API_URL ?? '';

async function apiFetch(path, options) {
  const res = await fetch(`${BASE_URL}${path}`, options);
  if (!res.ok) throw new Error(`API ${path} returned ${res.status}`);
  return res.json();
}

const at = (path, time) => (time ? `${path}?time=${encodeURIComponent(time)}` : path);

export const getHealth     = () => apiFetch('/api/health');
export const getModelStats = () => apiFetch('/api/model-stats');
export const getThreats    = () => apiFetch('/api/threats');
export const getRoutes     = () => apiFetch('/api/routes');
export const getStorms     = () => apiFetch('/api/storms');
export const getLandRisk   = (time) => apiFetch(at('/api/land-risk', time));

// The whole August 15-19, 2020 replay (the engine's default window)
export const getSimulation = () => apiFetch('/api/simulate', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: '{}',
});

// ── Geometry helpers ─────────────────────────────────────────────────
function getCentroid(ring) {
  const corners = ring.slice(0, -1); // the last point repeats the first
  const sum = corners.reduce(([x, y], [lng, lat]) => [x + lng, y + lat], [0, 0]);
  return [sum[0] / corners.length, sum[1] / corners.length];
}

function getApproxRadiusKm(ring) {
  const [cLng, cLat] = getCentroid(ring);
  const kmPerLng = 111.32 * Math.cos((cLat * Math.PI) / 180);
  return Math.max(...ring.map(([lng, lat]) => Math.hypot((lat - cLat) * 110.574, (lng - cLng) * kmPerLng)));
}

// Map engine response_priority → map colour level
function mapPriority(priority) {
  if (priority === 'critical') return 'critical';
  if (priority === 'high')     return 'warning';
  return 'watch'; // medium, low
}

// ── Known California landmarks for zone names ────────────────────────
const LANDMARKS = [
  { name: 'Mendocino NF',      lat: 39.5,  lng: -122.9 },
  { name: 'SCU Complex',        lat: 37.5,  lng: -121.5 },
  { name: 'Diablo Range',       lat: 37.4,  lng: -121.5 },
  { name: 'Santa Cruz Mtns',    lat: 37.1,  lng: -122.1 },
  { name: 'LNU Complex',        lat: 38.8,  lng: -122.5 },
  { name: 'Sacramento Valley',  lat: 38.6,  lng: -121.5 },
  { name: 'Sierra Foothills',   lat: 38.4,  lng: -120.8 },
  { name: 'Central Valley',     lat: 37.3,  lng: -120.5 },
  { name: 'Yosemite West',      lat: 37.7,  lng: -119.8 },
  { name: 'Sequoia NF',         lat: 36.4,  lng: -118.8 },
  { name: 'Kern River',         lat: 35.6,  lng: -118.4 },
  { name: 'Tehachapi',          lat: 35.1,  lng: -118.5 },
];

function nearestZone(lat, lng) {
  let best = LANDMARKS[0], bestDist = Infinity;
  for (const lm of LANDMARKS) {
    const d = (lm.lat - lat) ** 2 + (lm.lng - lng) ** 2;
    if (d < bestDist) { bestDist = d; best = lm; }
  }
  return best.name;
}

// ── Drone depots, in the engine's order (engine/app/engine/routing.py) ─
export const DEPOTS = [
  { name: 'McClellan',   lat: 38.67, lng: -121.40 },
  { name: 'Moffett',     lat: 37.41, lng: -122.05 },
  { name: 'Ukiah',       lat: 39.13, lng: -123.20 },
  { name: 'Fresno',      lat: 36.77, lng: -119.72 },
  { name: 'Bakersfield', lat: 35.43, lng: -119.05 },
];

function bearingToCardinal(lat1, lng1, lat2, lng2) {
  const rad = Math.PI / 180;
  const dLng = (lng2 - lng1) * rad;
  const y = Math.sin(dLng) * Math.cos(lat2 * rad);
  const x = Math.cos(lat1 * rad) * Math.sin(lat2 * rad) - Math.sin(lat1 * rad) * Math.cos(lat2 * rad) * Math.cos(dLng);
  const deg = (Math.atan2(y, x) / rad + 360) % 360;
  const dirs = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
  return dirs[Math.round(deg / 22.5) % 16];
}

const assignedCells = (routes) => new Set(routes.features.map((f) => f.properties.target_cell_id));

// ── Threat GeoJSON → one flat record per threat ──────────────────────
const RECOMMENDATION = { critical: 'DISPATCH', high: 'DISPATCH', medium: 'MONITOR', low: 'STANDBY' };

export function transformThreats(threats, routes) {
  const assigned = assignedCells(routes);
  return threats.features.map(({ geometry, properties: p }) => {
    const ring = geometry.coordinates[0];
    const [lng, lat] = getCentroid(ring);
    return {
      id:             p.cell_id,
      lat,
      lng,
      zone:           nearestZone(lat, lng),
      coords:         `${lat.toFixed(2)}°N ${Math.abs(lng).toFixed(2)}°W`,
      severity:       Math.round(p.severity_score * 100),
      priority:       p.response_priority,
      priorityScore:  p.priority_score,
      level:          mapPriority(p.response_priority),
      radiusKm:       getApproxRadiusKm(ring),
      etaMin:         p.time_to_collision_hours * 60,
      dryLightning:   Math.round((p.dry_lightning_probability ?? 0) * 100),
      recommendation: RECOMMENDATION[p.response_priority],
      status:         assigned.has(p.cell_id) ? 'assigned' : 'active',
    };
  });
}

// ── Route GeoJSON → one record per drone ─────────────────────────────
export function transformFleet(routes) {
  const byDrone = new Map(routes.features.map((f) => [f.properties.drone_id, f]));

  return DEPOTS.map((depot, i) => {
    const engineId = `drone-${i + 1}`; // engine numbers drones from 1, in depot order
    const base = { id: engineId.toUpperCase(), depot: depot.name, lat: depot.lat, lng: depot.lng };
    const route = byDrone.get(engineId);
    if (!route) return { ...base, status: 'standby' };

    const [lng, lat] = route.geometry.coordinates[1];
    return {
      ...base,
      status:     'assigned',
      target:     route.properties.target_cell_id,
      zone:       nearestZone(lat, lng),
      distanceKm: Math.round(route.properties.distance_km),
      etaMin:     Math.round(route.properties.eta_minutes),
      heading:    bearingToCardinal(depot.lat, depot.lng, lat, lng),
    };
  });
}

// ── Simulation → one entry per replay step ───────────────────────────
export function splitSimulation(sim) {
  const atStep = (collection, ts) => ({
    type: 'FeatureCollection',
    features: collection.features.filter((f) => f.properties.timestamp === ts),
  });

  const reachable = new Set(); // cells a drone could reach before the storm, so far
  return sim.steps.map((step) => {
    const threats = atStep(sim.threats, step.timestamp);
    const routes  = atStep(sim.routes, step.timestamp);
    const hoursLeft = new Map(threats.features.map((f) => [f.properties.cell_id, f.properties.time_to_collision_hours]));
    for (const { properties: r } of routes.features) {
      if (r.eta_minutes / 60 < hoursLeft.get(r.target_cell_id)) reachable.add(r.target_cell_id);
    }
    return {
      time: step.timestamp,
      threats,
      routes,
      storms: step.storms,
      firesDetected: step.fires_detected,
      reachable: reachable.size,
    };
  });
}
