import { createContext, useContext, useState, useEffect, useRef, useCallback } from 'react';
import * as api from '../services/api';
import { transformThreats, transformFleet, transformPredictions, transformForecast } from '../services/api';
import { DRONES as MAP_DRONES, THREATS } from '../data/mapData';
import { DRONES_DETAIL } from '../data/droneData';
import { PREDICTIONS, FORECAST_24H, MODEL_STATS } from '../data/predictionData';
import { LAND_RISK } from '../data/landRiskData';
import { circleRing } from '../data/mapData';

// ── Point-in-polygon (ray-casting) ─────────────────────────────────────
function pointInPolygon([x, y], ring) {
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

// ── Collision detection ─────────────────────────────────────────────────
function computeCollisions(threats, landRisk) {
  if (!landRisk?.features?.length || !threats?.length) return null;

  const criticals = landRisk.features.filter(
    (f) => f.properties.level === 'critical',
  );

  const collisionFeatures = threats
    .filter((t) =>
      criticals.some((f) =>
        pointInPolygon([t.lng, t.lat], f.geometry.coordinates[0]),
      ),
    )
    .map((t) => ({
      type: 'Feature',
      properties: { threatId: t.id, severity: t.level },
      geometry: {
        type: 'Polygon',
        coordinates: [circleRing([t.lng, t.lat], t.radiusKm)],
      },
    }));

  return collisionFeatures.length
    ? { type: 'FeatureCollection', features: collisionFeatures }
    : null;
}

// ── Merge depot positions into DRONES_DETAIL ──────────────────────────
const INITIAL_FLEET = DRONES_DETAIL.map((d) => {
  const mapDrone = MAP_DRONES.find((m) => m.id === d.id);
  return mapDrone ? { ...d, lat: mapDrone.lat, lng: mapDrone.lng } : d;
});

const EMPTY_FC = { type: 'FeatureCollection', features: [] };

// ── Context ────────────────────────────────────────────────────────────
const DataContext = createContext(null);

export function useData() {
  const ctx = useContext(DataContext);
  if (!ctx) throw new Error('useData must be used within DataProvider');
  return ctx;
}

// ── Provider ────────────────────────────────────────────────────────────
export function DataProvider({ children }) {
  const [fleet,       setFleet]       = useState(INITIAL_FLEET);
  const [threats,     setThreats]     = useState(THREATS);
  const [predictions, setPredictions] = useState(PREDICTIONS);
  const [forecast,    setForecast]    = useState(FORECAST_24H);
  const [modelStats,  setModelStats]  = useState(MODEL_STATS);
  const [landRisk,    setLandRisk]    = useState(LAND_RISK);
  const [routes,      setRoutes]      = useState(EMPTY_FC);
  const [collisions,  setCollisions]  = useState(null);
  const [lastUpdated, setLastUpdated] = useState(new Date());
  const [isLive,      setIsLive]      = useState(false);

  // ── Replay state ─────────────────────────────────────────────────────
  const [replayMode,     setReplayMode]     = useState(false);
  const [replayLoading,  setReplayLoading]  = useState(false);
  const [replayData,     setReplayData]     = useState(null);   // { threats, routes, timestamps, buckets }
  const [replayIndex,    setReplayIndex]    = useState(0);
  const [replayPlaying,  setReplayPlaying]  = useState(false);
  const [replaySpeed,    setReplaySpeed]    = useState(1);
  const replayTimerRef = useRef(null);

  // Track latest threats & landRisk for collision computation
  const threatsRef  = useRef(threats);
  const landRiskRef = useRef(landRisk);
  threatsRef.current  = threats;
  landRiskRef.current = landRisk;

  // Recompute collisions whenever threats or landRisk change
  useEffect(() => {
    setCollisions(computeCollisions(threats, landRisk));
  }, [threats, landRisk]);

  // ── Helper: try a fetch, silently ignore failures ────────────────────
  const replayModeRef = useRef(replayMode);
  replayModeRef.current = replayMode;

  async function tryFetch(apiFn, setter) {
    if (replayModeRef.current) return; // skip polling in replay mode
    try {
      const data = await apiFn();
      setter(data);
      setIsLive(true);
      setLastUpdated(new Date());
    } catch {
      // Keep existing state (mock data or last live data)
    }
  }

  // ── Initial load + polling intervals ────────────────────────────────
  useEffect(() => {
    // Immediate load on mount
    tryFetch(api.getFleet,      setFleet);
    tryFetch(api.getThreats,    setThreats);
    tryFetch(api.getRoutes,     setRoutes);
    tryFetch(api.getPredictions, setPredictions);
    tryFetch(api.getForecast,   setForecast);
    tryFetch(api.getModelStats, setModelStats);
    tryFetch(api.getLandRisk,   setLandRisk);
    tryFetch(api.getCollisions, setCollisions);

    // Fleet: every 15 s
    const fleetTimer = setInterval(
      () => tryFetch(api.getFleet, setFleet),
      15_000,
    );

    // Threats + Routes: every 30 s
    const threatTimer = setInterval(() => {
      tryFetch(api.getThreats, setThreats);
      tryFetch(api.getRoutes,  setRoutes);
    }, 30_000);

    // Predictions + Forecast + ModelStats: every 60 s
    const predTimer = setInterval(() => {
      tryFetch(api.getPredictions, setPredictions);
      tryFetch(api.getForecast,   setForecast);
      tryFetch(api.getModelStats, setModelStats);
    }, 60_000);

    // Land risk + Collisions: every 5 minutes
    const mapTimer = setInterval(() => {
      tryFetch(api.getLandRisk,   setLandRisk);
      tryFetch(api.getCollisions, setCollisions);
    }, 5 * 60_000);

    return () => {
      clearInterval(fleetTimer);
      clearInterval(threatTimer);
      clearInterval(predTimer);
      clearInterval(mapTimer);
    };
  }, []);

  // ── Replay: process simulation data into timestep buckets ───────────
  function processSimData(simResult) {
    const threatsByTs = new Map();
    const routesByTs  = new Map();
    const tsSet       = new Set();

    for (const f of (simResult.threats?.features || [])) {
      const ts = f.properties?.timestamp || '';
      if (ts) tsSet.add(ts);
      if (!threatsByTs.has(ts)) threatsByTs.set(ts, []);
      threatsByTs.get(ts).push(f);
    }
    for (const f of (simResult.routes?.features || [])) {
      const ts = f.properties?.timestamp || '';
      if (ts) tsSet.add(ts);
      if (!routesByTs.has(ts)) routesByTs.set(ts, []);
      routesByTs.get(ts).push(f);
    }

    const timestamps = [...tsSet].sort();
    const buckets = timestamps.map((ts) => ({
      ts,
      threats: { type: 'FeatureCollection', features: threatsByTs.get(ts) || [] },
      routes:  { type: 'FeatureCollection', features: routesByTs.get(ts) || [] },
    }));

    return { timestamps, buckets };
  }

  // ── Replay: toggle on/off ───────────────────────────────────────────
  const toggleReplay = useCallback(async () => {
    if (replayMode) {
      // Exit replay → restore live mode
      setReplayMode(false);
      setReplayPlaying(false);
      setReplayData(null);
      setReplayIndex(0);
      return;
    }

    // Enter replay → fetch simulation
    setReplayLoading(true);
    try {
      const sim = await api.getSimulation(
        { min_lon: -124.5, min_lat: 36.0, max_lon: -118.0, max_lat: 39.5 },
        '2020-08-15T00:00:00Z',
        '2020-08-19T23:00:00Z',
      );
      const processed = processSimData(sim);
      setReplayData(processed);
      setReplayIndex(0);
      setReplayMode(true);
      setReplayPlaying(true);
    } catch (err) {
      console.error('Replay fetch failed:', err);
    } finally {
      setReplayLoading(false);
    }
  }, [replayMode]);

  // ── Replay: auto-advance playhead ───────────────────────────────────
  useEffect(() => {
    if (replayTimerRef.current) {
      clearInterval(replayTimerRef.current);
      replayTimerRef.current = null;
    }

    if (!replayMode || !replayPlaying || !replayData) return;

    const interval = Math.max(200, 1500 / replaySpeed);
    replayTimerRef.current = setInterval(() => {
      setReplayIndex((prev) => {
        const next = prev + 1;
        if (next >= replayData.timestamps.length) {
          setReplayPlaying(false);
          return prev;
        }
        return next;
      });
    }, interval);

    return () => {
      if (replayTimerRef.current) clearInterval(replayTimerRef.current);
    };
  }, [replayMode, replayPlaying, replaySpeed, replayData]);

  // ── Replay: update context data from current bucket ─────────────────
  useEffect(() => {
    if (!replayMode || !replayData) return;

    const bucket = replayData.buckets[replayIndex];
    if (!bucket) return;

    // Transform threat GeoJSON → flat array for map + tables
    const flatThreats = transformThreats(bucket.threats);
    setThreats(flatThreats);
    setRoutes(bucket.routes);

    // Derive fleet from routes
    setFleet(transformFleet(bucket.routes));

    // Derive predictions
    const routesCellIds = new Set(
      (bucket.routes?.features || []).map((f) => f.properties.target_cell_id)
    );
    setPredictions(transformPredictions(bucket.threats, routesCellIds));

    // Simple forecast from current threats
    setForecast(transformForecast(bucket.threats));
  }, [replayMode, replayData, replayIndex]);

  // ── Replay: compute intercepted count ───────────────────────────────
  let replayIntercepted = 0;
  if (replayMode && replayData) {
    // Count threats across all seen timesteps that have a matching route with ETA < collision time
    for (let i = 0; i <= replayIndex; i++) {
      const b = replayData.buckets[i];
      if (!b) continue;
      const routeCells = new Set(
        (b.routes?.features || []).map((f) => f.properties.target_cell_id)
      );
      for (const f of (b.threats?.features || [])) {
        const p = f.properties;
        if (routeCells.has(p.cell_id)) {
          replayIntercepted++;
        }
      }
    }
  }

  const value = {
    fleet,
    threats,
    predictions,
    forecast,
    modelStats,
    landRisk,
    routes,
    collisions,
    lastUpdated,
    isLive,
    // Replay
    replayMode,
    replayLoading,
    replayData,
    replayIndex,
    replayPlaying,
    replaySpeed,
    replayIntercepted,
    toggleReplay,
    setReplayIndex,
    setReplayPlaying,
    setReplaySpeed,
  };

  return <DataContext.Provider value={value}>{children}</DataContext.Provider>;
}
