// ── ZeroStrike operational zone: Northern California ──────────────────
// Coordinates aligned with engine bbox: -124.5 to -118.0 lon, 36.0 to 39.5 lat
// Depot positions from engine/app/engine/routing.py

export const DRONES = [
  { id: 'ZS-01', lat: 38.67, lng: -121.40, status: 'deployed', battery: 78, mission: 'SEED-ZONE-ALPHA' },   // McClellan
  { id: 'ZS-02', lat: 37.41, lng: -122.05, status: 'deployed', battery: 65, mission: 'SEED-ZONE-BETA'  },   // Moffett
  { id: 'ZS-03', lat: 39.13, lng: -123.20, status: 'standby',  battery: 100,mission: 'STANDBY'         },   // Ukiah
  { id: 'ZS-04', lat: 36.77, lng: -119.72, status: 'warning',  battery: 22, mission: 'RTB'              },   // Fresno
  { id: 'ZS-05', lat: 35.43, lng: -119.05, status: 'standby',  battery: 95, mission: 'STANDBY'         },   // Bakersfield
];

export const THREATS = [
  { id: 'STRK-009', lat: 39.50, lng: -122.90, probability: 91, radiusKm: 42, level: 'critical', heading: 220, speedKmh: 18, etaMin: 18 }, // Mendocino NF
  { id: 'STRK-007', lat: 37.40, lng: -121.50, probability: 67, radiusKm: 34, level: 'warning',  heading: 155, speedKmh: 12, etaMin: 41 }, // Diablo Range
  { id: 'WTHR-027', lat: 37.10, lng: -122.10, probability: 48, radiusKm: 28, level: 'watch',    heading: 190, speedKmh:  8, etaMin: 73 }, // Santa Cruz Mtns
];

// Seeding radius per deployed drone (km)
export const COVERAGE_RADIUS_KM = 80;

/**
 * Generate approximate circle polygon coordinates.
 * Returns a closed ring suitable for GeoJSON Polygon coordinates[0].
 */
export function circleRing(lngLat, radiusKm, steps = 64) {
  const [lng, lat] = lngLat;
  const latRad = (lat * Math.PI) / 180;
  const coords = [];

  for (let i = 0; i <= steps; i++) {
    const angle = (i / steps) * 2 * Math.PI;
    const dLng = (radiusKm / (111.32 * Math.cos(latRad))) * Math.cos(angle);
    const dLat = (radiusKm / 110.574) * Math.sin(angle);
    coords.push([lng + dLng, lat + dLat]);
  }

  return coords;
}

export function buildThreatGeoJSON(threats) {
  return {
    type: 'FeatureCollection',
    features: threats.map((t) => ({
      type: 'Feature',
      properties: {
        id: t.id,
        level: t.level,
        color: t.level === 'critical' ? '#ff2020' : '#ff6a00',
      },
      geometry: {
        type: 'Polygon',
        coordinates: [circleRing([t.lng, t.lat], t.radiusKm)],
      },
    })),
  };
}

export function buildCoverageGeoJSON(drones) {
  return {
    type: 'FeatureCollection',
    features: drones
      .filter((d) => d.status === 'deployed')
      .map((d) => ({
        type: 'Feature',
        properties: { id: d.id },
        geometry: {
          type: 'Polygon',
          coordinates: [circleRing([d.lng, d.lat], COVERAGE_RADIUS_KM)],
        },
      })),
  };
}
