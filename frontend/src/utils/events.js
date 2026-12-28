import { CATEGORY_LABELS, CATEGORY_SINGULAR_LABELS, SOURCE_LABELS } from "../constants";
import { isClosingSoonEvent, isExpiredEvent, isSoloEvent, todayUtcDate } from "./format";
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

function getEventPrimaryDate(ev) {
  const raw = ev.deadline_date || ev.start_date || ev.end_date;
  if (!raw) return null;
  const m = String(raw).match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${m[1]}-${m[2]}-${m[3]}` : null;
}

function isWithinDateWindow(ev, dateWindow, dateFrom, dateTo) {
  if ((!dateWindow || dateWindow === "all") && !dateFrom && !dateTo) return true;
  const dIso = getEventPrimaryDate(ev);
  if (!dIso) return false;

  if (dateWindow === "custom" || dateFrom || dateTo) {
    if (dateFrom && dIso < dateFrom) return false;
    if (dateTo && dIso > dateTo) return false;
    return true;
  }

  const today = todayUtcDate();
  const target = new Date(`${dIso}T00:00:00Z`);
  const days = Math.round((target - today) / 86400000);
  if (days < 0) return false;
  if (dateWindow === "today") return days === 0;
  if (dateWindow === "week") return days <= 7;
  if (dateWindow === "month") return days <= 30;
  if (dateWindow === "quarter") return days <= 90;
  return true;
}

function isInsideBounds(ev, bounds) {
  if (!bounds) return true;
  if (ev.latitude == null || ev.longitude == null || ev.mode === "online") return false;
  const lat = Number(ev.latitude);
  const lng = Number(ev.longitude);
  if (lat < bounds.south || lat > bounds.north) return false;
  // Handle antimeridian wrap cleanly
  if (bounds.west <= bounds.east) {
    return lng >= bounds.west && lng <= bounds.east;
  }
  return lng >= bounds.west || lng <= bounds.east;
}

// Fast 1-edit-distance check for typo-tolerant search on tokens >= 5 chars
function isOneEditAway(a, b) {
  const la = a.length;
  const lb = b.length;
  if (Math.abs(la - lb) > 1) return false;
  let i = 0;
  let j = 0;
  let edits = 0;
  while (i < la && j < lb) {
    if (a[i] === b[j]) {
      i += 1;
      j += 1;
    } else {
      edits += 1;
      if (edits > 1) return false;
      if (la > lb) i += 1;
      else if (lb > la) j += 1;
      else {
        i += 1;
        j += 1;
      }
    }
  }
  if (i < la || j < lb) edits += 1;
  return edits <= 1;
}

function parseQueryTokens(rawQuery) {
  const include = [];
  const exclude = [];
  const tokens = String(rawQuery || "")
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);
  for (const tok of tokens) {
    if (tok.startsWith("-") && tok.length > 1) {
      exclude.push(tok.slice(1));
    } else {
      include.push(tok);
    }
  }
  return { include, exclude };
}

function matchesSearchQuery(hay, hayWords, { include, exclude }) {
  for (const neg of exclude) {
    if (hay.includes(neg)) return false;
  }
  for (const tok of include) {
    if (hay.includes(tok)) continue;
    if (tok.length >= 5 && hayWords.some((w) => w.length >= 4 && isOneEditAway(tok, w))) {
      continue;
    }
    return false;
  }
  return true;
}

export function queryStaticEvents(rawEvents, location, filters, mapBounds = null) {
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
  const parsedQ = parseQueryTokens(filters.q);
  const hasQuery = parsedQ.include.length > 0 || parsedQ.exclude.length > 0;
  const maxDist = filters.radius ? Number(filters.radius) : null;

  const buildHay = (ev) => {
    const modeText =
      ev.mode === "online"
        ? "online virtual remote"
        : ev.mode === "hybrid"
        ? "hybrid"
        : "offline in-person in person";
    const feeText = ev.is_paid === false ? "free" : ev.is_paid === true ? "paid" : "";
    const altSources = (ev.also_listed_on || [])
      .map((a) => `${a.source || ""} ${SOURCE_LABELS[a.source] || ""}`)
      .join(" ");
    return [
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
      altSources,
      modeText,
      feeText,
      ev.prize_text ? "prize cash pool reward" : "",
      (ev.themes || []).join(" "),
      (ev.eligibility || []).join(" "),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
  };

  const matchesCore = (ev, omit = null) => {
    if (omit !== "category" && filters.category !== "all" && ev.category !== filters.category) {
      return false;
    }
    if (omit !== "mode" && filters.mode !== "all" && ev.mode !== filters.mode) return false;
    if (omit !== "source" && filters.source !== "all") {
      const alsoMatch = (ev.also_listed_on || []).some((a) => a.source === filters.source);
      if (ev.source !== filters.source && !alsoMatch) return false;
    }
    if (omit !== "country" && filters.country && filters.country !== "all") {
      if ((ev.country || "") !== filters.country) return false;
    }
    if (omit !== "fee") {
      if (filters.fee === "free" && ev.is_paid !== false) return false;
      if (filters.fee === "paid" && ev.is_paid !== true) return false;
    }
    if (filters.team === "solo" && !isSoloEvent(ev)) return false;
    if (filters.team === "team" && (!ev.team_size || isSoloEvent(ev))) return false;
    if (filters.closingSoon && !isClosingSoonEvent(ev)) return false;
    if (filters.hasPrize && !ev.prize_text) return false;
    if (!isWithinDateWindow(ev, filters.dateWindow, filters.dateFrom, filters.dateTo)) return false;
    if (maxDist != null && filters.mode !== "online" && ev.mode !== "online") {
      if (ev.distance_km == null || ev.distance_km > maxDist) return false;
    }
    if (omit !== "bounds" && mapBounds && !isInsideBounds(ev, mapBounds)) return false;
    if (hasQuery) {
      const hay = buildHay(ev);
      const words = hay.split(/[^a-z0-9]+/).filter(Boolean);
      if (!matchesSearchQuery(hay, words, parsedQ)) return false;
    }
    return true;
  };

  // Cross-filtered facet counts
  const countsByCategory = { all: 0 };
  const countsByCountry = {};
  const countsBySource = {};
  const countsByMode = { all: 0, offline: 0, hybrid: 0, online: 0 };

  allEvents.forEach((ev) => {
    if (matchesCore(ev, "category")) {
      countsByCategory.all += 1;
      countsByCategory[ev.category] = (countsByCategory[ev.category] || 0) + 1;
    }
    if (ev.country && matchesCore(ev, "country")) {
      countsByCountry[ev.country] = (countsByCountry[ev.country] || 0) + 1;
    }
    if (matchesCore(ev, "source")) {
      countsBySource[ev.source] = (countsBySource[ev.source] || 0) + 1;
      (ev.also_listed_on || []).forEach((a) => {
        if (a.source && a.source !== ev.source) {
          countsBySource[a.source] = (countsBySource[a.source] || 0) + 1;
        }
      });
    }
    if (matchesCore(ev, "mode")) {
      countsByMode.all += 1;
      if (countsByMode[ev.mode] != null) countsByMode[ev.mode] += 1;
    }
  });

  const filtered = allEvents.filter((ev) => matchesCore(ev, null));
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
      nearestInFilter &&
        (filters.category !== "all" || hasQuery || filters.country !== "all" || filters.hasPrize)
    ),
    events: filtered,
    total: filtered.length,
    counts_by_category: countsByCategory,
    counts_by_country: countsByCountry,
    counts_by_source: countsBySource,
    counts_by_mode: countsByMode,
  };
}

export function parseBoundsParam(raw) {
  if (!raw) return null;
  const parts = String(raw).split(",").map(Number);
  if (parts.length !== 4 || parts.some((n) => Number.isNaN(n))) return null;
  const [south, west, north, east] = parts;
  if (south < -90 || north > 90 || south >= north) return null;
  return { south, west, north, east };
}

export function hydrateInitialStateFromUrl(defaultFilters) {
  const p = new URLSearchParams(window.location.search);
  const filters = { ...defaultFilters };
  let view = "list";
  let urlLocation = null;
  let deepLinkEventId = null;
  let mapBounds = null;

  if (p.get("cat") && CATEGORY_LABELS[p.get("cat")]) filters.category = p.get("cat");
  if (["all", "offline", "hybrid", "online"].includes(p.get("mode"))) filters.mode = p.get("mode");
  if (p.get("src") && (p.get("src") === "all" || SOURCE_LABELS[p.get("src")])) {
    filters.source = p.get("src");
  }
  if (p.get("country")) filters.country = p.get("country");
  if (["all", "free", "paid"].includes(p.get("fee"))) filters.fee = p.get("fee");
  if (["all", "solo", "team"].includes(p.get("team"))) filters.team = p.get("team");
  if (p.get("soon") === "1") filters.closingSoon = true;
  if (p.get("prize") === "1") filters.hasPrize = true;
  if (["all", "today", "week", "month", "quarter", "custom"].includes(p.get("win"))) {
    filters.dateWindow = p.get("win");
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(p.get("from") || "")) filters.dateFrom = p.get("from");
  if (/^\d{4}-\d{2}-\d{2}$/.test(p.get("to") || "")) filters.dateTo = p.get("to");
  if (["nearest", "soonest", "popular", "newest"].includes(p.get("sort"))) {
    filters.sort = p.get("sort");
  }
  if (p.get("r") && !Number.isNaN(Number(p.get("r")))) filters.radius = p.get("r");
  if (p.get("q")) filters.q = p.get("q");
  if (p.get("view") === "map") view = "map";
  if (p.get("bbox")) mapBounds = parseBoundsParam(p.get("bbox"));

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

  return { filters, view, urlLocation, deepLinkEventId, mapBounds };
}

export function syncUrlFromState({ filters, view, location, activeDetailEventId, mapBounds }) {
  try {
    const p = new URLSearchParams();
    if (filters.category !== "all") p.set("cat", filters.category);
    if (filters.mode !== "all") p.set("mode", filters.mode);
    if (filters.source !== "all") p.set("src", filters.source);
    if (filters.country && filters.country !== "all") p.set("country", filters.country);
    if (filters.fee !== "all") p.set("fee", filters.fee);
    if (filters.team !== "all") p.set("team", filters.team);
    if (filters.closingSoon) p.set("soon", "1");
    if (filters.hasPrize) p.set("prize", "1");
    if (filters.dateWindow && filters.dateWindow !== "all") p.set("win", filters.dateWindow);
    if (filters.dateFrom) p.set("from", filters.dateFrom);
    if (filters.dateTo) p.set("to", filters.dateTo);
    if (filters.sort !== "nearest") p.set("sort", filters.sort);
    if (filters.radius) p.set("r", filters.radius);
    if (filters.q.trim()) p.set("q", filters.q.trim());
    if (view === "map") p.set("view", "map");
    if (mapBounds) {
      p.set(
        "bbox",
        [mapBounds.south, mapBounds.west, mapBounds.north, mapBounds.east]
          .map((n) => n.toFixed(3))
          .join(",")
      );
    }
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
