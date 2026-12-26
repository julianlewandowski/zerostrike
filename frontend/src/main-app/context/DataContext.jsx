import { createContext, useContext, useState, useEffect, useMemo, useRef, useCallback } from 'react';
import * as api from '../services/api';
import { splitSimulation, transformFleet, transformThreats } from '../services/api';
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

const EMPTY_FC = { type: 'FeatureCollection', features: [] };

// ── Context ────────────────────────────────────────────────────────────
const DataContext = createContext(null);

export function useData() {
  const ctx = useContext(DataContext);
  if (!ctx) throw new Error('useData must be used within DataProvider');
  return ctx;
}

// ── Provider ────────────────────────────────────────────────────────────
// Shows one moment of August 2020: the engine's default time, or the current
// replay step.
export function DataProvider({ children }) {
  const [threats,    setThreats]    = useState([]);
  const [fleet,      setFleet]      = useState([]);
  const [routes,     setRoutes]     = useState(EMPTY_FC);
  const [storms,     setStorms]     = useState([]);
  const [landRisk,   setLandRisk]   = useState(EMPTY_FC);
  const [modelStats, setModelStats] = useState(null);
  const [dataTime,   setDataTime]   = useState(null);
  const [isLive,     setIsLive]     = useState(false); // engine reachable

  const [replayLoading, setReplayLoading] = useState(false);
  const [replaySteps,   setReplaySteps]   = useState(null); // null outside replay
  const [replayIndex,   setReplayIndex]   = useState(0);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const [replaySpeed,   setReplaySpeed]   = useState(1);
  const landRiskCache = useRef(new Map());
  const replayMode = replaySteps !== null;

  const collisions = useMemo(() => computeCollisions(threats, landRisk), [threats, landRisk]);

  const show = useCallback((moment) => {
    setThreats(transformThreats(moment.threats, moment.routes));
    setFleet(transformFleet(moment.routes));
    setRoutes(moment.routes);
    setStorms(moment.storms);
    setDataTime(moment.time);
  }, []);

  // ── Engine status: check every 15 s ─────────────────────────────────
  useEffect(() => {
    let stopped = false;
    const check = () => api.getHealth().then(
      () => { if (!stopped) setIsLive(true); },
      () => { if (!stopped) setIsLive(false); }, // keep the last values the engine sent
    );
    check();
    const timer = setInterval(check, 15_000);
    return () => { stopped = true; clearInterval(timer); };
  }, []);

  // ── Default moment: load when the engine appears and when replay ends ─
  useEffect(() => {
    if (!isLive || replayMode) return undefined;
    let stale = false;
    Promise.all([
      api.getHealth(), api.getThreats(), api.getRoutes(), api.getStorms(), api.getLandRisk(), api.getModelStats(),
    ]).then(([health, threatsGeo, routesGeo, stormList, risk, stats]) => {
      if (stale) return;
      show({ time: health.config.default_time, threats: threatsGeo, routes: routesGeo, storms: stormList });
      setLandRisk(risk);
      setModelStats(stats);
    }).catch((err) => {
      console.error('Loading engine data failed:', err);
      if (!stale) setIsLive(false);
    });
    return () => { stale = true; };
  }, [isLive, replayMode, show]);

  // ── Replay: toggle on/off ───────────────────────────────────────────
  const toggleReplay = useCallback(async () => {
    if (replayMode) {
      setReplaySteps(null);
      setReplayPlaying(false);
      setReplayIndex(0);
      return;
    }
    setReplayLoading(true);
    try {
      const steps = splitSimulation(await api.getSimulation());
      setReplayIndex(0);
      setReplaySteps(steps);
      setReplayPlaying(true);
    } catch (err) {
      console.error('Replay fetch failed:', err);
    } finally {
      setReplayLoading(false);
    }
  }, [replayMode]);

  // ── Replay: auto-advance playhead, pausing at the end ───────────────
  useEffect(() => {
    if (!replayMode || !replayPlaying) return undefined;
    if (replayIndex >= replaySteps.length - 1) {
      setReplayPlaying(false);
      return undefined;
    }
    const timer = setTimeout(() => setReplayIndex(replayIndex + 1), 1500 / replaySpeed);
    return () => clearTimeout(timer);
  }, [replayMode, replaySteps, replayPlaying, replaySpeed, replayIndex]);

  // ── Replay: show the current step ───────────────────────────────────
  const replayStep = replaySteps?.[replayIndex] ?? null;
  useEffect(() => {
    if (!replayStep) return undefined;
    show(replayStep);

    let stale = false;
    const cache = landRiskCache.current;
    if (!cache.has(replayStep.time)) cache.set(replayStep.time, api.getLandRisk(replayStep.time));
    cache.get(replayStep.time).then(
      (risk) => { if (!stale) setLandRisk(risk); },
      () => cache.delete(replayStep.time),
    );
    return () => { stale = true; };
  }, [replayStep, show]);

  // Play from the start again once the end is reached
  const toggleReplayPlaying = useCallback(() => {
    if (!replayPlaying && replaySteps && replayIndex >= replaySteps.length - 1) setReplayIndex(0);
    setReplayPlaying(!replayPlaying);
  }, [replayPlaying, replaySteps, replayIndex]);

  const value = {
    threats,
    fleet,
    routes,
    storms,
    landRisk,
    collisions,
    modelStats,
    dataTime,
    isLive,
    // Replay
    replayMode,
    replayLoading,
    replaySteps,
    replayStep,
    replayIndex,
    replayPlaying,
    replaySpeed,
    toggleReplay,
    toggleReplayPlaying,
    setReplayIndex,
    setReplaySpeed,
  };

  return <DataContext.Provider value={value}>{children}</DataContext.Provider>;
}
