/**
 * TomTom Maps, Traffic Flow, Routing & Geocoding client service.
 *
 * Reads `VITE_TOMTOM_API_KEY` at build time (never hardcoded into source).
 * Gracefully degrades to null/false so the app falls back to Esri/OSM/CartoDB
 * when the key is not configured.
 */

const TOMTOM_API_KEY = String(import.meta.env.VITE_TOMTOM_API_KEY || "").trim();
const ROUTE_CACHE_PREFIX = "tt_route_v1:";
const MAX_MEM_CACHE = 50;
const MAX_ROUTE_KM = 4500;
const MAX_POLYLINE_POINTS = 450;

const _routeMemCache = new Map();

export const TRAVEL_MODES = [
  { id: "car", label: "Drive", short: "drive" },
  { id: "motorcycle", label: "Moto", short: "ride" },
  { id: "bicycle", label: "Bike", short: "cycle" },
  { id: "pedestrian", label: "Walk", short: "walk" },
];

export function hasTomTomKey() {
  return TOMTOM_API_KEY.length > 0;
}

export function getTomTomTileUrl(style = "main") {
  if (!TOMTOM_API_KEY) return null;
  const safeStyle = style === "night" ? "night" : "main";
  return `https://api.tomtom.com/map/1/tile/basic/${safeStyle}/{z}/{x}/{y}.png?key=${encodeURIComponent(
    TOMTOM_API_KEY
  )}`;
}

export function getTomTomTrafficFlowUrl() {
  if (!TOMTOM_API_KEY) return null;
  return `https://api.tomtom.com/traffic/map/4/tile/flow/relative0/{z}/{x}/{y}.png?key=${encodeURIComponent(
    TOMTOM_API_KEY
  )}`;
}

export function isRoutableEvent(ev) {
  return Boolean(
    ev &&
      ev.latitude != null &&
      ev.longitude != null &&
      ev.mode !== "online" &&
      ev.location_display !== "Location TBA" &&
      (ev.geo_precision === "venue" || ev.geo_precision === "city")
  );
}

const INSTITUTION_HINT_RE =
  /\b(college|university|institute|iit|nit|iiit|bits|vit|srm|dtu|nsut|academy|campus|auditorium|convention|tech park|research park|building|hall|tower|bhive|center|centre)\b/i;

function getBestNamedDestination(ev) {
  const city = String(ev?.city || "").trim();
  const state = String(ev?.state || "").trim();
  const country = String(ev?.country || "").trim();
  const venue = String(ev?.venue || "").trim();
  const organizer = String(ev?.organizer || "").trim();

  if (
    venue &&
    venue.toLowerCase() !== city.toLowerCase() &&
    venue.toLowerCase() !== "online" &&
    venue.toLowerCase() !== "location tba" &&
    venue.toLowerCase() !== "tba"
  ) {
    return [venue, city, state, country]
      .filter((p, idx, arr) => p && arr.findIndex((x) => x.toLowerCase() === p.toLowerCase()) === idx && (idx === 0 || !venue.toLowerCase().includes(p.toLowerCase())))
      .join(", ");
  }

  if (organizer && INSTITUTION_HINT_RE.test(organizer)) {
    const cleanOrg = organizer.replace(/\([^)]{1,24}\)/g, " ").replace(/\s+/g, " ").trim();
    return [cleanOrg, city, state, country]
      .filter((p) => p && (p === cleanOrg || !cleanOrg.toLowerCase().includes(p.toLowerCase())))
      .join(", ");
  }

  return "";
}

export function buildExternalDirectionsUrl(ev, origin = null) {
  if (!ev || ev.latitude == null || ev.longitude == null) return "#";
  let destination = `${ev.latitude},${ev.longitude}`;
  // If we only have a city centroid pin, prefer the named venue/college so Google Maps
  // directs users to the actual campus entrance instead of a random city-center road.
  if (ev.geo_precision !== "venue") {
    const named = getBestNamedDestination(ev);
    if (named) destination = named;
  }
  const params = new URLSearchParams({
    api: "1",
    destination,
  });
  if (origin && origin.lat != null && origin.lng != null) {
    params.set("origin", `${origin.lat},${origin.lng}`);
  }
  return `https://www.google.com/maps/dir/?${params.toString()}`;
}

export function formatDuration(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return "";
  const totalMin = Math.max(1, Math.round(Number(seconds) / 60));
  if (totalMin < 60) return `${totalMin} min`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return m ? `${h}h ${String(m).padStart(2, "0")}m` : `${h}h`;
}

export function formatStepDistance(meters) {
  if (meters == null || !Number.isFinite(Number(meters))) return "";
  const m = Math.round(Number(meters));
  if (m < 1000) return `${m} m`;
  const km = m / 1000;
  return km < 10 ? `${km.toFixed(1)} km` : `${Math.round(km).toLocaleString()} km`;
}

export function formatRoadDistance(km) {
  if (km == null || !Number.isFinite(Number(km))) return "";
  const val = Number(km);
  if (val < 1) return `${Math.max(50, Math.round(val * 1000))} m`;
  if (val < 10) return `${val.toFixed(1)} km`;
  return `${Math.round(val).toLocaleString()} km`;
}

function approxKm(lat1, lng1, lat2, lng2) {
  const rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad;
  const dLng = (lng2 - lng1) * rad;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) ** 2;
  return 6371.0088 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
}

function downsamplePoints(rawPoints, maxPoints = MAX_POLYLINE_POINTS) {
  if (!Array.isArray(rawPoints) || rawPoints.length === 0) return [];
  const mapped = rawPoints.map((p) => [
    Number(p.latitude.toFixed(5)),
    Number(p.longitude.toFixed(5)),
  ]);
  if (mapped.length <= maxPoints) return mapped;
  const stride = (mapped.length - 1) / (maxPoints - 1);
  const out = [];
  for (let i = 0; i < maxPoints - 1; i += 1) {
    out.push(mapped[Math.round(i * stride)]);
  }
  out.push(mapped[mapped.length - 1]);
  return out;
}

function makeRouteCacheKey(fromLat, fromLng, toLat, toLng, travelMode) {
  return `${ROUTE_CACHE_PREFIX}${travelMode}:${Number(fromLat).toFixed(4)},${Number(fromLng).toFixed(
    4
  )}:${Number(toLat).toFixed(4)},${Number(toLng).toFixed(4)}`;
}

function readCachedRoute(key) {
  if (_routeMemCache.has(key)) return _routeMemCache.get(key);
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && Array.isArray(parsed.points)) {
      _routeMemCache.set(key, parsed);
      return parsed;
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

function writeCachedRoute(key, value) {
  if (_routeMemCache.size >= MAX_MEM_CACHE) {
    const oldest = _routeMemCache.keys().next().value;
    _routeMemCache.delete(oldest);
  }
  _routeMemCache.set(key, value);
  try {
    // Keep sessionStorage light by trimming points only if huge
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Storage quota exceeded — ignore gracefully
  }
}

/**
 * Fetch an accurate road route, live traffic ETA, polyline, and turn-by-turn
 * instructions from the TomTom Routing API.
 */
export async function fetchTomTomRoute({
  fromLat,
  fromLng,
  toLat,
  toLng,
  travelMode = "car",
  signal,
}) {
  if (!TOMTOM_API_KEY) return null;
  if (
    fromLat == null ||
    fromLng == null ||
    toLat == null ||
    toLng == null ||
    [fromLat, fromLng, toLat, toLng].some((v) => !Number.isFinite(Number(v)))
  ) {
    return null;
  }

  const oLat = Number(fromLat);
  const oLng = Number(fromLng);
  const dLat = Number(toLat);
  const dLng = Number(toLng);
  const straightKm = approxKm(oLat, oLng, dLat, dLng);

  if (straightKm < 0.05) {
    return {
      travelMode,
      distanceMeters: Math.round(straightKm * 1000),
      distanceKm: straightKm,
      durationSeconds: 60,
      durationMin: 1,
      trafficDelaySeconds: 0,
      trafficDelayMin: 0,
      points: [
        [oLat, oLng],
        [dLat, dLng],
      ],
      instructions: [
        {
          message: "You are already at or right next to this venue location.",
          routeOffsetInMeters: 0,
          travelTimeInSeconds: 0,
          maneuver: "ARRIVE",
        },
      ],
      sameSpot: true,
    };
  }

  if (straightKm > MAX_ROUTE_KM) {
    return { unavailable: true, reason: "Destination is too far for road routing." };
  }

  const safeMode = TRAVEL_MODES.some((m) => m.id === travelMode) ? travelMode : "car";
  const cacheKey = makeRouteCacheKey(oLat, oLng, dLat, dLng, safeMode);
  const cached = readCachedRoute(cacheKey);
  if (cached) return cached;

  const params = new URLSearchParams({
    key: TOMTOM_API_KEY,
    routeType: "fastest",
    travelMode: safeMode,
    traffic: "true",
    instructionsType: "text",
  });
  const coords = `${oLat.toFixed(5)},${oLng.toFixed(5)}:${dLat.toFixed(5)},${dLng.toFixed(5)}`;
  const url = `https://api.tomtom.com/routing/1/calculateRoute/${coords}/json?${params.toString()}`;

  const res = await fetch(url, { signal });
  if (!res.ok) {
    if (res.status === 400) {
      return { unavailable: true, reason: "No drivable road route between these points." };
    }
    throw new Error(`TomTom routing HTTP ${res.status}`);
  }
  const data = await res.json();
  const route = data?.routes?.[0];
  if (!route) {
    return { unavailable: true, reason: "No route returned for this destination." };
  }

  const summary = route.summary || {};
  const rawPts = route.legs?.[0]?.points || [];
  const rawInstructions = route.guidance?.instructions || [];
  const distanceMeters = Number(summary.lengthInMeters || 0);
  const durationSeconds = Number(summary.travelTimeInSeconds || 0);
  const trafficDelaySeconds = Number(summary.trafficDelayInSeconds || 0);

  const normalized = {
    travelMode: safeMode,
    distanceMeters,
    distanceKm: distanceMeters / 1000,
    durationSeconds,
    durationMin: Math.max(1, Math.round(durationSeconds / 60)),
    trafficDelaySeconds,
    trafficDelayMin: Math.round(trafficDelaySeconds / 60),
    points: downsamplePoints(rawPts),
    instructions: rawInstructions.slice(0, 60).map((ins) => ({
      message: ins.message || ins.street || "Continue",
      routeOffsetInMeters: Number(ins.routeOffsetInMeters || 0),
      travelTimeInSeconds: Number(ins.travelTimeInSeconds || 0),
      maneuver: ins.maneuver || "",
    })),
    totalInstructions: rawInstructions.length,
  };

  writeCachedRoute(cacheKey, normalized);
  return normalized;
}

/**
 * Forward-geocode a city, campus, or street address via TomTom Search API.
 */
export async function geocodeTomTom(query) {
  if (!TOMTOM_API_KEY) return null;
  const trimmed = String(query || "").trim();
  if (trimmed.length < 2) return null;

  const url = `https://api.tomtom.com/search/2/geocode/${encodeURIComponent(
    trimmed
  )}.json?key=${encodeURIComponent(TOMTOM_API_KEY)}&limit=1`;
  const res = await fetch(url);
  if (!res.ok) return null;
  const data = await res.json();
  const top = data?.results?.[0];
  if (!top?.position) return null;

  const addr = top.address || {};
  const parts = [
    top.poi?.name || addr.streetName || addr.municipalitySubdivision || addr.municipality,
    addr.municipality && addr.municipality !== top.poi?.name ? addr.municipality : "",
    addr.countrySubdivision && addr.municipality !== addr.countrySubdivision
      ? addr.countrySubdivision
      : addr.country,
  ].filter(Boolean);
  const displayName =
    parts.length >= 2
      ? `${parts[0]}, ${parts[1]}`
      : addr.freeformAddress || parts[0] || trimmed;

  const precision =
    top.type === "Point Address" || top.type === "POI" || top.type === "Address Range"
      ? "venue"
      : "city";

  return {
    display_name: displayName,
    latitude: Number(top.position.lat),
    longitude: Number(top.position.lon),
    precision,
  };
}
