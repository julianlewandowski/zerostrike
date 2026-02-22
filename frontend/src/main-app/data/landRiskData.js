// ── ZeroStrike Land Risk Zones — Northern California ────────────────
// Static placeholder GeoJSON FeatureCollection.
// Replaced by /api/land-risk when the engine is running.
// Coordinates within engine bbox: -124.5 to -118.0 lon, 36.0 to 39.5 lat
//
// Risk classes:
//   critical          — high fuel dryness + steep terrain + population proximity
//   moderate          — buffer zones around critical areas
//   natural_fire_zone — ecologically beneficial fire zones (NOT to be suppressed)

export const LAND_RISK = {
  type: 'FeatureCollection',
  features: [

    // ── CRITICAL ZONES ─────────────────────────────────────────────────

    // Mendocino National Forest — high NDVI dryness, steep canyons, matches STRK-009
    {
      type: 'Feature',
      properties: { id: 'LR-MEN', level: 'critical', name: 'Mendocino NF' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-123.4, 39.1], [-122.4, 39.1], [-122.4, 39.9],
          [-122.8, 40.0], [-123.4, 39.8], [-123.4, 39.1],
        ]],
      },
    },

    // SCU / Diablo Range — dry grass + oak, matches STRK-007
    {
      type: 'Feature',
      properties: { id: 'LR-DIA', level: 'critical', name: 'Diablo Range' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-121.9, 37.0], [-121.0, 37.0], [-121.0, 37.8],
          [-121.4, 37.9], [-121.9, 37.7], [-121.9, 37.0],
        ]],
      },
    },

    // Santa Cruz Mountains — steep terrain, WUI, matches WTHR-027
    {
      type: 'Feature',
      properties: { id: 'LR-SCZ', level: 'critical', name: 'Santa Cruz Mtns' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-122.5, 36.9], [-121.8, 36.9], [-121.8, 37.4],
          [-122.1, 37.5], [-122.5, 37.3], [-122.5, 36.9],
        ]],
      },
    },

    // Sacramento foothills — dry grass + urban interface
    {
      type: 'Feature',
      properties: { id: 'LR-SAC', level: 'critical', name: 'Sacramento Foothills' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-121.8, 38.3], [-120.8, 38.3], [-120.8, 39.0],
          [-121.2, 39.2], [-121.8, 39.0], [-121.8, 38.3],
        ]],
      },
    },

    // ── MODERATE ZONES ─────────────────────────────────────────────────

    // North Coast Range buffer
    {
      type: 'Feature',
      properties: { id: 'LR-NCR-M', level: 'moderate', name: 'North Coast Range buffer' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-124.0, 38.5], [-122.0, 38.5], [-122.0, 40.0],
          [-123.0, 40.5], [-124.0, 40.0], [-124.0, 38.5],
        ]],
      },
    },

    // Central Valley floor buffer (Sacramento to Fresno)
    {
      type: 'Feature',
      properties: { id: 'LR-CV-M', level: 'moderate', name: 'Central Valley buffer' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-122.0, 36.5], [-119.5, 36.5], [-119.5, 38.5],
          [-120.5, 39.0], [-122.0, 38.5], [-122.0, 36.5],
        ]],
      },
    },

    // Sierra foothills buffer
    {
      type: 'Feature',
      properties: { id: 'LR-SIE-M', level: 'moderate', name: 'Sierra Foothills buffer' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-120.5, 36.5], [-118.5, 36.5], [-118.5, 38.5],
          [-119.5, 39.0], [-120.5, 38.5], [-120.5, 36.5],
        ]],
      },
    },

    // ── NATURAL FIRE ZONES ─────────────────────────────────────────────
    // Ecologically beneficial fire — NOT to be suppressed

    // Sierra Nevada high country — prescribed burn zones
    {
      type: 'Feature',
      properties: { id: 'LR-SNV-N', level: 'natural_fire_zone', name: 'Sierra Nevada high country' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-119.5, 36.5], [-118.0, 36.5], [-118.0, 38.0],
          [-118.8, 38.5], [-119.5, 38.0], [-119.5, 36.5],
        ]],
      },
    },

    // Klamath / Trinity wilderness
    {
      type: 'Feature',
      properties: { id: 'LR-KTW-N', level: 'natural_fire_zone', name: 'Klamath-Trinity wilderness' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-124.0, 40.5], [-122.5, 40.5], [-122.5, 41.5],
          [-123.2, 41.8], [-124.0, 41.5], [-124.0, 40.5],
        ]],
      },
    },

    // Carrizo Plain grassland
    {
      type: 'Feature',
      properties: { id: 'LR-CPG-N', level: 'natural_fire_zone', name: 'Carrizo Plain grassland' },
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [-120.5, 35.0], [-119.0, 35.0], [-119.0, 35.8],
          [-119.8, 36.0], [-120.5, 35.8], [-120.5, 35.0],
        ]],
      },
    },
  ],
};
