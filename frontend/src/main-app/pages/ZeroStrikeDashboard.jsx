import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import Map, { Source, Layer, Marker } from 'react-map-gl/mapbox';
import 'mapbox-gl/dist/mapbox-gl.css';
import '../styles/zerostrike.css';
import { useData } from '../context/DataContext';
import { circleRing } from '../data/mapData';
import TimelineScrubber from '../components/replay/TimelineScrubber';
import SplitCounter from '../components/replay/SplitCounter';

const TOKEN = import.meta.env.VITE_MAPBOX_TOKEN;

/* ── Map init view ───────────────────────────────────────────────────── */
const INIT_VIEW = { longitude: -121.5, latitude: 37.8, zoom: 6, pitch: 0, bearing: 0 };

/* ── Radar overlay (RainViewer) ───────────────────────────────────────── */
const RADAR_API = 'https://api.rainviewer.com/public/weather-maps.json';
const RADAR_TILE_SIZE = 256;
const RADAR_MAX_ZOOM = 7;
const RADAR_COLOR_SCHEME = 2;
const RADAR_SMOOTHING = 1;
const RADAR_SNOW = 1;
const RADAR_REFRESH_MS = 10 * 60 * 1000;

const TERRAIN_DEM_SOURCE = 'terrain-dem';
const TERRAIN_EXAGGERATION = 1.1;
const DRY_LIGHTNING_ALERT = 0.6;

/* ── Demo locations (hardcoded California) ────────────────────────────── */
const DEMO_LOCATIONS = [
  { name: 'Mendocino National Forest', lat: 39.50, lon: -122.90, zoom: 9 },
  { name: 'SCU / Diablo Range',        lat: 37.40, lon: -121.50, zoom: 9 },
  { name: 'Santa Cruz Mountains',       lat: 37.10, lon: -122.10, zoom: 10 },
  { name: 'Sacramento Valley',          lat: 38.60, lon: -121.50, zoom: 9 },
  { name: 'Bay Area / Moffett Field',   lat: 37.41, lon: -122.05, zoom: 10 },
];

/* ── Depot positions (from api.js / routing.py) ───────────────────────── */
const DEPOTS = [
  { name: 'McClellan',   lat: 38.67, lng: -121.40 },
  { name: 'Moffett',     lat: 37.41, lng: -122.05 },
  { name: 'Ukiah',       lat: 39.13, lng: -123.20 },
  { name: 'Fresno',      lat: 36.77, lng: -119.72 },
  { name: 'Bakersfield', lat: 35.43, lng: -119.05 },
];

/* ── Tag colors & icons for agent response parsing ────────────────────── */
const TAG_CONFIG = {
  SCAN:     { color: '#94a3b8', icon: 'radar',          weight: 400 },
  ANALYSIS: { color: '#60a5fa', icon: 'analytics',      weight: 400 },
  DECISION: { color: '#f97316', icon: 'gps_fixed',      weight: 600 },
  ACTION:   { color: '#22c55e', icon: 'flight_takeoff', weight: 600 },
  ALERT:    { color: '#ef4444', icon: 'warning',        weight: 700 },
  STATUS:   { color: '#64748b', icon: 'info',           weight: 400 },
};
const TAG_COLORS = Object.fromEntries(Object.entries(TAG_CONFIG).map(([k, v]) => [k, v.color]));

/* ── Stream SSE from engine agent endpoints ──────────────────────────── */
async function streamFromEngine(endpoint, body, { onText, onDone, onError }) {
  try {
    const res = await fetch(`/api${endpoint}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { const j = await res.json(); msg = j.error?.message || msg; } catch {}
      onError(msg);
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        const raw = line.slice(6).trim();
        if (!raw) continue;
        try {
          const evt = JSON.parse(raw);
          if (evt.type === 'thinking' && evt.content) onText(evt.content);
          else if (evt.type === 'done') { onDone(); return; }
        } catch {}
      }
    }
    onDone();
  } catch (err) {
    onError(err.message || 'Network error');
  }
}

/* ── Parse agent text into tagged system messages ────────────────────── */
function parseAgentLines(text) {
  return text.split('\n').filter(Boolean).map((line) => {
    const match = line.match(/^\[(\w+)\]\s*(.*)/);
    if (match) {
      const tag = match[1];
      return { tag, text: match[2], color: TAG_COLORS[tag] || '#94a3b8' };
    }
    return { tag: null, text: line, color: '#c8cdd6' };
  });
}

/* ── Utilities ───────────────────────────────────────────────────────── */
const nowStr  = () => new Date().toTimeString().slice(0, 8);
let   _uid    = 0;
const nextId  = (pfx = 'msg') => `${pfx}-${++_uid}-${Date.now()}`;

/* ── Haversine distance (km) ─────────────────────────────────────────── */
function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) * Math.sin(dLon / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function nearestDepot(lat, lon) {
  let best = DEPOTS[0], bestDist = Infinity;
  for (const d of DEPOTS) {
    const dist = haversineKm(lat, lon, d.lat, d.lng);
    if (dist < bestDist) { bestDist = dist; best = d; }
  }
  return { ...best, distKm: bestDist };
}

/* ── Initial chat state ──────────────────────────────────────────────── */
const INITIAL_CHAT = [
  { id: nextId('s'), type: 'system', time: nowStr(), msg: 'Initializing threat analysis agent...', color: '#22d3ee' },
];

/* ── AgentMessage component ──────────────────────────────────────────── */
function AgentMessage({ msg }) {
  const [thinkingOpen, setThinkingOpen] = useState(false);

  if (msg.type === 'system') {
    const tagMatch = msg.msg?.match(/^\[(\w+)\]/);
    const tagKey = tagMatch ? tagMatch[1] : null;
    const cfg = tagKey ? TAG_CONFIG[tagKey] : null;
    return (
      <div className="zs-feed-entry" style={{
        padding: '5px 10px', borderLeft: `2px solid ${msg.color}55`,
        transition: 'background 0.12s',
      }}>
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 6 }}>
          {cfg && (
            <span className="material-icons-outlined" style={{ fontSize: 11, color: cfg.color, marginTop: 1, flexShrink: 0 }}>{cfg.icon}</span>
          )}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 9, color: 'rgba(200,205,214,0.55)', lineHeight: 1.4, fontWeight: cfg?.weight || 400 }}>{msg.msg}</div>
          </div>
          <span style={{ fontSize: 7, color: 'rgba(200,205,214,0.18)', flexShrink: 0, fontFamily: 'JetBrains Mono, monospace', marginTop: 1 }}>{msg.time}</span>
        </div>
      </div>
    );
  }

  if (msg.type === 'user') {
    return (
      <div style={{ padding: '6px 10px 6px 24px', display: 'flex', justifyContent: 'flex-end' }}>
        <div style={{
          background: 'rgba(249,115,22,0.1)',
          border: '1px solid rgba(249,115,22,0.28)',
          padding: '5px 8px', fontSize: 10,
          color: '#c8cdd6', letterSpacing: '0.03em', lineHeight: 1.45,
          maxWidth: '90%', position: 'relative',
        }}>
          <div style={{ position: 'absolute', top: -1, right: -1, width: 5, height: 5, borderTop: '1.5px solid #f97316', borderRight: '1.5px solid #f97316' }} />
          {msg.content}
        </div>
      </div>
    );
  }

  if (msg.type === 'assistant') {
    const hasThinking = msg.thinking?.length > 0;
    const isActive    = msg.status === 'thinking' || msg.status === 'streaming';

    return (
      <div style={{ padding: '7px 10px' }}>
        {(hasThinking || msg.status === 'thinking') && (
          <div style={{ marginBottom: 5, border: '1px solid rgba(96,165,250,0.18)', background: 'rgba(96,165,250,0.04)' }}>
            <button
              onClick={() => setThinkingOpen(o => !o)}
              style={{
                width: '100%', display: 'flex', alignItems: 'center', gap: 5,
                padding: '3px 7px', background: 'none', border: 'none',
                color: 'rgba(96,165,250,0.75)', fontSize: 8,
                letterSpacing: '0.1em', textAlign: 'left',
              }}
            >
              {msg.status === 'thinking'
                ? <div className="zs-thinking-spinner" />
                : <span className="material-icons-outlined" style={{ fontSize: 10 }}>
                    {thinkingOpen ? 'expand_less' : 'expand_more'}
                  </span>
              }
              {msg.status === 'thinking'
                ? <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>REASONING<span className="zs-cursor-blink" style={{ color: '#60a5fa' }}>▌</span></span>
                : `REASONING · ${msg.thinking.length.toLocaleString()} chars`
              }
            </button>
            {thinkingOpen && hasThinking && (
              <div style={{
                padding: '4px 8px 6px', fontSize: 8, color: 'rgba(96,165,250,0.5)',
                letterSpacing: '0.015em', lineHeight: 1.65, maxHeight: 140, overflowY: 'auto',
                borderTop: '1px solid rgba(96,165,250,0.1)',
                fontFamily: 'JetBrains Mono, monospace', whiteSpace: 'pre-wrap', wordBreak: 'break-word',
              }}>
                {msg.thinking}
              </div>
            )}
          </div>
        )}
        {(msg.content || msg.status === 'streaming' || msg.status === 'done') && (
          <div style={{ fontSize: 10, color: '#c8cdd6', letterSpacing: '0.025em', lineHeight: 1.6, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
            {msg.content}
            {isActive && <span className="zs-cursor-blink">▌</span>}
          </div>
        )}
        {msg.status === 'error' && (
          <div style={{ fontSize: 9, color: '#ef4444', letterSpacing: '0.04em' }}>{msg.content}</div>
        )}
        {msg.status === 'done' && (
          <div style={{ fontSize: 7, color: 'rgba(200,205,214,0.2)', marginTop: 3, letterSpacing: '0.06em' }}>
            AGENT · {msg.time}{msg.thinking?.length ? ` · ${msg.thinking.length.toLocaleString()} reasoning chars` : ''}
          </div>
        )}
      </div>
    );
  }

  return null;
}

/* ── Square cursor ───────────────────────────────────────────────────── */
function SquareCursor() {
  const [pos, setPos] = useState({ x: -200, y: -200 });
  useEffect(() => {
    const move = (e) => setPos({ x: e.clientX, y: e.clientY });
    window.addEventListener('mousemove', move);
    return () => window.removeEventListener('mousemove', move);
  }, []);
  return (
    <div className="zs-cursor" style={{ left: pos.x, top: pos.y }}>
      <div className="zs-cursor-tl" /><div className="zs-cursor-tr" />
      <div className="zs-cursor-bl" /><div className="zs-cursor-br" />
      <div className="zs-cursor-h" /><div className="zs-cursor-v" />
      <div className="zs-cursor-dot" />
    </div>
  );
}

/* ── Live clock ──────────────────────────────────────────────────────── */
function LiveClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  const p = (n) => String(n).padStart(2, '0');
  return <>{p(now.getHours())}:{p(now.getMinutes())}:{p(now.getSeconds())}</>;
}

/* ── Live sparkline ──────────────────────────────────────────────────── */
function LiveSpark({ points, stroke }) {
  if (!points.length) return <svg width="44" height="14" viewBox="0 0 44 14" style={{ flexShrink: 0 }} />;
  const w = 44, h = 14, n = points.length;
  const pts = points.map((y, i) => `${(i / Math.max(1, n - 1)) * w},${h - Math.max(0, Math.min(h, y))}`).join(' ');
  return (
    <svg width="44" height="14" viewBox="0 0 44 14" style={{ flexShrink: 0 }}>
      <polyline points={pts} fill="none" stroke={stroke} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" opacity="0.95" />
    </svg>
  );
}

/* ── Key Metrics live ────────────────────────────────────────────────── */
const KEY_METRICS_CONFIG = [
  { label: 'ACTIVE THREATS',  baseVal: 12,  min: 9,  max: 15,  color: '#ef4444', unit: '',    fixed: false },
  { label: 'DRONES DEPLOYED', baseVal: 2,   min: 1,  max: 3,   color: '#22c55e', unit: '',    fixed: true  },
  { label: 'AREA MONITORED',  baseVal: 243, min: 238, max: 248, color: '#f97316', unit: ' ha', fixed: false },
  { label: 'AVG RESPONSE',    baseVal: 4.2, min: 3.6, max: 4.8, color: '#facc15', unit: ' m',  fixed: false },
];

function KeyMetricsLive({ deployedOverride }) {
  const [metrics, setMetrics] = useState(() =>
    KEY_METRICS_CONFIG.map(({ baseVal }) => ({
      val: baseVal,
      points: Array.from({ length: 18 }, (_, j) => 4 + Math.sin(j * 0.5) * 3 + Math.random() * 2),
    }))
  );
  useEffect(() => {
    const id = setInterval(() => {
      setMetrics((prev) =>
        prev.map((m, i) => {
          const cfg    = KEY_METRICS_CONFIG[i];
          const lastY  = m.points[m.points.length - 1] ?? 7;
          const newY   = Math.max(1.5, Math.min(12.5, lastY + (Math.random() - 0.5) * 1.8));
          const newVal = cfg.fixed ? cfg.baseVal : Math.max(cfg.min, Math.min(cfg.max, m.val + (Math.random() - 0.5) * (cfg.unit === ' m' ? 0.15 : cfg.unit === ' ha' ? 1.2 : 0.4)));
          return { val: newVal, points: [...m.points.slice(1), newY] };
        })
      );
    }, 1100);
    return () => clearInterval(id);
  }, []);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {KEY_METRICS_CONFIG.map((cfg, i) => {
        const m = metrics[i];
        let val = cfg.fixed ? cfg.baseVal : m.val;
        if (cfg.label === 'DRONES DEPLOYED' && deployedOverride != null) val = deployedOverride;
        const displayVal = cfg.unit === ' m' ? val.toFixed(1) : Math.round(val);
        return (
          <div key={cfg.label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span style={{ fontSize: 9, color: 'rgba(200,205,214,0.8)', letterSpacing: '0.08em' }}>{cfg.label}</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ fontSize: 11, fontWeight: 700, color: cfg.color }}>{displayVal}{cfg.unit}</span>
              <LiveSpark points={m.points} stroke={cfg.color} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* ── Live camera feed ────────────────────────────────────────────────── */
const videoStyle = { display: 'block', width: '100%', height: '100%', objectFit: 'cover' };

function LiveFeedCamera() {
  const videoLeftRef  = useRef(null);
  const videoRightRef = useRef(null);
  const [sources] = useState(() => {
    const footage = [
      '/drone%20rotating.MP4',
    ];
    if (footage.length <= 1) return [footage[0], footage[0]];
    const firstIndex = Math.floor(Math.random() * footage.length);
    let secondIndex = Math.floor(Math.random() * footage.length);
    if (secondIndex === firstIndex) secondIndex = (firstIndex + 1) % footage.length;
    return [footage[firstIndex], footage[secondIndex]];
  });

  useEffect(() => {
    [videoLeftRef.current, videoRightRef.current].forEach((el) => {
      if (!el) return;
      el.playbackRate = 0.9 + Math.random() * 0.2;
    });
  }, []);

  const randomizeStart = (el) => {
    if (!el || !Number.isFinite(el.duration) || el.duration <= 0) return;
    const maxStart = Math.max(0, el.duration - 2);
    el.currentTime = Math.random() * maxStart;
  };

  return (
    <>
      <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: '50%', overflow: 'hidden' }}>
        <video
          ref={videoLeftRef}
          src={sources[0]}
          autoPlay
          loop
          playsInline
          muted
          onLoadedMetadata={(e) => randomizeStart(e.currentTarget)}
          style={videoStyle}
        />
      </div>
      <div style={{ position: 'absolute', right: 0, top: 0, bottom: 0, width: '50%', overflow: 'hidden' }}>
        <video
          ref={videoRightRef}
          src={sources[1]}
          autoPlay
          loop
          playsInline
          muted
          onLoadedMetadata={(e) => randomizeStart(e.currentTarget)}
          style={videoStyle}
        />
      </div>
    </>
  );
}

/* ── Build GeoJSON helpers ───────────────────────────────────────────── */
function buildStormGeoJSON(storms) {
  if (!storms?.length) return { type: 'FeatureCollection', features: [] };
  return {
    type: 'FeatureCollection',
    features: storms.map((s) => ({
      type: 'Feature',
      properties: {
        cell_id: s.cell_id,
        dry_lightning_probability: s.dry_lightning_probability,
        cape_max: s.cape_max,
        speed_kmh: s.speed_kmh,
        bearing_deg: s.bearing_deg,
      },
      geometry: {
        type: 'Polygon',
        coordinates: [circleRing([s.center_lon, s.center_lat], s.radius_km, 48)],
      },
    })),
  };
}

function buildStormArrowsGeoJSON(storms) {
  if (!storms?.length) return { type: 'FeatureCollection', features: [] };
  return {
    type: 'FeatureCollection',
    features: storms.map((s) => {
      const bearRad = (s.bearing_deg * Math.PI) / 180;
      const arrowKm = Math.max(s.radius_km * 0.8, 8);
      const endLat = s.center_lat + (arrowKm / 110.574) * Math.cos(bearRad);
      const endLon = s.center_lon + (arrowKm / (111.32 * Math.cos(s.center_lat * Math.PI / 180))) * Math.sin(bearRad);
      return {
        type: 'Feature',
        properties: { cell_id: s.cell_id },
        geometry: { type: 'LineString', coordinates: [[s.center_lon, s.center_lat], [endLon, endLat]] },
      };
    }),
  };
}

function polygonCentroid(ring) {
  if (!ring?.length) return [0, 0];
  let sumLng = 0;
  let sumLat = 0;
  for (const pt of ring) {
    sumLng += pt[0];
    sumLat += pt[1];
  }
  return [sumLng / ring.length, sumLat / ring.length];
}

function pointInPolygon([x, y], ring) {
  if (!ring?.length) return false;
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1];
    const xj = ring[j][0], yj = ring[j][1];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

function buildLandRiskHeatGeoJSON(landRisk) {
  if (!landRisk?.features?.length) return { type: 'FeatureCollection', features: [] };
  const levelWeight = { critical: 0.95, moderate: 0.7, natural_fire_zone: 0.35 };
  return {
    type: 'FeatureCollection',
    features: landRisk.features
      .map((f) => {
        const ring = f?.geometry?.coordinates?.[0];
        if (!ring?.length) return null;
        const [lng, lat] = polygonCentroid(ring);
        const level = f?.properties?.level;
        const severity = typeof f?.properties?.severity === 'number'
          ? Math.max(0, Math.min(1, f.properties.severity))
          : (levelWeight[level] ?? 0.4);
        return {
          type: 'Feature',
          properties: { weight: severity },
          geometry: { type: 'Point', coordinates: [lng, lat] },
        };
      })
      .filter(Boolean),
  };
}

function buildStormCollisionGeoJSON(storms, landRisk) {
  if (!storms?.length || !landRisk?.features?.length) return { type: 'FeatureCollection', features: [] };
  const criticals = landRisk.features.filter((f) => f?.properties?.level === 'critical');
  if (!criticals.length) return { type: 'FeatureCollection', features: [] };
  const features = storms
    .filter((s) => (s?.dry_lightning_probability ?? 0) >= DRY_LIGHTNING_ALERT)
    .filter((s) =>
      criticals.some((f) => pointInPolygon([s.center_lon, s.center_lat], f.geometry.coordinates[0])),
    )
    .map((s) => ({
      type: 'Feature',
      properties: {
        cell_id: s.cell_id,
        dry_lightning_probability: s.dry_lightning_probability,
      },
      geometry: {
        type: 'Polygon',
        coordinates: [circleRing([s.center_lon, s.center_lat], s.radius_km * 1.05, 72)],
      },
    }));
  if (features.length > 0) return { type: 'FeatureCollection', features };

  // Demo fallback: highlight the highest-probability storm cell
  const top = storms
    .filter((s) => typeof s?.dry_lightning_probability === 'number')
    .sort((a, b) => b.dry_lightning_probability - a.dry_lightning_probability)[0];
  if (!top) return { type: 'FeatureCollection', features: [] };
  return {
    type: 'FeatureCollection',
    features: [{
      type: 'Feature',
      properties: {
        cell_id: top.cell_id,
        dry_lightning_probability: top.dry_lightning_probability,
      },
      geometry: {
        type: 'Polygon',
        coordinates: [circleRing([top.center_lon, top.center_lat], top.radius_km * 1.05, 72)],
      },
    }],
  };
}

function buildDepotGeoJSON() {
  return {
    type: 'FeatureCollection',
    features: DEPOTS.map((d) => ({
      type: 'Feature',
      properties: { name: d.name },
      geometry: { type: 'Point', coordinates: [d.lng, d.lat] },
    })),
  };
}

/* ── Threat info panel component ─────────────────────────────────────── */
function ThreatInfoPanel({ feature, onClose, onAnalyze }) {
  if (!feature) return null;
  const p = feature.properties || {};
  const severity = p.severity_score ?? 0;
  const sevPct = Math.round(severity * 100);
  const sevColor = severity >= 0.7 ? '#ef4444' : severity >= 0.4 ? '#f97316' : '#facc15';

  // Compute centroid from geometry
  const coords = feature.geometry?.coordinates?.[0] || [];
  let cLat = 0, cLon = 0;
  if (coords.length > 0) {
    for (const pt of coords) { cLon += pt[0]; cLat += pt[1]; }
    cLon /= coords.length; cLat /= coords.length;
  }
  const depot = nearestDepot(cLat, cLon);
  const etaMin = Math.round(depot.distKm / 2); // ~120 km/h cruise

  return (
    <div className="zs-info-panel">
      <div style={{ padding: '8px 10px', borderBottom: '1px solid rgba(249,115,22,0.15)', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ fontSize: 10, fontWeight: 700, color: '#f97316', letterSpacing: '0.1em' }}>
          <span className="material-icons-outlined" style={{ fontSize: 12, verticalAlign: -2, marginRight: 4 }}>warning</span>
          {p.cell_id || 'THREAT ZONE'}
        </div>
        <button onClick={onClose} style={{ background: 'none', border: 'none', color: 'rgba(200,205,214,0.4)', padding: 0 }}>
          <span className="material-icons-outlined" style={{ fontSize: 14 }}>close</span>
        </button>
      </div>
      <div style={{ padding: '8px 10px', display: 'flex', flexDirection: 'column', gap: 6 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9, color: 'rgba(200,205,214,0.6)' }}>
          <span>SEVERITY</span>
          <span style={{ color: sevColor, fontWeight: 700 }}>{sevPct}%</span>
        </div>
        <div style={{ height: 3, background: 'rgba(255,255,255,0.06)', position: 'relative' }}>
          <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: `${sevPct}%`, background: sevColor, transition: 'width 0.3s' }} />
        </div>
        {[
          ['COORDS', `${Math.abs(cLat).toFixed(3)}°N ${Math.abs(cLon).toFixed(3)}°W`],
          ['PRIORITY', p.response_priority || 'unknown'],
          ['TIME TO COLLISION', `${(p.time_to_collision_hours ?? 0).toFixed(1)}h`],
          ['NEAREST DRONE', `${depot.name} (${Math.round(depot.distKm)} km)`],
          ['DRONE ETA', `${etaMin} min`],
        ].map(([label, val]) => (
          <div key={label} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9 }}>
            <span style={{ color: 'rgba(200,205,214,0.4)', letterSpacing: '0.08em' }}>{label}</span>
            <span style={{ color: '#c8cdd6', fontWeight: 500 }}>{val}</span>
          </div>
        ))}
      </div>
      <div style={{ padding: '6px 10px 8px', borderTop: '1px solid rgba(249,115,22,0.12)' }}>
        <button
          onClick={() => onAnalyze({ ...p, lat: cLat, lon: cLon, depot })}
          style={{
            width: '100%', padding: '6px 0', background: 'rgba(249,115,22,0.12)',
            border: '1px solid rgba(249,115,22,0.35)', color: '#f97316',
            fontSize: 9, fontWeight: 700, letterSpacing: '0.12em',
            fontFamily: 'JetBrains Mono, monospace', transition: 'all 0.15s',
          }}
        >
          <span className="material-icons-outlined" style={{ fontSize: 12, verticalAlign: -2, marginRight: 4 }}>psychology</span>
          REQUEST ANALYSIS
        </button>
      </div>
    </div>
  );
}


/* ══════════════════════════════════════════════════════════════════════ */
/*  Main dashboard                                                        */
/* ══════════════════════════════════════════════════════════════════════ */
export default function ZeroStrikeDashboard() {
  /* ── Data context (for replay + map layers) ── */
  let dataCtx = null;
  try { dataCtx = useData(); } catch { /* outside DataProvider — no replay */ }

  const {
    replayMode = false, replayLoading = false, replayData = null,
    replayIndex = 0, replayPlaying = false, replaySpeed = 1,
    replayIntercepted = 0,
    toggleReplay, setReplayIndex, setReplayPlaying, setReplaySpeed,
    threats: ctxThreats = [],
    landRisk: ctxLandRisk = null,
    routes: ctxRoutes = null,
    collisions: ctxCollisions = null,
  } = dataCtx || {};

  /* ── Map state ── */
  const [viewState, setViewState]         = useState(INIT_VIEW);
  const [mapLoaded, setMapLoaded]         = useState(false);
  const [drawMode, setDrawMode]           = useState(false);
  const [rectCurrent, setRectCurrent]     = useState(null);
  const [searchQuery, setSearchQuery]     = useState('');
  const [searchFocused, setSearchFocused] = useState(false);
  const [searchTransitioning, setSearchTransitioning] = useState(false);
  const mapInstanceRef = useRef(null);
  const rectStart      = useRef(null);

  /* ── Radar overlay state ── */
  const [radarEnabled, setRadarEnabled] = useState(true);
  const [radarFrame, setRadarFrame] = useState(null); // { tileUrl, time }
  const [radarError, setRadarError] = useState(null);

  /* ── Storm cells state ── */
  const [stormCells, setStormCells] = useState([]);

  /* ── Threat info panel ── */
  const [selectedThreat, setSelectedThreat] = useState(null);

  /* ── Drone route animation ── */
  const [droneRoutes, setDroneRoutes]     = useState([]); // { id, from, to, waypoints, progress, lineCoords }
  const [deployedCount, setDeployedCount] = useState(2);
  const droneAnimRef = useRef(null);

  /* ── Agent chat state ── */
  const [chatMessages, setChatMessages]   = useState(INITIAL_CHAT);
  const [agentInput, setAgentInput]       = useState('');
  const [isProcessing, setIsProcessing]   = useState(false);
  const feedRef       = useRef(null);
  const processingRef = useRef(false);
  const prevThreatCount = useRef(null);
  const mapMoveTimer = useRef(null);
  const initialLoadDone = useRef(false);

  /* ── Replay triggers tracking ── */
  const prevReplayMode = useRef(false);
  const lastReplayTriggerIdx = useRef(-1);

  /* ── Auto-scroll chat feed ── */
  useEffect(() => {
    if (feedRef.current) feedRef.current.scrollTop = feedRef.current.scrollHeight;
  }, [chatMessages]);

  /* ── Helper: stream an agent response into the chat feed ── */
  const streamAgent = useCallback(async (endpoint, body) => {
    if (processingRef.current) return;
    processingRef.current = true;
    setIsProcessing(true);

    let accText = '';

    await new Promise((resolve) => {
      streamFromEngine(endpoint, body, {
        onText: (chunk) => {
          accText += chunk;
          const lines = parseAgentLines(accText);
          const msgs = lines.map((ln) => ({
            id: nextId('s'),
            type: 'system',
            time: nowStr(),
            msg: ln.tag ? `[${ln.tag}] ${ln.text}` : ln.text,
            color: ln.color,
          }));
          setChatMessages((prev) => {
            const base = prev.filter((m) => !m._agentBatch);
            return [...base, ...msgs.map((m) => ({ ...m, _agentBatch: true }))];
          });
        },
        onDone: () => {
          setChatMessages((prev) => prev.map((m) => {
            if (m._agentBatch) {
              const { _agentBatch, ...rest } = m;
              return rest;
            }
            return m;
          }));
          resolve();
        },
        onError: (err) => {
          setChatMessages((prev) => [...prev, {
            id: nextId('s'), type: 'system', time: nowStr(),
            msg: `Agent error: ${err}`, color: '#ef4444',
          }]);
          resolve();
        },
      });
    });

    processingRef.current = false;
    setIsProcessing(false);
  }, []);

  /* ── Trigger: periodic scan on page load ── */
  useEffect(() => {
    const timer = setTimeout(() => {
      streamAgent('/agent/trigger', { trigger: 'periodic_scan' }).then(() => {
        initialLoadDone.current = true;
      });
    }, 1500);
    return () => clearTimeout(timer);
  }, [streamAgent]);

  /* ── Trigger: zone focus on map movement (2s debounce) ── */
  useEffect(() => {
    if (!initialLoadDone.current) return;
    if (mapMoveTimer.current) clearTimeout(mapMoveTimer.current);
    mapMoveTimer.current = setTimeout(() => {
      if (processingRef.current) return;
      streamAgent('/agent/trigger', {
        trigger: 'zone_focus',
        data: {
          lat: viewState.latitude,
          lon: viewState.longitude,
          map_focus: { lat: viewState.latitude, lon: viewState.longitude, zoom: viewState.zoom },
        },
      });
    }, 2000);
    return () => { if (mapMoveTimer.current) clearTimeout(mapMoveTimer.current); };
  }, [viewState.latitude, viewState.longitude, streamAgent]);

  /* ── Trigger: threat count change ── */
  useEffect(() => {
    const count = ctxThreats?.length ?? 0;
    if (prevThreatCount.current !== null && prevThreatCount.current !== count) {
      streamAgent('/agent/trigger', {
        trigger: 'metric_change',
        data: { old: prevThreatCount.current, new: count },
      });
    }
    prevThreatCount.current = count;
  }, [ctxThreats?.length, streamAgent]);

  /* ── Trigger: replay start ── */
  useEffect(() => {
    if (replayMode && !prevReplayMode.current) {
      streamAgent('/agent/trigger', { trigger: 'replay_start' });
      lastReplayTriggerIdx.current = 0;
    }
    prevReplayMode.current = replayMode;
  }, [replayMode, streamAgent]);

  /* ── Trigger: replay update (every ~5 steps) ── */
  useEffect(() => {
    if (!replayMode || !replayData) return;
    if (replayIndex - lastReplayTriggerIdx.current >= 5 && !processingRef.current) {
      lastReplayTriggerIdx.current = replayIndex;
      const ts = replayData.timestamps[replayIndex] || '';
      streamAgent('/agent/trigger', {
        trigger: 'replay_update',
        data: { timestamp: ts, threat_count: ctxThreats?.length ?? 0, index: replayIndex },
      });
    }
  }, [replayIndex, replayMode, replayData, ctxThreats?.length, streamAgent]);

  /* ── Fetch radar tileset (RainViewer) ── */
  useEffect(() => {
    let cancelled = false;
    const fetchRadar = async () => {
      try {
        const res = await fetch(RADAR_API, { cache: 'no-store' });
        if (!res.ok) throw new Error(`Radar HTTP ${res.status}`);
        const data = await res.json();
        const host = data?.host;
        const past = data?.radar?.past;
        const nowcast = data?.radar?.nowcast;
        const frames = (Array.isArray(nowcast) && nowcast.length) ? nowcast : past;
        const latest = Array.isArray(frames) ? frames[frames.length - 1] : null;
        const path = typeof latest === 'string' ? latest : latest?.path;
        const time = typeof latest === 'object' ? latest?.time : null;
        if (!host || !path) throw new Error('Radar frame unavailable');
        const base = `${host}${path}`.replace(/\/$/, '');
        const tileUrl = `${base}/${RADAR_TILE_SIZE}/{z}/{x}/{y}/${RADAR_COLOR_SCHEME}/${RADAR_SMOOTHING}_${RADAR_SNOW}.png`;
        if (!cancelled) {
          setRadarFrame({ tileUrl, time });
          setRadarError(null);
        }
      } catch (err) {
        if (!cancelled) setRadarError(err.message || 'Radar unavailable');
      }
    };

    fetchRadar();
    const id = setInterval(fetchRadar, RADAR_REFRESH_MS);
    return () => { cancelled = true; clearInterval(id); };
  }, []);

  /* ── Fetch storm cells ── */
  useEffect(() => {
    async function fetchStorms() {
      try {
        const res = await fetch('/api/storms');
        if (res.ok) setStormCells(await res.json());
      } catch {}
    }
    fetchStorms();
    const id = setInterval(fetchStorms, 30000);
    return () => clearInterval(id);
  }, []);

  /* ── Send user message to agent ── */
  const sendMessage = async () => {
    const text = agentInput.trim();
    if (!text || processingRef.current) return;
    setAgentInput('');
    setChatMessages((prev) => [...prev, { id: nextId('u'), type: 'user', content: text, time: nowStr() }]);
    await streamAgent('/agent/chat', {
      message: text,
      map_focus: { lat: viewState.latitude, lon: viewState.longitude, zoom: viewState.zoom },
    });
  };

  /* ── Search: filter demo locations ── */
  const filteredLocations = searchQuery.trim()
    ? DEMO_LOCATIONS.filter((loc) => loc.name.toLowerCase().includes(searchQuery.toLowerCase()))
    : DEMO_LOCATIONS;

  const handleLocationSelect = (loc) => {
    setSearchQuery(loc.name);
    setSearchFocused(false);
    const map = mapInstanceRef.current;
    setSearchTransitioning(true);
    if (map) {
      map.flyTo({ center: [loc.lon, loc.lat], zoom: loc.zoom, duration: 2500 });
      map.once('moveend', () => {
        const c = map.getCenter();
        setViewState((p) => ({ ...p, longitude: c.lng, latitude: c.lat, zoom: map.getZoom() }));
        setTimeout(() => setSearchTransitioning(false), 400);
        // Fire agent zone_focus trigger after flyTo
        streamAgent('/agent/trigger', {
          trigger: 'zone_focus',
          data: { lat: loc.lat, lon: loc.lon, region_name: loc.name },
        });
      });
    } else {
      setViewState((p) => ({ ...p, longitude: loc.lon, latitude: loc.lat, zoom: loc.zoom }));
      setTimeout(() => setSearchTransitioning(false), 400);
    }
  };

  /* ── Map click: detect threat features ── */
  const handleMapClick = useCallback((e) => {
    const map = mapInstanceRef.current;
    if (!map) return;
    const features = map.queryRenderedFeatures(e.point, { layers: ['threat-fill'] });
    if (features.length > 0) {
      setSelectedThreat(features[0]);
    } else {
      setSelectedThreat(null);
    }
  }, []);

  /* ── Request Analysis + Drone Animation ── */
  const handleRequestAnalysis = useCallback(async (zoneData) => {
    setSelectedThreat(null);
    // Fire zone_analysis agent trigger
    await streamAgent('/agent/trigger', {
      trigger: 'zone_analysis',
      data: {
        cell_id: zoneData.cell_id,
        severity: zoneData.severity_score ?? 0,
        lat: zoneData.lat,
        lon: zoneData.lon,
      },
    });

    // Trigger drone animation from nearest depot
    const depot = zoneData.depot || nearestDepot(zoneData.lat, zoneData.lon);
    const routeId = `route-${Date.now()}`;
    const from = [depot.lng, depot.lat];
    const to = [zoneData.lon, zoneData.lat];

    // Generate waypoints (20%, 40%, 60%, 80%)
    const waypoints = [0.2, 0.4, 0.6, 0.8].map((t) => [
      from[0] + (to[0] - from[0]) * t,
      from[1] + (to[1] - from[1]) * t,
    ]);

    const newRoute = {
      id: routeId, from, to, waypoints,
      progress: 0, // 0 to 1
      dronePos: [...from],
      lineCoords: [from],
      arrived: false,
    };
    setDroneRoutes((prev) => [...prev, newRoute]);
    setDeployedCount((c) => c + 1);

    // Animate over ~4 seconds
    const startTime = performance.now();
    const duration = 4000;
    const fullLine = [from, ...waypoints, to];

    function animate(now) {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / duration);

      // Interpolate position along the line segments
      const totalDist = fullLine.length - 1;
      const segIdx = Math.min(Math.floor(t * totalDist), totalDist - 1);
      const segT = (t * totalDist) - segIdx;
      const p1 = fullLine[segIdx];
      const p2 = fullLine[segIdx + 1];
      const curPos = [
        p1[0] + (p2[0] - p1[0]) * segT,
        p1[1] + (p2[1] - p1[1]) * segT,
      ];

      // Build drawn line up to current position
      const drawnLine = [];
      for (let i = 0; i <= segIdx; i++) drawnLine.push(fullLine[i]);
      drawnLine.push(curPos);

      setDroneRoutes((prev) => prev.map((r) =>
        r.id === routeId ? { ...r, progress: t, dronePos: curPos, lineCoords: drawnLine, arrived: t >= 1 } : r
      ));

      if (t < 1) {
        droneAnimRef.current = requestAnimationFrame(animate);
      }
    }
    droneAnimRef.current = requestAnimationFrame(animate);
  }, [streamAgent]);

  // Cleanup animation frame
  useEffect(() => () => { if (droneAnimRef.current) cancelAnimationFrame(droneAnimRef.current); }, []);

  /* ── Build GeoJSON from context data for map layers ── */
  const threatGeoJSON = ctxLandRisk; // land risk is the GeoJSON FeatureCollection already
  // Get raw threats GeoJSON from context (threats are flat array, we need GeoJSON from /api/threats)
  // We'll build threat polygons from the flat threats array using circleRing
  const threatPolygonsGeoJSON = {
    type: 'FeatureCollection',
    features: (ctxThreats || []).map((t) => ({
      type: 'Feature',
      properties: {
        cell_id: t.id,
        severity_score: (t.probability ?? 0) / 100,
        response_priority: t.level,
        time_to_collision_hours: (t.etaMin ?? 0) / 60,
        level: t.level,
      },
      geometry: {
        type: 'Polygon',
        coordinates: [circleRing([t.lng, t.lat], t.radiusKm || 5)],
      },
    })),
  };

  const landRiskHeatGeoJSON = useMemo(() => buildLandRiskHeatGeoJSON(ctxLandRisk), [ctxLandRisk]);
  const stormGeoJSON = buildStormGeoJSON(stormCells);
  const stormArrowsGeoJSON = buildStormArrowsGeoJSON(stormCells);
  const stormCollisionGeoJSON = useMemo(
    () => buildStormCollisionGeoJSON(stormCells, ctxLandRisk),
    [stormCells, ctxLandRisk],
  );
  const depotGeoJSON = buildDepotGeoJSON();

  const radarTileUrl = radarFrame?.tileUrl || null;
  const radarTimestamp = radarFrame?.time ? new Date(radarFrame.time * 1000) : null;
  const radarTimestampLabel = radarTimestamp
    ? `${radarTimestamp.toISOString().replace('T', ' ').slice(0, 16)}Z`
    : '—';
  const stormFillOpacity = (radarEnabled && radarTileUrl) ? 0.08 : 0.2;
  const stormLineOpacity = (radarEnabled && radarTileUrl) ? 0.45 : 0.7;
  const stormArrowOpacity = (radarEnabled && radarTileUrl) ? 0.4 : 0.6;

  // Drone route lines GeoJSON (animated)
  const droneRouteLinesGeoJSON = {
    type: 'FeatureCollection',
    features: droneRoutes.map((r) => ({
      type: 'Feature',
      properties: { id: r.id, arrived: r.arrived },
      geometry: { type: 'LineString', coordinates: r.lineCoords },
    })),
  };

  // Drone route waypoints GeoJSON
  const droneWaypointsGeoJSON = {
    type: 'FeatureCollection',
    features: droneRoutes.flatMap((r) =>
      r.waypoints.map((wp, i) => ({
        type: 'Feature',
        properties: { label: `W${i + 1}` },
        geometry: { type: 'Point', coordinates: wp },
      }))
    ),
  };

  /* ══════════════════════════════════════════════════════════════════ */
  /*  Render                                                            */
  /* ══════════════════════════════════════════════════════════════════ */
  return (
    <div className="zs-shell">
      <SquareCursor />

      {/* ── Full-screen Mapbox with data layers ── */}
      <div style={{ position: 'fixed', inset: 0, zIndex: 0 }}>
        <Map
          {...viewState}
          onMove={(e) => setViewState(e.viewState)}
          onLoad={(evt) => { mapInstanceRef.current = evt.target; setMapLoaded(true); }}
          onClick={handleMapClick}
          mapboxAccessToken={TOKEN}
          mapStyle="mapbox://styles/mapbox/satellite-streets-v12"
          terrain={{ source: TERRAIN_DEM_SOURCE, exaggeration: TERRAIN_EXAGGERATION }}
          style={{ width: '100%', height: '100%' }}
          attributionControl={false}
          interactiveLayerIds={['threat-fill']}
        >
          {mapLoaded && (
            <>
              {/* ── Terrain Hillshade + Contours ── */}
              <Source
                id={TERRAIN_DEM_SOURCE}
                type="raster-dem"
                url="mapbox://mapbox.terrain-rgb"
                tileSize={512}
                maxzoom={14}
              />
              <Layer id="terrain-hillshade" type="hillshade" source={TERRAIN_DEM_SOURCE} paint={{
                'hillshade-exaggeration': 0.5,
                'hillshade-highlight-color': 'rgba(255,255,255,0.35)',
                'hillshade-shadow-color': 'rgba(5,10,20,0.6)',
              }} />
              <Source id="terrain-contours" type="vector" url="mapbox://mapbox.mapbox-terrain-v2" />
              <Layer
                id="terrain-contour-lines"
                type="line"
                source="terrain-contours"
                source-layer="contour"
                paint={{
                  'line-color': 'rgba(148,163,184,0.4)',
                  'line-width': ['interpolate', ['linear'], ['zoom'], 6, 0.25, 10, 0.6, 13, 1.0],
                  'line-opacity': 0.35,
                }}
              />

              {/* ── Radar Overlay (Realistic weather station look) ── */}
              {radarEnabled && radarTileUrl && (
                <Source
                  id="radar"
                  type="raster"
                  tiles={[radarTileUrl]}
                  tileSize={RADAR_TILE_SIZE}
                  maxzoom={RADAR_MAX_ZOOM}
                >
                  <Layer id="radar-layer" type="raster" paint={{
                    'raster-opacity': 0.55,
                    'raster-resampling': 'linear',
                    'raster-fade-duration': 200,
                  }} />
                </Source>
              )}

              {/* ── Land Risk Heatmap (terrain-based overlay) ── */}
              {landRiskHeatGeoJSON.features.length > 0 && (
                <Source id="land-risk-heat" type="geojson" data={landRiskHeatGeoJSON}>
                  <Layer id="land-risk-heatmap" type="heatmap" paint={{
                    'heatmap-weight': ['coalesce', ['get', 'weight'], 0.4],
                    'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 5, 0.6, 9, 1.2, 12, 1.6],
                    'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 5, 20, 9, 40, 12, 60],
                    'heatmap-opacity': 0.45,
                    'heatmap-color': [
                      'interpolate',
                      ['linear'],
                      ['heatmap-density'],
                      0, 'rgba(0,0,0,0)',
                      0.2, 'rgba(254,240,138,0.35)',
                      0.45, 'rgba(253,186,116,0.5)',
                      0.7, 'rgba(248,113,113,0.65)',
                      0.95, 'rgba(220,38,38,0.85)',
                    ],
                  }} />
                </Source>
              )}

              {/* ── Land Risk Layer ── */}
              {ctxLandRisk?.features?.length > 0 && (
                <Source id="land-risk" type="geojson" data={ctxLandRisk}>
                  <Layer id="land-risk-fill" type="fill" paint={{
                    'fill-color': ['match', ['get', 'level'],
                      'critical', 'rgba(239, 68, 68, 0.25)',
                      'moderate', 'rgba(249, 115, 22, 0.18)',
                      'rgba(250, 204, 21, 0.1)',
                    ],
                    'fill-opacity': 0.35,
                  }} />
                  <Layer id="land-risk-line" type="line" paint={{
                    'line-color': ['match', ['get', 'level'],
                      'critical', 'rgba(239, 68, 68, 0.5)',
                      'moderate', 'rgba(249, 115, 22, 0.35)',
                      'rgba(250, 204, 21, 0.2)',
                    ],
                    'line-width': 0.6,
                  }} />
                </Source>
              )}

              {/* ── Storm Cells Layer ── */}
              {stormGeoJSON.features.length > 0 && (
                <>
                  <Source id="storm-cells" type="geojson" data={stormGeoJSON}>
                    <Layer id="storm-fill" type="fill" paint={{
                      'fill-color': ['interpolate', ['linear'], ['get', 'dry_lightning_probability'],
                        0, '#64748b',
                        0.4, '#7c3aed',
                        0.8, '#dc2626',
                      ],
                      'fill-opacity': stormFillOpacity,
                    }} />
                    <Layer id="storm-line" type="line" paint={{
                      'line-color': ['interpolate', ['linear'], ['get', 'dry_lightning_probability'],
                        0, '#64748b',
                        0.4, '#7c3aed',
                        0.8, '#dc2626',
                      ],
                      'line-width': 1.5,
                      'line-opacity': stormLineOpacity,
                      'line-dasharray': [2, 2],
                    }} />
                  </Source>
                  <Source id="storm-arrows" type="geojson" data={stormArrowsGeoJSON}>
                    <Layer id="storm-arrow-line" type="line" paint={{
                      'line-color': '#a78bfa',
                      'line-width': 1.5,
                      'line-opacity': stormArrowOpacity,
                    }} />
                  </Source>
                </>
              )}

              {/* ── Storm × Terrain Collision Highlight ── */}
              {stormCollisionGeoJSON.features.length > 0 && (
                <Source id="storm-collisions" type="geojson" data={stormCollisionGeoJSON}>
                  <Layer id="storm-collision-fill" type="fill" paint={{
                    'fill-color': 'rgba(239, 68, 68, 0.18)',
                    'fill-opacity': 0.35,
                  }} />
                  <Layer id="storm-collision-glow" type="line" paint={{
                    'line-color': '#ff3b30',
                    'line-width': 6,
                    'line-opacity': 0.4,
                    'line-blur': 2,
                  }} />
                  <Layer id="storm-collision-line" type="line" paint={{
                    'line-color': '#ff3b30',
                    'line-width': 2,
                    'line-opacity': 0.9,
                  }} />
                </Source>
              )}

              {/* ── Threat Polygons Layer ── */}
              {threatPolygonsGeoJSON.features.length > 0 && (
                <Source id="threats" type="geojson" data={threatPolygonsGeoJSON}>
                  <Layer id="threat-fill" type="fill" paint={{
                    'fill-color': ['match', ['get', 'level'],
                      'critical', 'rgba(239, 68, 68, 0.35)',
                      'warning', 'rgba(249, 115, 22, 0.3)',
                      'rgba(250, 204, 21, 0.2)',
                    ],
                    'fill-opacity': 0.7,
                  }} />
                  <Layer id="threat-line" type="line" paint={{
                    'line-color': ['match', ['get', 'level'],
                      'critical', '#ef4444',
                      'warning', '#f97316',
                      '#facc15',
                    ],
                    'line-width': 2,
                    'line-opacity': 0.9,
                  }} />
                </Source>
              )}

              {/* ── Routes Layer ── */}
              {ctxRoutes?.features?.length > 0 && (
                <Source id="routes" type="geojson" data={ctxRoutes}>
                  <Layer id="route-line" type="line" paint={{
                    'line-color': '#facc15',
                    'line-width': 1.5,
                    'line-dasharray': [4, 3],
                    'line-opacity': 0.7,
                  }} />
                </Source>
              )}

              {/* ── Collision Zones Layer ── */}
              {ctxCollisions?.features?.length > 0 && (
                <Source id="collisions" type="geojson" data={ctxCollisions}>
                  <Layer id="collision-fill" type="fill" paint={{
                    'fill-color': 'rgba(239, 68, 68, 0.2)',
                    'fill-opacity': 0.35,
                  }} />
                  <Layer id="collision-glow" type="line" paint={{
                    'line-color': '#ff3b30',
                    'line-width': 6,
                    'line-opacity': 0.35,
                    'line-blur': 2,
                  }} />
                  <Layer id="collision-line" type="line" paint={{
                    'line-color': '#ff3b30',
                    'line-width': 2,
                    'line-opacity': 0.9,
                  }} />
                </Source>
              )}

              {/* ── Depot Points Layer ── */}
              <Source id="depots" type="geojson" data={depotGeoJSON}>
                <Layer id="depot-circle" type="circle" paint={{
                  'circle-radius': 5,
                  'circle-color': '#facc15',
                  'circle-stroke-width': 1.5,
                  'circle-stroke-color': 'rgba(0,0,0,0.6)',
                }} />
                <Layer id="depot-label" type="symbol" layout={{
                  'text-field': ['get', 'name'],
                  'text-size': 9,
                  'text-offset': [0, 1.5],
                  'text-anchor': 'top',
                  'text-font': ['DIN Pro Medium', 'Arial Unicode MS Regular'],
                }} paint={{
                  'text-color': '#facc15',
                  'text-halo-color': 'rgba(0,0,0,0.8)',
                  'text-halo-width': 1,
                }} />
              </Source>

              {/* ── Drone Route Animation Layers ── */}
              {droneRoutes.length > 0 && (
                <>
                  <Source id="drone-routes" type="geojson" data={droneRouteLinesGeoJSON}>
                    <Layer id="drone-route-line" type="line" paint={{
                      'line-color': '#22c55e',
                      'line-width': 2,
                      'line-opacity': 0.85,
                      'line-dasharray': [3, 2],
                    }} />
                  </Source>
                  <Source id="drone-waypoints" type="geojson" data={droneWaypointsGeoJSON}>
                    <Layer id="drone-wp-circle" type="circle" paint={{
                      'circle-radius': 4,
                      'circle-color': 'rgba(34,197,94,0.3)',
                      'circle-stroke-width': 1.5,
                      'circle-stroke-color': '#22c55e',
                    }} />
                  </Source>
                </>
              )}
            </>
          )}

          {/* ── Drone position markers (animated) ── */}
          {droneRoutes.map((r) => (
            <Marker key={r.id} longitude={r.dronePos[0]} latitude={r.dronePos[1]} anchor="center">
              <div style={{
                width: 16, height: 16, display: 'flex', alignItems: 'center', justifyContent: 'center',
                background: r.arrived ? 'rgba(34,197,94,0.9)' : 'rgba(34,197,94,0.7)',
                border: '1.5px solid #fff', borderRadius: '50%',
                animation: r.arrived ? 'zs-arrival-flash 0.5s ease-in-out 3' : undefined,
              }}>
                <span className="material-icons-outlined" style={{ fontSize: 10, color: '#fff' }}>flight</span>
              </div>
            </Marker>
          ))}
        </Map>
      </div>

      {/* ── Search transition squares ── */}
      {searchTransitioning && (
        <div className="zs-search-squares">
          {Array.from({ length: 120 }, (_, i) => <div key={i} className="zs-search-square" />)}
        </div>
      )}

      {/* ── UI layer ── */}
      <div className="zs-ui">

        {/* ── HEADER ── */}
        <header className="zs-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <div style={{ width: 30, height: 30, background: '#f97316', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                <span style={{ color: '#fff', fontSize: 10, fontWeight: 700, letterSpacing: '0.05em' }}>ZS</span>
              </div>
              <span style={{ fontSize: 13, fontWeight: 700, letterSpacing: '0.15em', textTransform: 'uppercase', color: '#fff' }}>ZeroStrike</span>
              <span style={{ fontSize: 8, fontWeight: 600, letterSpacing: '0.12em', padding: '2px 6px', background: 'rgba(249,115,22,0.12)', border: '1px solid rgba(249,115,22,0.3)', color: '#f97316' }}>
                MISSION CONTROL
              </span>
            </div>
            {/* ── Search with dropdown ── */}
            <div style={{ position: 'relative' }}>
              <span className="material-icons-outlined" style={{ position: 'absolute', left: 8, top: '50%', transform: 'translateY(-50%)', fontSize: 14, color: 'rgba(249,115,22,0.5)', zIndex: 2 }}>search</span>
              <input
                className="zs-search"
                placeholder="Search California zone…"
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onFocus={() => setSearchFocused(true)}
                onBlur={() => setTimeout(() => setSearchFocused(false), 200)}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') { setSearchQuery(''); setSearchFocused(false); }
                  if (e.key === 'Enter' && filteredLocations.length > 0) {
                    e.preventDefault();
                    handleLocationSelect(filteredLocations[0]);
                  }
                }}
              />
              {searchFocused && filteredLocations.length > 0 && (
                <div className="zs-search-dropdown">
                  {filteredLocations.map((loc) => (
                    <div
                      key={loc.name}
                      className="zs-search-dropdown-item"
                      onMouseDown={() => handleLocationSelect(loc)}
                    >
                      <span className="material-icons-outlined" style={{ fontSize: 12, color: '#f97316' }}>location_on</span>
                      <div>
                        <div>{loc.name}</div>
                        <div style={{ fontSize: 8, color: 'rgba(200,205,214,0.3)', marginTop: 1 }}>
                          {loc.lat.toFixed(2)}°N {Math.abs(loc.lon).toFixed(2)}°W
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 20, fontSize: 10, letterSpacing: '0.08em' }}>
            {[['air', '7 M/S NW'], ['layers', '243.4 HA'], ['wb_sunny', '36°C']].map(([icon, label]) => (
              <div key={icon} style={{ display: 'flex', alignItems: 'center', gap: 5, color: 'rgba(200,205,214,0.7)' }}>
                <span className="material-icons-outlined" style={{ fontSize: 14, color: 'rgba(249,115,22,0.7)' }}>{icon}</span>
                {label}
              </div>
            ))}
            <div style={{ display: 'flex', alignItems: 'center', gap: 5, color: '#f97316' }}>
              <span className="material-icons-outlined" style={{ fontSize: 14 }}>schedule</span>
              <LiveClock />
            </div>
            {toggleReplay && (
              <div style={{ display: 'flex', gap: 2, marginRight: 4 }}>
                <button
                  onClick={!replayMode ? undefined : toggleReplay}
                  style={{
                    background: !replayMode ? 'rgba(34,197,94,0.15)' : 'transparent',
                    border: `1px solid ${!replayMode ? 'rgba(34,197,94,0.4)' : 'rgba(200,205,214,0.15)'}`,
                    color: !replayMode ? '#22c55e' : 'rgba(200,205,214,0.35)',
                    fontSize: 8, padding: '3px 8px', letterSpacing: '0.1em',
                    cursor: replayMode ? 'pointer' : 'default', fontFamily: 'inherit',
                  }}
                >
                  LIVE
                </button>
                <button
                  onClick={replayLoading ? undefined : toggleReplay}
                  style={{
                    background: replayMode ? 'rgba(249,115,22,0.15)' : 'transparent',
                    border: `1px solid ${replayMode ? 'rgba(249,115,22,0.4)' : 'rgba(200,205,214,0.15)'}`,
                    color: replayMode ? '#f97316' : 'rgba(200,205,214,0.35)',
                    fontSize: 8, padding: '3px 8px', letterSpacing: '0.1em',
                    cursor: replayLoading ? 'wait' : 'pointer', fontFamily: 'inherit',
                  }}
                >
                  {replayLoading ? 'LOADING...' : 'REPLAY'}
                </button>
              </div>
            )}
            <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
              <div style={{ width: 6, height: 6, background: replayMode ? '#f97316' : '#22c55e', animation: 'zs-pulse 1.4s ease-in-out infinite' }} />
              <span style={{ fontSize: 9, color: replayMode ? '#f97316' : '#22c55e', letterSpacing: '0.12em' }}>{replayMode ? 'REPLAY' : 'ONLINE'}</span>
            </div>
          </div>
        </header>

        {/* ── INFO BAR ── */}
        <div className="zs-infobar">
          <div className="zs-infobar-inner">

            {/* 1 — Empty slot */}
            <div className="zs-col">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                <span className="material-icons-outlined" style={{ fontSize: 14, color: 'rgba(249,115,22,0.85)' }}>widgets</span>
                <span className="zs-section-label" style={{ color: 'rgba(249,115,22,0.85)' }}>Empty Slot</span>
                <span className="zs-badge zs-badge-empty" style={{ marginLeft: 'auto' }}>UNUSED</span>
              </div>
              <div style={{ flex: 1, height: 64, display: 'flex', alignItems: 'center', justifyContent: 'center', border: '1px dashed rgba(249,115,22,0.25)' }}>
                <span className="material-icons-outlined" style={{ fontSize: 20, color: 'rgba(249,115,22,0.5)' }}>add</span>
              </div>
            </div>

            <div className="zs-col-sep" />

            {/* 2 — Global view */}
            <div className="zs-col">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                <span className="material-icons-outlined" style={{ fontSize: 14, color: '#f97316' }}>public</span>
                <span className="zs-section-label" style={{ color: '#e2e8f0' }}>Global View</span>
                <span className="zs-badge zs-badge-live" style={{ marginLeft: 'auto' }}>LIVE</span>
              </div>
              <div style={{ height: 64, background: 'rgba(0,0,0,0.3)', border: '1px solid rgba(249,115,22,0.3)', overflow: 'hidden' }}>
                <svg viewBox="0 0 360 140" style={{ width: '100%', height: '100%' }} preserveAspectRatio="xMidYMid slice">
                  <line x1="0" y1="70" x2="360" y2="70" stroke="rgba(249,115,22,0.2)" strokeWidth="0.5" />
                  <line x1="180" y1="0" x2="180" y2="140" stroke="rgba(249,115,22,0.2)" strokeWidth="0.5" />
                  {['M40,30 L80,25 L100,35 L105,50 L95,60 L80,65 L65,60 L50,55 L40,45Z','M85,70 L95,68 L105,80 L100,100 L90,110 L80,105 L75,90 L80,75Z','M160,25 L180,22 L190,28 L185,40 L175,42 L165,38 L160,30Z','M165,50 L185,48 L195,55 L190,80 L180,95 L170,90 L160,75 L160,60Z','M200,20 L260,18 L280,30 L275,50 L260,55 L240,50 L220,45 L200,40 L195,30Z','M270,80 L295,78 L300,90 L290,100 L275,98 L268,90Z'].map((d, i) => (
                    <path key={i} d={d} fill="rgba(249,115,22,0.22)" stroke="rgba(249,115,22,0.7)" strokeWidth="0.8" />
                  ))}
                  <circle cx="75"  cy="45" r="2.5" fill="#f97316" /><circle cx="175" cy="35" r="2.5" fill="#f97316" />
                  <circle cx="250" cy="38" r="2"   fill="#22c55e" /><circle cx="285" cy="88" r="2"   fill="#22c55e" />
                </svg>
              </div>
            </div>

            <div className="zs-col-sep" />

            {/* 3 — Key metrics */}
            <div className="zs-col">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                <span className="material-icons-outlined" style={{ fontSize: 14, color: '#f97316' }}>analytics</span>
                <span className="zs-section-label" style={{ color: '#e2e8f0' }}>Key Metrics</span>
                <span style={{ marginLeft: 'auto', fontSize: 8, color: 'rgba(249,115,22,0.9)', letterSpacing: '0.1em' }}>REAL-TIME</span>
              </div>
              <KeyMetricsLive deployedOverride={deployedCount} />
            </div>

            <div className="zs-col-sep" />

            {/* 4 — CCTV */}
            <div className="zs-col">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                <span className="material-icons-outlined" style={{ fontSize: 14, color: '#f97316' }}>videocam</span>
                <span className="zs-section-label" style={{ color: '#e2e8f0' }}>Live Feed</span>
                <span className="zs-badge zs-badge-rec zs-pulse" style={{ marginLeft: 'auto' }}>● REC</span>
              </div>
              <div className="zs-cctv" style={{ height: 64, background: '#000', border: '1px solid rgba(249,115,22,0.35)', position: 'relative' }}>
                <LiveFeedCamera />
                <div style={{ position: 'absolute', left: '50%', top: 0, bottom: 0, width: 1, transform: 'translateX(-50%)', background: 'rgba(249,115,22,0.5)', zIndex: 10, pointerEvents: 'none' }} />
                <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none', backgroundImage: 'repeating-linear-gradient(0deg, transparent, transparent 2px, rgba(249,115,22,0.04) 2px, rgba(249,115,22,0.04) 4px)' }} />
                {[{ top:4, left:4, borderTop:'1.5px solid rgba(249,115,22,0.85)', borderLeft:'1.5px solid rgba(249,115,22,0.85)' },{ top:4, right:4, borderTop:'1.5px solid rgba(249,115,22,0.85)', borderRight:'1.5px solid rgba(249,115,22,0.85)' },{ bottom:4, left:4, borderBottom:'1.5px solid rgba(249,115,22,0.85)', borderLeft:'1.5px solid rgba(249,115,22,0.85)' },{ bottom:4, right:4, borderBottom:'1.5px solid rgba(249,115,22,0.85)', borderRight:'1.5px solid rgba(249,115,22,0.85)' }].map((s, i) => (
                  <div key={i} style={{ position: 'absolute', width: 8, height: 8, ...s }} />
                ))}
                <div style={{ position: 'absolute', bottom: 4, left: 6, fontSize: 7, color: 'rgba(249,115,22,0.75)', letterSpacing: '0.06em' }}><LiveClock /> — CAM-04</div>
                <div style={{ position: 'absolute', top: 4, right: 6, fontSize: 7, color: 'rgba(239,68,68,0.9)', letterSpacing: '0.1em' }}>REC</div>
              </div>
            </div>

          </div>

          {/* 5 — Drone panel */}
          <div className="zs-drone-col">
            <div className="zs-panel" style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
              <div style={{ position: 'absolute', inset: 0, opacity: 0.14, background: 'repeating-linear-gradient(-45deg, transparent, transparent 4px, rgba(249,115,22,0.8) 4px, rgba(249,115,22,0.8) 5px)' }} />
              <div style={{ position: 'relative', zIndex: 1, flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '6px 8px 4px' }}>
                <video src="/drone%20rotating.MP4" autoPlay loop muted playsInline
                  style={{ width: '100%', height: 70, objectFit: 'contain', filter: 'drop-shadow(0 4px 20px rgba(249,115,22,0.4)) brightness(1.3) contrast(1.1)', display: 'block' }} />
              </div>
              <div style={{ position: 'relative', zIndex: 1, display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 10px', background: 'rgba(0,0,0,0.5)', borderTop: '1px solid rgba(249,115,22,0.35)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                  <span className="material-icons-outlined" style={{ fontSize: 12, color: '#22c55e' }}>battery_charging_full</span>
                  <span style={{ fontSize: 10, fontWeight: 700, color: '#fff' }}>4364<span style={{ color: 'rgba(200,205,214,0.4)', fontWeight: 400 }}>/4666 mAh</span></span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                  <span className="material-icons-outlined" style={{ fontSize: 12, color: '#60a5fa' }}>thermostat</span>
                  <span style={{ fontSize: 10, fontWeight: 700, color: '#fff' }}>0<span style={{ color: 'rgba(200,205,214,0.4)', fontWeight: 400 }}>°C</span></span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* ── MAIN ROW ── */}
        <div className="zs-main">

          {/* Map pass-through */}
          <div className="zs-map-section" style={{ pointerEvents: drawMode ? 'auto' : 'none' }}>
            {drawMode && (
              <div
                style={{ position: 'absolute', inset: 0, zIndex: 15, cursor: 'crosshair' }}
                onMouseDown={(e) => { rectStart.current = { x: e.clientX, y: e.clientY }; setRectCurrent({ x: e.clientX, y: e.clientY }); }}
                onMouseMove={(e) => { if (rectStart.current) setRectCurrent({ x: e.clientX, y: e.clientY }); }}
                onMouseUp={() => {
                  const map = mapInstanceRef.current; const start = rectStart.current;
                  if (!map || !start || !rectCurrent) return;
                  const minX = Math.min(start.x, rectCurrent.x), maxX = Math.max(start.x, rectCurrent.x);
                  const minY = Math.min(start.y, rectCurrent.y), maxY = Math.max(start.y, rectCurrent.y);
                  if (maxX - minX < 8 || maxY - minY < 8) { rectStart.current = null; setRectCurrent(null); setDrawMode(false); return; }
                  map.fitBounds([map.unproject([minX, maxY]), map.unproject([maxX, minY])], { padding: 40, duration: 800 });
                  rectStart.current = null; setRectCurrent(null); setDrawMode(false);
                }}
                onMouseLeave={() => { if (rectStart.current) { rectStart.current = null; setRectCurrent(null); } }}
              >
                {rectStart.current && rectCurrent && (
                  <div style={{
                    position: 'fixed',
                    left: Math.min(rectStart.current.x, rectCurrent.x), top: Math.min(rectStart.current.y, rectCurrent.y),
                    width: Math.abs(rectCurrent.x - rectStart.current.x), height: Math.abs(rectCurrent.y - rectStart.current.y),
                    border: '2px solid rgba(249,115,22,0.9)', background: 'rgba(249,115,22,0.12)', pointerEvents: 'none',
                  }} />
                )}
              </div>
            )}
            <div className="zs-map-grid" />
            <div className="zs-map-vignette" />

            {/* Left toolbar */}
            <div className="zs-toolbar" style={{ pointerEvents: 'auto' }}>
              {['near_me', 'grid_view', 'map', 'eco'].map((icon, i) => (
                <button key={icon} className={`zs-tb-btn${i === 1 ? ' zs-active' : ''}`}>
                  <span className="material-icons-outlined" style={{ fontSize: 16 }}>{icon}</span>
                </button>
              ))}
              <div className="zs-tb-sep" />
              <button className="zs-tb-btn">
                <span className="material-icons-outlined" style={{ fontSize: 16 }}>settings</span>
              </button>
            </div>

            <div className="zs-map-label zs-map-label-top" style={{ pointerEvents: 'none' }}>
              <div style={{ width: 5, height: 5, background: '#22c55e', animation: 'zs-pulse 1.4s ease-in-out infinite' }} />
              Mission Map Active
            </div>

            <div className="zs-map-coord" style={{ position: 'absolute', bottom: 10, left: 58, zIndex: 20, pointerEvents: 'none', padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 3 }}>
              {[['LAT', viewState.latitude.toFixed(5) + '°'], ['LON', viewState.longitude.toFixed(5) + '°'], ['ZOOM', viewState.zoom.toFixed(1)]].map(([label, val]) => (
                <div key={label} style={{ display: 'flex', alignItems: 'baseline', gap: 10 }}>
                  <span style={{ fontSize: 8, color: 'rgba(249,115,22,0.55)', letterSpacing: '0.12em', minWidth: 32 }}>{label}</span>
                  <span style={{ fontSize: 10, fontWeight: 600, color: '#c8cdd6', letterSpacing: '0.04em' }}>{val}</span>
                </div>
              ))}
            </div>

            {/* Threat info panel */}
            {selectedThreat && (
              <ThreatInfoPanel
                feature={selectedThreat}
                onClose={() => setSelectedThreat(null)}
                onAnalyze={handleRequestAnalysis}
              />
            )}

            {/* Replay: Split Counter */}
            {replayMode && replayData && (
              <SplitCounter
                progress={replayData.timestamps.length > 1 ? replayIndex / (replayData.timestamps.length - 1) : 0}
                interceptedCount={replayIntercepted}
              />
            )}

            {/* Replay: Timeline Scrubber */}
            {replayMode && replayData && (
              <TimelineScrubber
                timestamps={replayData.timestamps}
                currentIndex={replayIndex}
                playing={replayPlaying}
                speed={replaySpeed}
                onSeek={setReplayIndex}
                onTogglePlay={() => setReplayPlaying((p) => !p)}
                onSetSpeed={setReplaySpeed}
              />
            )}

            {radarEnabled && (
              <div className="zs-radar-attrib">
                <span className="material-icons-outlined" style={{ fontSize: 12 }}>radar</span>
                <span>
                  {radarTileUrl ? 'RADAR LIVE' : (radarError ? 'RADAR OFFLINE' : 'RADAR LOADING')}
                </span>
                {radarTileUrl && <span>{radarTimestampLabel}</span>}
                <span style={{ opacity: 0.5 }}>|</span>
                <a href="https://www.rainviewer.com/" target="_blank" rel="noreferrer">RainViewer</a>
              </div>
            )}

            <div className="zs-map-label zs-map-label-bottom" style={{ pointerEvents: 'auto' }}>
              <button className="zs-label-btn" style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                <span className="material-icons-outlined" style={{ fontSize: 12 }}>open_with</span>PAN
              </button>
              <button className={`zs-label-btn${drawMode ? ' zs-active' : ''}`} style={{ display: 'flex', alignItems: 'center', gap: 4 }} onClick={() => setDrawMode((d) => !d)}>
                <span className="material-icons-outlined" style={{ fontSize: 12 }}>crop_free</span>{drawMode ? 'DRAW…' : 'ZOOM'}
              </button>
              <button className="zs-label-btn" style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                <span className="material-icons-outlined" style={{ fontSize: 12 }}>lock</span>LOCK
              </button>
              <button
                className={`zs-label-btn${radarEnabled ? ' zs-active' : ''}`}
                style={{ display: 'flex', alignItems: 'center', gap: 4 }}
                onClick={() => setRadarEnabled((v) => !v)}
                title={radarEnabled ? 'Disable radar overlay' : 'Enable radar overlay'}
              >
                <span className="material-icons-outlined" style={{ fontSize: 12 }}>radar</span>
                {radarEnabled ? 'RADAR' : 'RADAR OFF'}
              </button>
            </div>
          </div>

          {/* ══ AGENT ACTIVITY SIDEBAR ══════════════════════════════════ */}
          <div className="zs-sidebar">

            {/* Header */}
            <div className="zs-sidebar-head">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <div style={{ width: 20, height: 20, background: isProcessing ? 'rgba(96,165,250,0.15)' : 'rgba(249,115,22,0.15)', border: `1px solid ${isProcessing ? 'rgba(96,165,250,0.35)' : 'rgba(249,115,22,0.35)'}`, display: 'flex', alignItems: 'center', justifyContent: 'center', transition: 'all 0.3s' }}>
                  {isProcessing
                    ? <div className="zs-thinking-spinner" style={{ width: 11, height: 11 }} />
                    : <span className="material-icons-outlined" style={{ fontSize: 12, color: '#f97316' }}>psychology</span>
                  }
                </div>
                <div>
                  <div style={{ fontSize: 10, fontWeight: 700, letterSpacing: '0.14em', textTransform: 'uppercase', color: '#fff' }}>ZeroStrike Agent</div>
                  <div style={{ fontSize: 8, letterSpacing: '0.1em', marginTop: 1, color: isProcessing ? 'rgba(96,165,250,0.7)' : 'rgba(200,205,214,0.35)', transition: 'color 0.3s' }}>
                    {isProcessing ? 'THINKING...' : 'STANDBY · claude-sonnet-4-6'}
                  </div>
                </div>
                <span className={`zs-badge ${isProcessing ? 'zs-badge-thinking' : 'zs-badge-live'}`} style={{ marginLeft: 'auto' }}>
                  {isProcessing ? 'ACTIVE' : 'LIVE'}
                </span>
              </div>
            </div>

            {/* Chat feed */}
            <div className="zs-sidebar-feed" ref={feedRef} style={{ padding: '4px 0' }}>
              {chatMessages.map((msg) => <AgentMessage key={msg.id} msg={msg} />)}
            </div>

            {/* Command input */}
            <form
              className="zs-sidebar-input"
              onSubmit={(e) => { e.preventDefault(); sendMessage(); }}
            >
              <span className="material-icons-outlined" style={{ fontSize: 13, color: isProcessing ? 'rgba(96,165,250,0.4)' : 'rgba(249,115,22,0.4)', transition: 'color 0.3s' }}>terminal</span>
              <input
                style={{ flex: 1, background: 'transparent', border: 'none', outline: 'none', fontSize: 10, color: '#c8cdd6', fontFamily: 'JetBrains Mono, monospace', letterSpacing: '0.04em' }}
                placeholder={isProcessing ? 'Agent is processing…' : 'Send command to agent…'}
                value={agentInput}
                onChange={(e) => setAgentInput(e.target.value)}
              />
              <button
                type="submit"
                disabled={!agentInput.trim()}
                style={{ background: 'none', border: 'none', padding: 0, color: agentInput.trim() ? 'rgba(249,115,22,0.8)' : 'rgba(249,115,22,0.25)', transition: 'color 0.15s' }}
              >
                <span className="material-icons-outlined" style={{ fontSize: 14 }}>send</span>
              </button>
            </form>

          </div>
        </div>

        {/* ── FOOTER ── */}
        <footer className="zs-footer">
          <div style={{ display: 'flex', gap: 24 }}>
            <span style={{ display: 'flex', alignItems: 'center', gap: 6, color: '#22c55e' }}>
              <div style={{ width: 5, height: 5, background: '#22c55e', animation: 'zs-pulse 1.4s ease-in-out infinite' }} />
              System Link: Stable
            </span>
            <span style={{ color: 'rgba(200,205,214,0.35)' }}>GPS: 14 Satellites · RTK Fixed</span>
            <span style={{ color: 'rgba(200,205,214,0.35)' }}>Proj: Mercator · WGS84</span>
          </div>
          <div style={{ display: 'flex', gap: 24 }}>
            <span style={{ color: 'rgba(200,205,214,0.35)' }}>Telemetry: 100ms</span>
            <span style={{ color: '#f97316', fontWeight: 600 }}>Admin: MF-CONTROLLER-ALPHA</span>
          </div>
        </footer>

      </div>
    </div>
  );
}
