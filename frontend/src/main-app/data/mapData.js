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
