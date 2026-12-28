export async function detectDataMode() {
  const host = window.location.hostname;
  const isLocalHost =
    host === "localhost" || host === "127.0.0.1" || host === "0.0.0.0";
  if (!isLocalHost) return "static";
  try {
    const res = await fetch("/api/health", { cache: "no-store" });
    if (res.ok) {
      const ct = res.headers.get("content-type") || "";
      if (ct.includes("application/json")) return "api";
    }
  } catch {
    // Fall through to static snapshot mode
  }
  return "static";
}

export async function fetchStaticEventsSnapshot(forceReload = false) {
  const res = await fetch("/static/data/events.json", {
    cache: forceReload ? "reload" : "no-cache",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const payload = await res.json();
  return {
    events: payload.events || [],
    generatedAt: payload.generated_at || null,
  };
}

export async function fetchStaticDescriptions(forceReload = false) {
  try {
    const res = await fetch("/static/data/descriptions.json", {
      cache: forceReload ? "reload" : "no-cache",
    });
    if (!res.ok) return {};
    const payload = await res.json();
    return payload.descriptions || {};
  } catch {
    return {};
  }
}

export async function fetchStaticStatus(forceReload = false) {
  const res = await fetch("/static/data/status.json", {
    cache: forceReload ? "reload" : "no-cache",
  });
  if (!res.ok) return null;
  return res.json();
}

export async function fetchApiEvents({ location, filters, mapBounds = null }) {
  const params = new URLSearchParams({
    lat: String(location.lat),
    lng: String(location.lng),
    category: filters.category,
    mode: filters.mode,
    source: filters.source,
    fee: filters.fee,
    team: filters.team,
    closing_soon: filters.closingSoon ? "true" : "false",
    has_prize: filters.hasPrize ? "true" : "false",
    sort: filters.sort,
    include_online: "true",
    limit: "5000",
  });
  if (filters.country && filters.country !== "all") params.set("country", filters.country);
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (filters.radius) params.set("max_distance_km", filters.radius);
  if (filters.dateFrom) params.set("date_from", filters.dateFrom);
  if (filters.dateTo) params.set("date_to", filters.dateTo);
  if (filters.dateWindow && !["all", "custom"].includes(filters.dateWindow)) {
    params.set("date_window", filters.dateWindow);
  }
  if (mapBounds) {
    params.set(
      "bounds",
      `${mapBounds.south.toFixed(4)},${mapBounds.west.toFixed(4)},${mapBounds.north.toFixed(4)},${mapBounds.east.toFixed(4)}`
    );
  }
  const res = await fetch(`/api/events?${params.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function fetchApiStatus() {
  const res = await fetch("/api/status", { cache: "no-store" });
  if (!res.ok) return null;
  return res.json();
}

export async function fetchApiEventDetail(eventId, location) {
  const res = await fetch(
    `/api/events/${eventId}?lat=${location.lat}&lng=${location.lng}`,
    { cache: "no-store" }
  );
  if (!res.ok) return null;
  return res.json();
}

export async function triggerApiCollect() {
  const res = await fetch("/api/collect", { method: "POST" });
  return res.json();
}

export async function fetchCitiesData(dataMode) {
  if (dataMode === "api") {
    try {
      const res = await fetch("/api/cities", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        return { cities: data.cities || [], places: {}, countries: {} };
      }
    } catch {
      // Fallback to static cities.json
    }
  }
  const res = await fetch("/static/data/cities.json", { cache: "no-cache" });
  if (!res.ok) return { cities: [], places: {}, countries: {} };
  const data = await res.json();
  return {
    cities: data.cities || [],
    places: data.places || {},
    countries: data.countries || {},
  };
}

export async function detectLocationViaIp(dataMode) {
  if (dataMode === "api") {
    const res = await fetch("/api/detect-location", { cache: "no-store" });
    if (res.ok) return res.json();
    return null;
  }
  const res = await fetch("https://ipwho.is/");
  if (!res.ok) return null;
  const raw = await res.json();
  if (raw.success && raw.latitude != null) {
    const city = raw.city || raw.region || raw.country || "Unknown";
    const country = raw.country || "";
    return {
      latitude: Number(raw.latitude),
      longitude: Number(raw.longitude),
      display_name: country && country !== city ? `${city}, ${country}` : city,
    };
  }
  return null;
}

export async function geocodeLocationApi(query) {
  const res = await fetch(`/api/geocode?q=${encodeURIComponent(query)}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Location not found");
  }
  return res.json();
}

export async function geocodeNominatimBrowser(query) {
  const res = await fetch(
    `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(query)}&format=json&limit=1`
  );
  if (!res.ok) return null;
  const arr = await res.json();
  if (Array.isArray(arr) && arr.length) {
    const parts = String(arr[0].display_name || query)
      .split(",")
      .map((s) => s.trim());
    return {
      latitude: Number(arr[0].lat),
      longitude: Number(arr[0].lon),
      display_name: parts.length >= 2 ? `${parts[0]}, ${parts[1]}` : parts[0],
    };
  }
  return null;
}
