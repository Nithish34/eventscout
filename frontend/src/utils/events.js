import { CATEGORY_LABELS, CATEGORY_SINGULAR_LABELS, SOURCE_LABELS } from "../constants";
import { isClosingSoonEvent, isExpiredEvent, isSoloEvent } from "./format";
import { approxKm } from "./geo";

function soonestKey(ev) {
  const d = ev.deadline_date || ev.start_date || ev.end_date;
  return d ? [0, String(d).slice(0, 10)] : [1, "9999-99-99"];
}

function compareSoonest(a, b) {
  const ka = soonestKey(a);
  const kb = soonestKey(b);
  if (ka[0] !== kb[0]) return ka[0] - kb[0];
  return ka[1].localeCompare(kb[1]);
}

export function queryStaticEvents(rawEvents, location, filters) {
  const uLat = location.lat;
  const uLng = location.lng;

  const allEvents = rawEvents
    .filter((ev) => !isExpiredEvent(ev))
    .map((ev) => {
      const hasCoords =
        ev.latitude != null && ev.longitude != null && ev.mode !== "online";
      const dist = hasCoords
        ? Math.round(approxKm(uLat, uLng, Number(ev.latitude), Number(ev.longitude)) * 10) / 10
        : null;
      return { ...ev, distance_km: dist };
    });

  const pickNearest = (list) => {
    let cands = list.filter(
      (ev) =>
        ev.distance_km != null &&
        (ev.mode === "offline" || ev.mode === "hybrid") &&
        (ev.geo_precision === "venue" || ev.geo_precision === "city")
    );
    if (!cands.length) cands = list.filter((ev) => ev.distance_km != null);
    cands.sort((a, b) => a.distance_km - b.distance_km || compareSoonest(a, b));
    return cands[0] || null;
  };

  const nearestOverall = pickNearest(allEvents);
  const qTokens = (filters.q || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  const maxDist = filters.radius ? Number(filters.radius) : null;

  const matchesNonCategory = (ev) => {
    if (filters.mode !== "all" && ev.mode !== filters.mode) return false;
    if (filters.source !== "all" && ev.source !== filters.source) return false;
    if (filters.fee === "free" && ev.is_paid !== false) return false;
    if (filters.fee === "paid" && ev.is_paid !== true) return false;
    if (filters.team === "solo" && !isSoloEvent(ev)) return false;
    if (filters.team === "team" && (!ev.team_size || isSoloEvent(ev))) return false;
    if (filters.closingSoon && !isClosingSoonEvent(ev)) return false;
    if (maxDist != null && filters.mode !== "online" && ev.mode !== "online") {
      if (ev.distance_km == null || ev.distance_km > maxDist) return false;
    }
    if (qTokens.length) {
      const modeText =
        ev.mode === "online"
          ? "online virtual remote"
          : ev.mode === "hybrid"
          ? "hybrid"
          : "offline in-person in person";
      const feeText = ev.is_paid === false ? "free" : ev.is_paid === true ? "paid" : "";
      const hay = [
        ev.title,
        ev.summary,
        ev.organizer,
        ev.city,
        ev.state,
        ev.country,
        ev.venue,
        ev.category,
        CATEGORY_SINGULAR_LABELS[ev.category] || "",
        CATEGORY_LABELS[ev.category] || "",
        ev.source,
        SOURCE_LABELS[ev.source] || "",
        modeText,
        feeText,
        (ev.themes || []).join(" "),
        (ev.eligibility || []).join(" "),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (!qTokens.every((tok) => hay.includes(tok))) return false;
    }
    return true;
  };

  // Cross-filtered category counts reflect every active filter except category
  const baseMatches = allEvents.filter(matchesNonCategory);
  const countsByCategory = { all: baseMatches.length };
  baseMatches.forEach((ev) => {
    countsByCategory[ev.category] = (countsByCategory[ev.category] || 0) + 1;
  });

  const filtered =
    filters.category === "all"
      ? baseMatches.slice()
      : baseMatches.filter((ev) => ev.category === filters.category);

  const nearestInFilter = pickNearest(filtered);

  if (filters.sort === "nearest") {
    filtered.sort((a, b) => {
      const rank = (e) => {
        if (e.distance_km != null && e.mode !== "online") {
          return e.geo_precision === "venue" || e.geo_precision === "city" ? 0 : 1;
        }
        return e.mode === "online" ? 2 : 3;
      };
      const ra = rank(a);
      const rb = rank(b);
      if (ra !== rb) return ra - rb;
      const da = a.distance_km != null ? a.distance_km : 999999;
      const db = b.distance_km != null ? b.distance_km : 999999;
      if (da !== db) return da - db;
      return compareSoonest(a, b);
    });
  } else if (filters.sort === "soonest") {
    filtered.sort(
      (a, b) =>
        compareSoonest(a, b) || (a.distance_km ?? 999999) - (b.distance_km ?? 999999)
    );
  } else if (filters.sort === "popular") {
    filtered.sort(
      (a, b) =>
        (b.registrations_count || 0) - (a.registrations_count || 0) ||
        (a.distance_km ?? 999999) - (b.distance_km ?? 999999)
    );
  } else if (filters.sort === "newest") {
    filtered.sort(
      (a, b) =>
        String(b.collected_at || "").localeCompare(String(a.collected_at || "")) ||
        b.id - a.id
    );
  }

  return {
    nearest_event: nearestInFilter || nearestOverall,
    nearest_overall: nearestOverall,
    nearest_is_filtered: Boolean(
      nearestInFilter && (filters.category !== "all" || qTokens.length)
    ),
    events: filtered,
    total: filtered.length,
    counts_by_category: countsByCategory,
  };
}

export function hydrateInitialStateFromUrl(defaultFilters) {
  const p = new URLSearchParams(window.location.search);
  const filters = { ...defaultFilters };
  let view = "list";
  let urlLocation = null;
  let deepLinkEventId = null;

  if (p.get("cat") && CATEGORY_LABELS[p.get("cat")]) filters.category = p.get("cat");
  if (["all", "offline", "hybrid", "online"].includes(p.get("mode"))) filters.mode = p.get("mode");
  if (p.get("src") && (p.get("src") === "all" || SOURCE_LABELS[p.get("src")])) {
    filters.source = p.get("src");
  }
  if (["all", "free", "paid"].includes(p.get("fee"))) filters.fee = p.get("fee");
  if (["all", "solo", "team"].includes(p.get("team"))) filters.team = p.get("team");
  if (p.get("soon") === "1") filters.closingSoon = true;
  if (["nearest", "soonest", "popular", "newest"].includes(p.get("sort"))) {
    filters.sort = p.get("sort");
  }
  if (p.get("r") && !Number.isNaN(Number(p.get("r")))) filters.radius = p.get("r");
  if (p.get("q")) filters.q = p.get("q");
  if (p.get("view") === "map") view = "map";

  const lat = Number(p.get("lat"));
  const lng = Number(p.get("lng"));
  if (p.has("lat") && p.has("lng") && !Number.isNaN(lat) && !Number.isNaN(lng)) {
    urlLocation = {
      lat,
      lng,
      label: p.get("city") || `${lat.toFixed(2)}°, ${lng.toFixed(2)}°`,
      kind: "manual",
    };
  }
  if (p.get("event") && !Number.isNaN(Number(p.get("event")))) {
    deepLinkEventId = Number(p.get("event"));
  }

  return { filters, view, urlLocation, deepLinkEventId };
}

export function syncUrlFromState({ filters, view, location, activeDetailEventId }) {
  try {
    const p = new URLSearchParams();
    if (filters.category !== "all") p.set("cat", filters.category);
    if (filters.mode !== "all") p.set("mode", filters.mode);
    if (filters.source !== "all") p.set("src", filters.source);
    if (filters.fee !== "all") p.set("fee", filters.fee);
    if (filters.team !== "all") p.set("team", filters.team);
    if (filters.closingSoon) p.set("soon", "1");
    if (filters.sort !== "nearest") p.set("sort", filters.sort);
    if (filters.radius) p.set("r", filters.radius);
    if (filters.q.trim()) p.set("q", filters.q.trim());
    if (view === "map") p.set("view", "map");
    if (location.kind !== "default") {
      p.set("city", location.label);
      p.set("lat", String(Number(location.lat.toFixed(4))));
      p.set("lng", String(Number(location.lng.toFixed(4))));
    }
    if (activeDetailEventId != null) {
      p.set("event", String(activeDetailEventId));
    }
    const qs = p.toString();
    const target = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    window.history.replaceState(null, "", target);
  } catch {
    // Ignore history restrictions in sandboxed environments
  }
}
