export function approxKm(lat1, lng1, lat2, lng2) {
  const R = 6371;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLng = ((lng2 - lng1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) *
      Math.cos((lat2 * Math.PI) / 180) *
      Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
}

export function findClosestPreset(lat, lng, presetCities) {
  let best = null;
  for (const c of presetCities) {
    const km = approxKm(lat, lng, c.lat, c.lng);
    if (!best || km < best.km) best = { city: c, km };
  }
  return best;
}

export function normalizeLocationQuery(q) {
  return String(q || "")
    .toLowerCase()
    .replace(/['’]/g, "")
    .replace(/[(),\-/.]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function matchKnownPlace(query, knownPlaces) {
  const norm = normalizeLocationQuery(query);
  if (!norm) return null;
  const exact = knownPlaces[norm];
  if (exact) {
    return { latitude: exact[0], longitude: exact[1], display_name: exact[2] };
  }
  const key = Object.keys(knownPlaces)
    .sort((a, b) => b.length - a.length)
    .find((k) => k.length >= 4 && norm.includes(k));
  if (key) {
    const m = knownPlaces[key];
    return { latitude: m[0], longitude: m[1], display_name: m[2] };
  }
  return null;
}
