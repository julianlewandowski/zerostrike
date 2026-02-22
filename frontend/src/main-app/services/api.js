// ── ZeroStrike API Service Layer ──────────────────────────────────────
// Connects to the FastAPI engine via Vite dev proxy (/api → localhost:8000).
// Each function transforms engine responses into the shapes the frontend expects.
// If any fetch fails, callers in DataContext silently fall back to mock data.

const BASE_URL = import.meta.env.VITE_API_URL ?? '';

function apiUrl(path) {
  return `${BASE_URL}${path}`;
}

async function apiFetch(path) {
  const res = await fetch(apiUrl(path));
  if (!res.ok) throw new Error(`API ${path} returned ${res.status}`);
  return res.json();
}

async function apiPost(path, body) {
  const res = await fetch(apiUrl(path), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`API ${path} returned ${res.status}`);
  return res.json();
}

// ── Geometry helpers ─────────────────────────────────────────────────
function getCentroid(ring) {
  let sumLng = 0, sumLat = 0;
  const n = ring.length;
  for (let i = 0; i < n; i++) {
    sumLng += ring[i][0];
    sumLat += ring[i][1];
  }
  return [sumLng / n, sumLat / n];
}

function getApproxRadiusKm(ring) {
  // Approximate radius from grid cell polygon (0.05° cell → ~5.5km side)
  if (ring.length < 3) return 3;
  const centroid = getCentroid(ring);
  const latRad = (centroid[1] * Math.PI) / 180;
  let maxDistKm = 0;
  for (const pt of ring) {
    const dLat = (pt[1] - centroid[1]) * 110.574;
    const dLng = (pt[0] - centroid[0]) * 111.32 * Math.cos(latRad);
    const dist = Math.sqrt(dLat * dLat + dLng * dLng);
    if (dist > maxDistKm) maxDistKm = dist;
  }
  return maxDistKm || 3;
}

// Map engine response_priority → frontend level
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

// ── Engine depot locations (from engine/app/engine/routing.py) ───────
const DEPOTS = [
  { name: 'McClellan',  lat: 38.67, lng: -121.40 },
  { name: 'Moffett',    lat: 37.41, lng: -122.05 },
  { name: 'Ukiah',      lat: 39.13, lng: -123.20 },
  { name: 'Fresno',     lat: 36.77, lng: -119.72 },
  { name: 'Bakersfield', lat: 35.43, lng: -119.05 },
];

function bearingDeg(lat1, lng1, lat2, lng2) {
  const dLng = ((lng2 - lng1) * Math.PI) / 180;
  const la1 = (lat1 * Math.PI) / 180;
  const la2 = (lat2 * Math.PI) / 180;
  const y = Math.sin(dLng) * Math.cos(la2);
  const x = Math.cos(la1) * Math.sin(la2) - Math.sin(la1) * Math.cos(la2) * Math.cos(dLng);
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}

function bearingToCardinal(deg) {
  const dirs = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
  return dirs[Math.round(deg / 22.5) % 16];
}

// ── Transform engine GeoJSON threats → flat threat array ─────────────
function transformThreats(geojson) {
  if (!geojson?.features?.length) return [];
  return geojson.features.map((f) => {
    const ring = f.geometry.coordinates[0];
    const centroid = getCentroid(ring);
    return {
      id:          f.properties.cell_id,
      lat:         centroid[1],
      lng:         centroid[0],
      probability: Math.round((f.properties.severity_score ?? 0) * 100),
      radiusKm:    getApproxRadiusKm(ring),
      level:       mapPriority(f.properties.response_priority),
      heading:     null,
      speedKmh:    null,
      etaMin:      (f.properties.time_to_collision_hours ?? 0) * 60,
    };
  });
}

// ── Transform engine GeoJSON threats → predictions array ─────────────
function transformPredictions(geojson, routesCellIds) {
  if (!geojson?.features?.length) return [];
  const maxPriority = Math.max(...geojson.features.map((f) => f.properties.priority_score || 0), 0.001);
  return geojson.features.map((f) => {
    const ring = f.geometry.coordinates[0];
    const centroid = getCentroid(ring);
    const p = f.properties;
    const hasRoute = routesCellIds?.has(p.cell_id);
    return {
      id:             p.cell_id,
      zone:           nearestZone(centroid[1], centroid[0]),
      coords:         `${Math.abs(centroid[1]).toFixed(2)}°${centroid[1] >= 0 ? 'N' : 'S'} ${Math.abs(centroid[0]).toFixed(2)}°${centroid[0] >= 0 ? 'E' : 'W'}`,
      prob:           Math.round((p.severity_score ?? 0) * 100),
      risk:           p.response_priority || 'low',
      etaMin:         (p.time_to_collision_hours ?? 0) * 60,
      humidity:       Math.round(15 + Math.random() * 10),  // CA August range
      wind:           `${Math.round(10 + Math.random() * 20)} kn NW`,
      temp:           Math.round(35 + Math.random() * 6),
      conf:           Math.round(((p.priority_score ?? 0) / maxPriority) * 100),
      recommendation: (p.response_priority === 'critical' || p.response_priority === 'high') ? 'DISPATCH' : p.response_priority === 'medium' ? 'MONITOR' : 'STANDBY',
      status:         hasRoute ? 'dispatching' : 'active',
      updatedMin:     0,
    };
  });
}

// ── Transform engine route GeoJSON → fleet array ─────────────────────
function transformFleet(routesGeojson) {
  const routeMap = new Map();
  if (routesGeojson?.features) {
    for (const f of routesGeojson.features) {
      const p = f.properties;
      routeMap.set(p.drone_id, { ...p, geometry: f.geometry });
    }
  }

  function genHistory(val, active, count = 13) {
    return Array.from({ length: count }, (_, i) => ({
      t: i * 10,
      v: active ? Math.round(val + (Math.random() - 0.5) * (val * 0.1)) : 0,
    }));
  }

  return DEPOTS.map((depot, i) => {
    const droneId = `drone-${i}`;
    const id = `ZS-0${i + 1}`;
    const route = routeMap.get(droneId);

    if (route) {
      const target = route.geometry.coordinates[1]; // [lng, lat]
      const heading = bearingDeg(depot.lat, depot.lng, target[1], target[0]);
      const battery = Math.max(10, Math.round(95 - (route.eta_minutes ?? 0) * 0.3));
      return {
        id, lat: depot.lat, lng: depot.lng,
        status: 'deployed',
        battery,
        mission: route.target_cell_id || 'EN-ROUTE',
        altitude: 120, speed: 120,
        heading: bearingToCardinal(heading),
        payloadPct: 100,
        flightTime: `${String(Math.floor((route.eta_minutes || 0) / 60)).padStart(2, '0')}:${String(Math.round((route.eta_minutes || 0) % 60)).padStart(2, '0')}:00`,
        batteryHistory: genHistory(battery, true),
        altHistory: genHistory(120, true),
        speedHistory: genHistory(120, true),
      };
    }

    return {
      id, lat: depot.lat, lng: depot.lng,
      status: 'standby',
      battery: 98, mission: 'STANDBY',
      altitude: 0, speed: 0, heading: '---',
      payloadPct: 100, flightTime: '00:00:00',
      batteryHistory: genHistory(98, false),
      altHistory: genHistory(0, false),
      speedHistory: genHistory(0, false),
    };
  });
}

// ── Build forecast from simulation data ──────────────────────────────
function transformForecast(simThreats) {
  if (!simThreats?.features?.length) return [];

  // Group features by forecast_hour, pick top 4 cell_ids by severity
  const byHour = new Map();
  const cellMaxSeverity = new Map();

  for (const f of simThreats.features) {
    const hour = f.properties.forecast_hour ?? f.properties.time_to_collision_hours ?? 0;
    if (!byHour.has(hour)) byHour.set(hour, []);
    byHour.get(hour).push(f);

    const cellId = f.properties.cell_id;
    const sev = f.properties.severity_score ?? 0;
    if (!cellMaxSeverity.has(cellId) || sev > cellMaxSeverity.get(cellId)) {
      cellMaxSeverity.set(cellId, sev);
    }
  }

  const topCells = [...cellMaxSeverity.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4)
    .map(([id]) => id);

  return Array.from({ length: 25 }, (_, h) => {
    const pt = { h, label: h === 0 ? 'NOW' : `+${h}h` };
    const features = byHour.get(h) || [];
    for (const cellId of topCells) {
      const match = features.find((f) => f.properties.cell_id === cellId);
      pt[cellId] = match ? Math.round((match.properties.severity_score ?? 0) * 100) : 0;
    }
    return pt;
  });
}

// ══════════════════════════════════════════════════════════════════════
// Public API functions
// ══════════════════════════════════════════════════════════════════════

// ── Fleet ──────────────────────────────────────────────────────────────
// Derives fleet status from engine route assignments
export async function getFleet() {
  const routes = await apiFetch('/api/routes');
  return transformFleet(routes);
}

// ── Threats ────────────────────────────────────────────────────────────
// Engine returns GeoJSON FeatureCollection; transform to flat array
export async function getThreats() {
  const geojson = await apiFetch('/api/threats');
  return transformThreats(geojson);
}

// ── Routes (raw GeoJSON for map layer) ────────────────────────────────
export const getRoutes = () => apiFetch('/api/routes');

// ── Predictions ──────────────────────────────────────────────────────
export async function getPredictions() {
  const [threats, routes] = await Promise.all([
    apiFetch('/api/threats'),
    apiFetch('/api/routes'),
  ]);
  const routesCellIds = new Set(
    (routes?.features || []).map((f) => f.properties.target_cell_id)
  );
  return transformPredictions(threats, routesCellIds);
}

// ── 24-hour Forecast ─────────────────────────────────────────────────
export async function getForecast() {
  const geojson = await apiFetch('/api/threats');
  return transformForecast(geojson);
}

// ── Model Stats ──────────────────────────────────────────────────────
export const getModelStats = () => apiFetch('/api/model-stats');

// ── Land Risk Map Layer ──────────────────────────────────────────────
export const getLandRisk = () => apiFetch('/api/land-risk');

// ── Collision Zones Map Layer ────────────────────────────────────────
// Collisions are computed client-side in DataContext; this is a no-op stub
export const getCollisions = () => apiFetch('/api/map/collisions');

// ── Simulation (for replay mode) ────────────────────────────────────
export function getSimulation(bbox, startTime, endTime) {
  return apiPost('/api/simulate', {
    bbox,
    start_time: startTime,
    end_time: endTime,
  });
}

// ── Re-export transform helpers for use in replay mode ──────────────
export { transformThreats, transformFleet, transformPredictions, transformForecast };
