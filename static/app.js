/* EventScout Frontend — Vanilla JS Client */

(() => {
  "use strict";

  const CATEGORY_LABELS = {
    all: "All",
    hackathon: "Hackathon",
    paper_presentation: "Paper Presentation",
    conference: "Conference",
    workshop: "Workshop",
    meetup: "Meetup",
    ctf: "CTF & Security",
    case_challenge: "Case Challenge",
    fellowship: "Fellowship",
    ideathon: "Ideathon",
    competition: "Competition",
  };

  const CATEGORY_COLORS = {
    hackathon: "#0d5c54",
    paper_presentation: "#b34919",
    conference: "#1d4973",
    workshop: "#8c7410",
    meetup: "#1e5470",
    ctf: "#8c2323",
    case_challenge: "#513582",
    fellowship: "#245c3f",
    ideathon: "#752a48",
    competition: "#4a5261",
  };

  const SOURCE_LABELS = {
    unstop: "Unstop",
    devfolio: "Devfolio",
    devpost: "Devpost",
    mlh: "MLH",
    hackerearth: "HackerEarth",
    luma: "Luma",
    dev_events: "Dev.events",
    gdg: "GDG",
    cncf: "CNCF",
    codeforces: "Codeforces",
    wikicfp: "WikiCFP",
    confs_tech: "Confs.tech",
  };

  const MODE_LABELS = {
    offline: "In-Person",
    hybrid: "Hybrid",
    online: "Online",
  };

  const DEFAULT_LOCATION = {
    label: "Bengaluru, India",
    lat: 12.9716,
    lng: 77.5946,
    kind: "default", // default | gps | manual | ip
  };

  const STORAGE_LOC_KEY = "eventscout_location_v1";
  const STORAGE_SAVED_KEY = "eventscout_saved_v1";

  const state = {
    location: loadSavedLocation() || { ...DEFAULT_LOCATION },
    category: "all",
    mode: "all",
    source: "all",
    fee: "all",
    team: "all",
    closingSoon: false,
    sort: "nearest",
    radius: "",
    q: "",
    view: "list", // "list" | "map"
    visibleLocal: 24,
    visibleOnline: 12,
    savedOnly: false,
    savedIds: loadSavedIds(),
    events: [],
    nearestEvent: null,
    countsByCategory: {},
    total: 0,
    presetCities: [],
    activeDetailEvent: null,
    map: null,
    mapMarkersLayer: null,
    mapRouteLine: null,
    markerByEventId: new Map(),
    fullMap: null,
    fullClusterLayer: null,
    pollTimer: null,
    gpsBannerDismissed: false,
    dataMode: "auto", // "api" | "static"
    staticEventsCache: null,
    staticEventsGeneratedAt: null,
    resyncedForStamp: null,
    staticDescriptionsCache: null,
    staticStatusCache: null,
    knownPlaces: {},
    countryCentroids: {},
    pendingDeepLinkEventId: null,
  };

  // --- Helpers ---
  function $(id) {
    return document.getElementById(id);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDistance(km, precision) {
    if (km == null || Number.isNaN(Number(km))) return "Online";
    const val = Number(km);
    if (precision === "city" && val < 1.5) return "In your city";
    let txt;
    if (val < 1) txt = `${Math.max(100, Math.round(val * 1000))} m`;
    else if (val < 10) txt = `${val.toFixed(1)} km`;
    else txt = `${Math.round(val).toLocaleString()} km`;
    if (precision === "country") return `~${txt}`;
    return txt;
  }

  function relativeTime(isoStr) {
    if (!isoStr) return "never";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return isoStr;
    const diffSec = Math.round((Date.now() - dt.getTime()) / 1000);
    if (diffSec < 60) return "just now";
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
    if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
    return `${Math.floor(diffSec / 86400)}d ago`;
  }

  function formatTimeUntil(isoStr) {
    if (!isoStr) return "scheduled";
    const dt = new Date(isoStr);
    const diffMin = Math.round((dt.getTime() - Date.now()) / 60000);
    if (diffMin <= 0) return "due shortly";
    if (diffMin < 60) return `in ${diffMin} min`;
    const h = Math.floor(diffMin / 60);
    const m = diffMin % 60;
    return m ? `in ${h}h ${m}m` : `in ${h}h`;
  }

  function loadSavedLocation() {
    try {
      const raw = localStorage.getItem(STORAGE_LOC_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (typeof parsed.lat === "number" && typeof parsed.lng === "number" && parsed.label) {
        return parsed;
      }
    } catch (_) {}
    return null;
  }

  function persistLocation(loc) {
    try {
      localStorage.setItem(STORAGE_LOC_KEY, JSON.stringify(loc));
    } catch (_) {}
  }

  function loadSavedIds() {
    try {
      const raw = localStorage.getItem(STORAGE_SAVED_KEY);
      if (!raw) return new Set();
      return new Set(JSON.parse(raw));
    } catch (_) {
      return new Set();
    }
  }

  function persistSavedIds() {
    try {
      localStorage.setItem(STORAGE_SAVED_KEY, JSON.stringify(Array.from(state.savedIds)));
    } catch (_) {}
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.hidden = true;
    }, 3000);
  }

  // --- Location Management ---
  function updateLocationUI() {
    $("header-location-label").textContent = state.location.label;
    const metaMap = {
      gps: "Live GPS · Change",
      manual: "Selected · Change",
      ip: "Approx. IP · Change",
      default: "Default · Change",
    };
    $("header-location-meta").textContent = metaMap[state.location.kind] || "Change";

    const banner = $("gps-banner");
    if (state.location.kind === "default" && !state.gpsBannerDismissed) {
      $("gps-banner-text").textContent = `Showing distances from ${state.location.label} (default).`;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  }

  function setActiveLocation(loc, announce = true) {
    state.location = loc;
    persistLocation(loc);
    updateLocationUI();
    fetchEvents();
    if (announce) {
      showToast(`Location set to ${loc.label}`);
    }
  }

  function requestBrowserGps(showFeedbackInModal = false) {
    const statusEl = $("location-modal-status");
    if (!navigator.geolocation) {
      const msg = "Browser GPS is unavailable. Choose a city below.";
      if (showFeedbackInModal) {
        statusEl.textContent = msg;
        statusEl.className = "location-status error";
      } else {
        showToast(msg);
      }
      return;
    }

    if (showFeedbackInModal) {
      statusEl.textContent = "Requesting your current location…";
      statusEl.className = "location-status";
    }

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lng = Number(pos.coords.longitude.toFixed(5));
        let label = `${lat.toFixed(2)}°, ${lng.toFixed(2)}°`;
        // Try matching closest preset city for a friendly label if within 60km
        const closest = findClosestPreset(lat, lng);
        if (closest && closest.km <= 60) {
          label = `Near ${closest.city.name}`;
        }
        setActiveLocation({ lat, lng, label, kind: "gps" }, true);
        if (showFeedbackInModal) {
          statusEl.textContent = `GPS locked: ${label}`;
          closeModals();
        }
      },
      (err) => {
        const msg =
          err && err.code === 1
            ? "Location permission denied. Pick your city manually."
            : "Could not read GPS coordinates. Pick your city manually.";
        if (showFeedbackInModal) {
          statusEl.textContent = msg;
          statusEl.className = "location-status error";
        }
        updateLocationUI();
      },
      { enableHighAccuracy: false, timeout: 6500, maximumAge: 300000 }
    );
  }

  function approxKm(lat1, lng1, lat2, lng2) {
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

  function findClosestPreset(lat, lng) {
    let best = null;
    for (const c of state.presetCities) {
      const km = approxKm(lat, lng, c.lat, c.lng);
      if (!best || km < best.km) best = { city: c, km };
    }
    return best;
  }

  async function detectIpLocation() {
    const statusEl = $("location-modal-status");
    statusEl.textContent = "Estimating approximate city from IP…";
    statusEl.className = "location-status";
    try {
      let data = null;
      if (state.dataMode === "api") {
        const res = await fetch("/api/detect-location");
        if (res.ok) data = await res.json();
      } else {
        const res = await fetch("https://ipwho.is/");
        if (res.ok) {
          const raw = await res.json();
          if (raw.success && raw.latitude != null) {
            const city = raw.city || raw.region || raw.country || "Unknown";
            const country = raw.country || "";
            data = {
              latitude: Number(raw.latitude),
              longitude: Number(raw.longitude),
              display_name: country && country !== city ? `${city}, ${country}` : city,
            };
          }
        }
      }
      if (!data) throw new Error("IP location unavailable");
      setActiveLocation({
        lat: data.latitude,
        lng: data.longitude,
        label: data.display_name,
        kind: "ip",
      });
      closeModals();
    } catch (_) {
      statusEl.textContent = "Could not detect IP location. Please type your city below.";
      statusEl.className = "location-status error";
    }
  }

  function renderPresetCities(cities) {
    state.presetCities = cities || [];
    const wrap = $("preset-cities");
    wrap.innerHTML = state.presetCities
      .map(
        (c) =>
          `<button type="button" class="preset-city-btn" data-lat="${c.lat}" data-lng="${c.lng}" data-name="${escapeHtml(
            c.name + (c.country && c.country !== c.name ? ", " + c.country : "")
          )}">${escapeHtml(c.name)}</button>`
      )
      .join("");
    wrap.querySelectorAll(".preset-city-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        setActiveLocation({
          lat: parseFloat(btn.dataset.lat),
          lng: parseFloat(btn.dataset.lng),
          label: btn.dataset.name,
          kind: "manual",
        });
        closeModals();
      });
    });
  }

  async function loadPresetCities() {
    try {
      if (state.dataMode === "api") {
        const res = await fetch("/api/cities");
        if (res.ok) {
          const data = await res.json();
          renderPresetCities(data.cities || []);
          return;
        }
      }
      const res = await fetch("/static/data/cities.json", { cache: "no-cache" });
      if (!res.ok) return;
      const data = await res.json();
      state.knownPlaces = data.places || {};
      state.countryCentroids = data.countries || {};
      renderPresetCities(data.cities || []);
    } catch (_) {}
  }

  // --- Map ---
  function initMapIfReady() {
    if (state.map) return true;
    const container = $("hero-map");
    if (!container || typeof window.L === "undefined") {
      return false;
    }
    try {
      const map = L.map(container, {
        zoomControl: true,
        scrollWheelZoom: false,
        attributionControl: false,
      }).setView([state.location.lat, state.location.lng], 6);

      const tiles = L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 16,
          attribution: "Tiles &copy; Esri",
        }
      );
      tiles.on("tileerror", () => {
        // Only show fallback notice if the base layer never loaded at all
        if (!map._eventscoutTileOk) {
          $("map-fallback").hidden = false;
        }
      });
      tiles.on("tileload", () => {
        map._eventscoutTileOk = true;
        $("map-fallback").hidden = true;
      });
      tiles.addTo(map);
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 16,
          pane: "overlayPane",
        }
      ).addTo(map);

      state.map = map;
      state.mapMarkersLayer = L.layerGroup().addTo(map);
      return true;
    } catch (_) {
      $("map-fallback").hidden = false;
      return false;
    }
  }

  function updateMap() {
    if (!initMapIfReady()) return;
    const map = state.map;
    const layer = state.mapMarkersLayer;
    layer.clearLayers();
    state.markerByEventId.clear();

    const uLat = state.location.lat;
    const uLng = state.location.lng;

    // User location marker
    const userIcon = L.divIcon({
      className: "",
      html: `<div class="user-marker-dot" title="Your location"></div>`,
      iconSize: [14, 14],
      iconAnchor: [7, 7],
    });
    L.marker([uLat, uLng], { icon: userIcon, zIndexOffset: 1000 })
      .bindPopup(`<strong>Your location</strong><br/>${escapeHtml(state.location.label)}`)
      .addTo(layer);

    const nearest = state.nearestEvent;
    const geoEvents = state.events.filter(
      (e) => e.latitude != null && e.longitude != null && e.mode !== "online"
    );
    if (nearest && nearest.latitude != null && !geoEvents.some((e) => e.id === nearest.id)) {
      geoEvents.unshift(nearest);
    }

    // Dashed connector line to nearest event
    if (nearest && nearest.latitude != null && nearest.longitude != null && nearest.mode !== "online") {
      L.polyline(
        [
          [uLat, uLng],
          [nearest.latitude, nearest.longitude],
        ],
        {
          color: "#b34919",
          weight: 2,
          dashArray: "5, 6",
          opacity: 0.72,
        }
      ).addTo(layer);
    }

    geoEvents.slice(0, 60).forEach((ev) => {
      const isNearest = nearest && ev.id === nearest.id;
      const color = CATEGORY_COLORS[ev.category] || "#0d5c54";
      const icon = L.divIcon({
        className: "",
        html: `<div class="event-marker-dot ${isNearest ? "nearest" : ""}" style="background:${
          isNearest ? "#b34919" : color
        }"></div>`,
        iconSize: isNearest ? [18, 18] : [13, 13],
        iconAnchor: isNearest ? [9, 9] : [6.5, 6.5],
      });

      const marker = L.marker([ev.latitude, ev.longitude], {
        icon,
        zIndexOffset: isNearest ? 900 : 100,
      }).addTo(layer);

      const popupHtml = `
        <div class="popup-cat">${escapeHtml(CATEGORY_LABELS[ev.category] || ev.category)}${
        isNearest ? " · Nearest" : ""
      }</div>
        <div class="popup-title">${escapeHtml(ev.title)}</div>
        <div class="popup-meta">${escapeHtml(formatDistance(ev.distance_km, ev.geo_precision))} · ${escapeHtml(
        ev.city || ev.location_display
      )}</div>
        <div class="popup-summary">${escapeHtml(ev.summary.slice(0, 145))}${
        ev.summary.length > 145 ? "…" : ""
      }</div>
        <button type="button" class="popup-btn" data-open-id="${ev.id}">Read full brief</button>
      `;
      marker.bindPopup(popupHtml, { maxWidth: 265 });
      marker.on("popupopen", (pe) => {
        const btn = pe.popup.getElement()?.querySelector("[data-open-id]");
        if (btn) {
          btn.addEventListener("click", () => openEventDetail(Number(btn.dataset.openId)));
        }
      });
      state.markerByEventId.set(ev.id, marker);
    });

    // Fit bounds cleanly around user + nearest event (or nearby events)
    if (nearest && nearest.latitude != null && nearest.longitude != null && nearest.mode !== "online") {
      const bounds = L.latLngBounds([
        [uLat, uLng],
        [nearest.latitude, nearest.longitude],
      ]);
      // Include up to 2 more close events if they're within a reasonable zoom spread
      geoEvents.slice(0, 4).forEach((e) => {
        if (e.distance_km != null && e.distance_km < Math.max(400, (nearest.distance_km || 0) * 2.5)) {
          bounds.extend([e.latitude, e.longitude]);
        }
      });
      map.fitBounds(bounds, { padding: [38, 38], maxZoom: 12 });
    } else {
      map.setView([uLat, uLng], 5);
    }
    setTimeout(() => map.invalidateSize(), 120);
  }

  // --- Client-Side Query Engine (used on Cloudflare Pages / static mode) ---
  function todayUtcDate() {
    const now = new Date();
    return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  }

  function todayUtcIso() {
    return todayUtcDate().toISOString().slice(0, 10);
  }

  function isExpiredEvent(ev) {
    const dates = [ev.end_date, ev.start_date, ev.deadline_date]
      .filter(Boolean)
      .map((d) => String(d).slice(0, 10));
    if (!dates.length) return false;
    dates.sort();
    return dates[dates.length - 1] < todayUtcIso();
  }

  function isSoloEvent(ev) {
    const ts = String(ev.team_size || "").toLowerCase();
    return ts.includes("individual") || ts.trim() === "1" || ts.startsWith("1–") || ts.startsWith("1-");
  }

  function getUrgencyBadge(ev) {
    const raw = ev.deadline_date || ev.start_date || ev.end_date;
    if (!raw) return null;
    const match = String(raw).match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!match) return null;
    const target = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
    const days = Math.round((target - todayUtcDate()) / 86400000);
    if (days < 0 || days > 7) return null;
    if (days === 0) return { label: "Today", urgent: true };
    if (days === 1) return { label: "1d left", urgent: true };
    if (days <= 3) return { label: `${days}d left`, urgent: true };
    return { label: `${days}d left`, urgent: false };
  }

  function isClosingSoonEvent(ev) {
    return Boolean(getUrgencyBadge(ev));
  }

  function syncUrlFromState() {
    try {
      const p = new URLSearchParams();
      if (state.category !== "all") p.set("cat", state.category);
      if (state.mode !== "all") p.set("mode", state.mode);
      if (state.source !== "all") p.set("src", state.source);
      if (state.fee !== "all") p.set("fee", state.fee);
      if (state.team !== "all") p.set("team", state.team);
      if (state.closingSoon) p.set("soon", "1");
      if (state.sort !== "nearest") p.set("sort", state.sort);
      if (state.radius) p.set("r", state.radius);
      if (state.q.trim()) p.set("q", state.q.trim());
      if (state.view === "map") p.set("view", "map");
      if (state.location.kind !== "default") {
        p.set("city", state.location.label);
        p.set("lat", String(Number(state.location.lat.toFixed(4))));
        p.set("lng", String(Number(state.location.lng.toFixed(4))));
      }
      if (state.activeDetailEvent && !$("detail-drawer").hidden) {
        p.set("event", String(state.activeDetailEvent.id));
      }
      const qs = p.toString();
      const target = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
      window.history.replaceState(null, "", target);
    } catch (_) {}
  }

  function hydrateStateFromUrl() {
    const p = new URLSearchParams(window.location.search);
    if (![...p.keys()].length) return false;

    let hasUrlLoc = false;
    if (p.get("cat") && CATEGORY_LABELS[p.get("cat")]) state.category = p.get("cat");
    if (["all", "offline", "hybrid", "online"].includes(p.get("mode"))) state.mode = p.get("mode");
    if (p.get("src") && (p.get("src") === "all" || SOURCE_LABELS[p.get("src")])) {
      state.source = p.get("src");
    }
    if (["all", "free", "paid"].includes(p.get("fee"))) state.fee = p.get("fee");
    if (["all", "solo", "team"].includes(p.get("team"))) state.team = p.get("team");
    if (p.get("soon") === "1") state.closingSoon = true;
    if (["nearest", "soonest", "popular", "newest"].includes(p.get("sort"))) state.sort = p.get("sort");
    if (p.get("r") && !Number.isNaN(Number(p.get("r")))) state.radius = p.get("r");
    if (p.get("q")) state.q = p.get("q");
    if (p.get("view") === "map") state.view = "map";

    const lat = Number(p.get("lat"));
    const lng = Number(p.get("lng"));
    if (p.has("lat") && p.has("lng") && !Number.isNaN(lat) && !Number.isNaN(lng)) {
      state.location = {
        lat,
        lng,
        label: p.get("city") || `${lat.toFixed(2)}°, ${lng.toFixed(2)}°`,
        kind: "manual",
      };
      hasUrlLoc = true;
    }
    if (p.get("event") && !Number.isNaN(Number(p.get("event")))) {
      state.pendingDeepLinkEventId = Number(p.get("event"));
    }

    // Reflect hydrated state in controls
    $("search-input").value = state.q;
    $("search-clear-btn").hidden = !state.q;
    $("mode-select").value = state.mode;
    $("radius-select").value = state.radius;
    $("sort-select").value = state.sort;
    $("source-select").value = state.source;
    $("fee-select").value = state.fee;
    $("team-select").value = state.team;
    $("closing-soon-btn").classList.toggle("active", state.closingSoon);
    $("closing-soon-btn").setAttribute("aria-pressed", String(state.closingSoon));
    updateFilterControlsUI();
    return hasUrlLoc;
  }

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

  function queryStaticEvents(rawEvents) {
    const uLat = state.location.lat;
    const uLng = state.location.lng;

    const allEvents = rawEvents
      .filter((ev) => !isExpiredEvent(ev))
      .map((ev) => {
        const hasCoords = ev.latitude != null && ev.longitude != null && ev.mode !== "online";
        const dist = hasCoords ? Math.round(approxKm(uLat, uLng, Number(ev.latitude), Number(ev.longitude)) * 10) / 10 : null;
        return { ...ev, distance_km: dist };
      });

    const pickNearest = (list) => {
      let cands = list.filter(
        (ev) => ev.distance_km != null && (ev.mode === "offline" || ev.mode === "hybrid") && (ev.geo_precision === "venue" || ev.geo_precision === "city")
      );
      if (!cands.length) cands = list.filter((ev) => ev.distance_km != null);
      cands.sort((a, b) => a.distance_km - b.distance_km || compareSoonest(a, b));
      return cands[0] || null;
    };

    const nearestOverall = pickNearest(allEvents);
    const qTokens = state.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const maxDist = state.radius ? Number(state.radius) : null;

    const matchesNonCategory = (ev) => {
      if (state.mode !== "all" && ev.mode !== state.mode) return false;
      if (state.source !== "all" && ev.source !== state.source) return false;
      if (state.fee === "free" && ev.is_paid !== false) return false;
      if (state.fee === "paid" && ev.is_paid !== true) return false;
      if (state.team === "solo" && !isSoloEvent(ev)) return false;
      if (state.team === "team" && (!ev.team_size || isSoloEvent(ev))) return false;
      if (state.closingSoon && !isClosingSoonEvent(ev)) return false;
      if (maxDist != null && state.mode !== "online" && ev.mode !== "online") {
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

    const filtered = state.category === "all"
      ? baseMatches.slice()
      : baseMatches.filter((ev) => ev.category === state.category);

    const nearestInFilter = pickNearest(filtered);

    if (state.sort === "nearest") {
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
    } else if (state.sort === "soonest") {
      filtered.sort((a, b) => compareSoonest(a, b) || (a.distance_km ?? 999999) - (b.distance_km ?? 999999));
    } else if (state.sort === "popular") {
      filtered.sort((a, b) => (b.registrations_count || 0) - (a.registrations_count || 0) || (a.distance_km ?? 999999) - (b.distance_km ?? 999999));
    } else if (state.sort === "newest") {
      filtered.sort((a, b) => String(b.collected_at || "").localeCompare(String(a.collected_at || "")) || (b.id - a.id));
    }

    return {
      nearest_event: nearestInFilter || nearestOverall,
      nearest_overall: nearestOverall,
      nearest_is_filtered: Boolean(nearestInFilter && (state.category !== "all" || qTokens.length)),
      events: filtered,
      total: filtered.length,
      counts_by_category: countsByCategory,
    };
  }

  async function ensureStaticEvents(forceReload = false) {
    if (!forceReload && state.staticEventsCache) return state.staticEventsCache;
    const res = await fetch("/static/data/events.json", {
      cache: forceReload ? "reload" : "no-cache",
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const payload = await res.json();
    state.staticEventsCache = payload.events || [];
    state.staticEventsGeneratedAt = payload.generated_at || null;
    return state.staticEventsCache;
  }

  async function ensureStaticDescriptions(forceReload = false) {
    if (!forceReload && state.staticDescriptionsCache) return state.staticDescriptionsCache;
    try {
      const res = await fetch("/static/data/descriptions.json", {
        cache: forceReload ? "reload" : "no-cache",
      });
      if (!res.ok) return {};
      const payload = await res.json();
      state.staticDescriptionsCache = payload.descriptions || {};
      return state.staticDescriptionsCache;
    } catch (_) {
      return {};
    }
  }

  // --- Full-Screen Clustered Map ---
  function initFullMapIfReady() {
    if (state.fullMap) return true;
    const el = $("full-map");
    if (!el || typeof window.L === "undefined") return false;
    try {
      const map = L.map(el, {
        zoomControl: true,
        scrollWheelZoom: true,
        attributionControl: false,
      }).setView([state.location.lat, state.location.lng], 5);

      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 16, attribution: "Tiles &copy; Esri" }
      ).addTo(map);
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 16, pane: "overlayPane" }
      ).addTo(map);

      const clusterLayer =
        typeof L.markerClusterGroup === "function"
          ? L.markerClusterGroup({ maxClusterRadius: 46, showCoverageOnHover: false })
          : L.layerGroup();
      clusterLayer.addTo(map);

      state.fullMap = map;
      state.fullClusterLayer = clusterLayer;
      return true;
    } catch (_) {
      return false;
    }
  }

  function updateFullMap(fitBoundsFlag = false) {
    if (state.view !== "map") return;
    if (!initFullMapIfReady()) return;
    const map = state.fullMap;
    const layer = state.fullClusterLayer;
    layer.clearLayers();

    const uLat = state.location.lat;
    const uLng = state.location.lng;

    let visibleList = state.events;
    if (state.savedOnly) {
      visibleList = visibleList.filter((e) => state.savedIds.has(e.id));
    }
    const geoEvents = visibleList.filter(
      (e) => e.latitude != null && e.longitude != null && e.mode !== "online"
    );

    const bounds = L.latLngBounds([[uLat, uLng]]);
    const userIcon = L.divIcon({
      className: "",
      html: `<div class="user-marker-dot" title="Your location"></div>`,
      iconSize: [14, 14],
      iconAnchor: [7, 7],
    });
    L.marker([uLat, uLng], { icon: userIcon, zIndexOffset: 1000 })
      .bindPopup(`<strong>Your location</strong><br/>${escapeHtml(state.location.label)}`)
      .addTo(layer);

    geoEvents.forEach((ev) => {
      const isNearest = state.nearestEvent && ev.id === state.nearestEvent.id;
      const color = CATEGORY_COLORS[ev.category] || "#0d5c54";
      const icon = L.divIcon({
        className: "",
        html: `<div class="event-marker-dot ${isNearest ? "nearest" : ""}" style="background:${
          isNearest ? "#b34919" : color
        }"></div>`,
        iconSize: isNearest ? [18, 18] : [13, 13],
        iconAnchor: isNearest ? [9, 9] : [6.5, 6.5],
      });
      const marker = L.marker([ev.latitude, ev.longitude], { icon });
      const urgency = getUrgencyBadge(ev);
      const popupHtml = `
        <div class="popup-cat">${escapeHtml(CATEGORY_LABELS[ev.category] || ev.category)}${
        urgency ? ` · ${escapeHtml(urgency.label)}` : ""
      }</div>
        <div class="popup-title">${escapeHtml(ev.title)}</div>
        <div class="popup-meta">${escapeHtml(formatDistance(ev.distance_km, ev.geo_precision))} · ${escapeHtml(
        ev.city || ev.location_display
      )}</div>
        <div class="popup-summary">${escapeHtml(ev.summary.slice(0, 145))}${
        ev.summary.length > 145 ? "…" : ""
      }</div>
        <button type="button" class="popup-btn" data-open-id="${ev.id}">Read full brief</button>
      `;
      marker.bindPopup(popupHtml, { maxWidth: 270 });
      marker.on("popupopen", (pe) => {
        const btn = pe.popup.getElement()?.querySelector("[data-open-id]");
        if (btn) btn.addEventListener("click", () => openEventDetail(Number(btn.dataset.openId)));
      });
      layer.addLayer(marker);
      bounds.extend([ev.latitude, ev.longitude]);
    });

    $("full-map-status").textContent = `Showing ${geoEvents.length} mapped in-person & hybrid events near ${state.location.label}`;
    setTimeout(() => {
      map.invalidateSize();
      if (fitBoundsFlag && geoEvents.length) {
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 11 });
      }
    }, 80);
  }

  function applyViewMode(mode, shouldFit = false) {
    state.view = mode === "map" ? "map" : "list";
    const isMap = state.view === "map";
    $("view-list-btn").classList.toggle("active", !isMap);
    $("view-list-btn").setAttribute("aria-pressed", String(!isMap));
    $("view-map-btn").classList.toggle("active", isMap);
    $("view-map-btn").setAttribute("aria-pressed", String(isMap));
    $("full-map-section").hidden = !isMap;
    $("events-container").hidden = isMap;
    if (isMap) {
      updateFullMap(shouldFit || !state.fullMap);
    }
    syncUrlFromState();
  }

  // --- Data Fetching ---
  async function fetchEvents() {
    const gridLocal = $("events-grid-local");
    if (!state.events.length) {
      gridLocal.innerHTML = Array.from({ length: 6 })
        .map(() => `<div class="skeleton-card"></div>`)
        .join("");
    }

    try {
      let data;
      if (state.dataMode === "api") {
        const params = new URLSearchParams({
          lat: String(state.location.lat),
          lng: String(state.location.lng),
          category: state.category,
          mode: state.mode,
          source: state.source,
          fee: state.fee,
          team: state.team,
          closing_soon: state.closingSoon ? "true" : "false",
          sort: state.sort,
          include_online: "true",
          limit: "1000",
        });
        if (state.q.trim()) params.set("q", state.q.trim());
        if (state.radius) params.set("max_distance_km", state.radius);
        const res = await fetch(`/api/events?${params.toString()}`, { cache: "no-store" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        data = await res.json();
      } else {
        const raw = await ensureStaticEvents(false);
        data = queryStaticEvents(raw);
      }

      state.events = data.events || [];
      state.nearestEvent = data.nearest_event || data.nearest_overall || null;
      state.countsByCategory = data.counts_by_category || {};
      state.total = data.total || 0;

      renderCategoryCounts();
      renderNearestHero(data.nearest_is_filtered);
      renderEventsFeed();
      updateMap();
      updateFullMap(true);
      syncUrlFromState();

      if (state.pendingDeepLinkEventId != null) {
        const targetId = state.pendingDeepLinkEventId;
        state.pendingDeepLinkEventId = null;
        openEventDetail(targetId);
      }
    } catch (err) {
      $("results-summary").textContent = "Unable to load events right now. Please try again.";
      gridLocal.innerHTML = "";
      console.error("Event fetch error:", err);
    }
  }

  async function fetchStatus(updateDrawer = false, forceReload = false) {
    try {
      let status;
      if (state.dataMode === "api") {
        const res = await fetch("/api/status", { cache: "no-store" });
        if (!res.ok) return null;
        status = await res.json();
      } else {
        if (!forceReload && state.staticStatusCache) {
          status = state.staticStatusCache;
        } else {
          const res = await fetch("/static/data/status.json", {
            cache: forceReload ? "reload" : "no-cache",
          });
          if (!res.ok) return null;
          status = await res.json();
          state.staticStatusCache = status;
        }

        // Keep events.json and status.json in sync if a newer snapshot lands mid-rollout
        if (
          !forceReload &&
          state.staticEventsGeneratedAt &&
          status.generated_at &&
          status.generated_at > state.staticEventsGeneratedAt &&
          state.resyncedForStamp !== status.generated_at
        ) {
          state.resyncedForStamp = status.generated_at;
          state.staticDescriptionsCache = null;
          await ensureStaticEvents(true);
          await fetchEvents();
        }
      }

      const syncBtn = $("open-collector-btn");
      const syncLabel = $("header-sync-label");
      if (status.collecting) {
        syncBtn.classList.add("syncing");
        syncLabel.textContent = "Syncing…";
      } else {
        syncBtn.classList.remove("syncing");
        const last = status.last_run?.finished_at || status.generated_at;
        syncLabel.textContent = last ? `Synced ${relativeTime(last)}` : "Auto-Sync";
      }

      const syncStamp = status.last_run?.finished_at || status.generated_at;
      $("footer-last-sync").textContent = syncStamp
        ? `Last sync: ${relativeTime(syncStamp)} · ${status.total_events} active events`
        : `${status.total_events} active events`;

      if (updateDrawer) {
        renderCollectorDrawer(status);
      }
      return status;
    } catch (_) {
      return null;
    }
  }

  // --- Rendering ---
  function renderCategoryCounts() {
    const cats = [
      "all",
      "hackathon",
      "paper_presentation",
      "conference",
      "workshop",
      "meetup",
      "ctf",
      "case_challenge",
      "fellowship",
      "ideathon",
      "competition",
    ];
    cats.forEach((c) => {
      const cnt = state.countsByCategory[c] || 0;
      const el = $(`count-${c}`);
      if (el) {
        el.textContent = String(cnt);
        const tab = el.closest(".cat-tab");
        if (tab && c !== "all") {
          tab.hidden = false;
          tab.classList.toggle("is-empty", cnt === 0 && state.category !== c);
        }
      }
    });
    $("saved-count").textContent = String(state.savedIds.size);
  }

  function countPanelFilters() {
    let n = 0;
    if (state.mode !== "all") n += 1;
    if (state.radius !== "" && state.mode !== "online") n += 1;
    if (state.source !== "all") n += 1;
    if (state.fee !== "all") n += 1;
    if (state.team !== "all") n += 1;
    if (state.closingSoon) n += 1;
    return n;
  }

  function updateFilterControlsUI() {
    const hasQuery = Boolean(state.q.trim() || $("search-input").value);
    const kbd = $("search-kbd");
    if (kbd) kbd.hidden = hasQuery;
    $("search-clear-btn").hidden = !hasQuery;

    // Disable distance radius when filtering strictly to online events
    const isOnlineOnly = state.mode === "online";
    $("radius-select").disabled = isOnlineOnly;
    const radiusHint = $("radius-hint");
    if (radiusHint) radiusHint.hidden = !isOnlineOnly;

    // Update Filters button badge
    const panelCount = countPanelFilters();
    const badge = $("filters-badge");
    const trigger = $("toggle-filters-btn");
    if (badge && trigger) {
      badge.hidden = panelCount === 0;
      badge.textContent = String(panelCount);
      trigger.classList.toggle("has-active", panelCount > 0);
    }

    // Update category tab active state
    document.querySelectorAll(".cat-tab").forEach((t) => {
      const active = t.dataset.category === state.category;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", String(active));
    });
  }

  function renderActiveFilterChips(visibleCount) {
    const bar = $("active-filters-bar");
    const list = $("active-chips-list");
    const resetBtn = $("reset-filters-btn");
    const panelSummary = $("panel-match-summary");

    if (panelSummary) {
      panelSummary.textContent = `Showing ${visibleCount} matching ${visibleCount === 1 ? "event" : "events"}`;
    }

    const chips = [];
    if (state.q.trim()) {
      chips.push({ key: "q", label: `“${state.q.trim()}”` });
    }
    if (state.category !== "all") {
      chips.push({ key: "category", label: CATEGORY_LABELS[state.category] || state.category });
    }
    if (state.mode !== "all") {
      chips.push({ key: "mode", label: MODE_LABELS[state.mode] || state.mode });
    }
    if (state.radius !== "" && state.mode !== "online") {
      chips.push({ key: "radius", label: `Within ${Number(state.radius).toLocaleString()} km` });
    }
    if (state.source !== "all") {
      chips.push({ key: "source", label: `Source: ${SOURCE_LABELS[state.source] || state.source}` });
    }
    if (state.fee !== "all") {
      chips.push({ key: "fee", label: state.fee === "free" ? "Free" : "Paid" });
    }
    if (state.team !== "all") {
      chips.push({ key: "team", label: state.team === "solo" ? "Solo" : "Team" });
    }
    if (state.closingSoon) {
      chips.push({ key: "closingSoon", label: "Closing soon" });
    }
    if (state.savedOnly) {
      chips.push({ key: "savedOnly", label: "Saved only" });
    }

    if (bar && list) {
      bar.hidden = chips.length === 0;
      list.innerHTML = chips
        .map(
          (c) => `
        <span class="active-chip">
          <span>${escapeHtml(c.label)}</span>
          <button type="button" class="active-chip-remove" data-remove-filter="${escapeHtml(c.key)}" aria-label="Remove ${escapeHtml(c.label)} filter">×</button>
        </span>
      `
        )
        .join("");
    }
    if (resetBtn) resetBtn.hidden = chips.length === 0;
  }

  function removeSingleFilter(key) {
    if (key === "q") {
      state.q = "";
      $("search-input").value = "";
    } else if (key === "category") {
      state.category = "all";
    } else if (key === "mode") {
      state.mode = "all";
      $("mode-select").value = "all";
    } else if (key === "radius") {
      state.radius = "";
      $("radius-select").value = "";
    } else if (key === "source") {
      state.source = "all";
      $("source-select").value = "all";
    } else if (key === "fee") {
      state.fee = "all";
      $("fee-select").value = "all";
    } else if (key === "team") {
      state.team = "all";
      $("team-select").value = "all";
    } else if (key === "closingSoon") {
      state.closingSoon = false;
      $("closing-soon-btn").classList.remove("active");
      $("closing-soon-btn").setAttribute("aria-pressed", "false");
    } else if (key === "savedOnly") {
      state.savedOnly = false;
      $("saved-toggle-btn").classList.remove("active");
      $("saved-toggle-btn").setAttribute("aria-pressed", "false");
      resetPagination();
      updateFilterControlsUI();
      renderEventsFeed();
      updateFullMap(true);
      return;
    }
    resetPagination();
    updateFilterControlsUI();
    fetchEvents();
  }

  function renderNearestHero(isFiltered) {
    const ev = state.nearestEvent;
    const eyebrow = $("nearest-eyebrow");
    const scopeNote = $("nearest-scope-note");
    const titleEl = $("nearest-title");
    const distEl = $("nearest-distance");
    const catEl = $("nearest-category");
    const modeEl = $("nearest-mode");
    const dateEl = $("nearest-date");
    const sumEl = $("nearest-summary");
    const venueLine = $("nearest-venue-line");
    const openLink = $("nearest-open-link");
    const briefBtn = $("nearest-brief-btn");
    const mapBtn = $("nearest-map-btn");

    if (!ev) {
      eyebrow.textContent = `Nearest to ${state.location.label}`;
      scopeNote.textContent = "Waiting for collected events";
      titleEl.textContent = "No nearby events collected yet";
      distEl.textContent = "—";
      catEl.textContent = "Syncing";
      modeEl.textContent = "";
      dateEl.textContent = "";
      sumEl.textContent =
        "The autonomous collector is gathering upcoming hackathons, paper presentations, workshops, and conferences. Events will appear here automatically.";
      venueLine.textContent = "";
      openLink.hidden = true;
      briefBtn.hidden = true;
      mapBtn.hidden = true;
      return;
    }

    const catName = CATEGORY_LABELS[ev.category] || ev.category;
    eyebrow.textContent = isFiltered
      ? `Nearest ${catName} to ${state.location.label}`
      : `Nearest Event to ${state.location.label}`;
    scopeNote.textContent = `Via ${SOURCE_LABELS[ev.source] || ev.source}`;

    titleEl.textContent = ev.title;
    if (ev.distance_km != null && ev.mode !== "online") {
      const dfmt = formatDistance(ev.distance_km, ev.geo_precision);
      distEl.textContent = dfmt === "In your city" ? dfmt : `${dfmt} away`;
    } else {
      distEl.textContent = "Online";
    }
    catEl.textContent = catName;
    catEl.dataset.cat = ev.category;
    modeEl.textContent = MODE_LABELS[ev.mode] || ev.mode;
    dateEl.textContent = ev.date_display || (ev.deadline_date ? `Due ${ev.deadline_date.slice(0, 10)}` : "");
    sumEl.textContent = ev.summary;

    const metaParts = [];
    if (ev.location_display) metaParts.push(`<span class="venue-item">${escapeHtml(ev.location_display)}</span>`);
    if (ev.organizer) metaParts.push(`<span class="venue-item">Hosted by ${escapeHtml(ev.organizer)}</span>`);
    if (ev.prize_text) metaParts.push(`<span class="venue-item">Prize: <strong>${escapeHtml(ev.prize_text)}</strong></span>`);
    venueLine.innerHTML = metaParts.join("");

    openLink.href = ev.url;
    openLink.hidden = false;
    briefBtn.hidden = false;
    briefBtn.onclick = () => openEventDetail(ev.id);

    mapBtn.hidden = !(ev.latitude != null && ev.longitude != null && ev.mode !== "online");
    mapBtn.onclick = () => {
      if (state.map && ev.latitude != null && ev.longitude != null) {
        state.map.setView([ev.latitude, ev.longitude], 11, { animate: true });
        const marker = state.markerByEventId.get(ev.id);
        if (marker) marker.openPopup();
        $("hero-map").scrollIntoView({ behavior: "smooth", block: "center" });
      }
    };
  }

  function renderEventCard(ev) {
    const isSaved = state.savedIds.has(ev.id);
    const isNearest = state.nearestEvent && ev.id === state.nearestEvent.id && ev.mode !== "online";
    const catName = CATEGORY_LABELS[ev.category] || ev.category;
    const modeName = MODE_LABELS[ev.mode] || ev.mode;
    const srcName = SOURCE_LABELS[ev.source] || ev.source;
    const distText =
      ev.mode === "online"
        ? "Online"
        : ev.distance_km != null
        ? formatDistance(ev.distance_km, ev.geo_precision)
        : "Location TBA";

    const facts = [];
    if (ev.date_display) {
      facts.push(`<span class="card-fact">${escapeHtml(ev.date_display)}</span>`);
    } else if (ev.deadline_date) {
      facts.push(`<span class="card-fact">Due ${escapeHtml(ev.deadline_date.slice(0, 10))}</span>`);
    }
    if (ev.mode !== "online" && ev.location_display) {
      facts.push(`<span class="card-fact">${escapeHtml(ev.location_display)}</span>`);
    }
    if (ev.prize_text) {
      facts.push(`<span class="card-fact prize">${escapeHtml(ev.prize_text)}</span>`);
    } else if (ev.team_size) {
      facts.push(`<span class="card-fact">${escapeHtml(ev.team_size)}</span>`);
    }

    const urgency = getUrgencyBadge(ev);
    const urgencyHtml = urgency
      ? `<span class="urgency-badge ${urgency.urgent ? "urgent" : ""}">${escapeHtml(urgency.label)}</span>`
      : "";

    return `
      <article class="event-card ${isNearest ? "is-nearest" : ""}" data-id="${ev.id}">
        <div class="card-top">
          <div class="card-top-left">
            <span class="cat-badge" data-cat="${escapeHtml(ev.category)}">${escapeHtml(catName)}</span>
            <span class="mode-tag">${escapeHtml(modeName)}</span>
            ${urgencyHtml}
          </div>
          <span class="card-distance ${ev.mode === "online" ? "online" : ""}" title="${
            ev.geo_precision === "country" ? "Approximate country-level distance" : "Distance from your current location"
          }">${escapeHtml(distText)}</span>
        </div>

        <h3 class="card-title">
          <a href="${escapeHtml(ev.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(ev.title)}</a>
        </h3>
        ${ev.organizer ? `<p class="card-org">${escapeHtml(ev.organizer)}</p>` : `<p class="card-org">&nbsp;</p>`}

        <p class="card-summary">${escapeHtml(ev.summary)}</p>

        <div class="card-facts">
          ${facts.length ? facts.join("") : `<span class="card-fact">Open for registration</span>`}
        </div>

        <div class="card-footer">
          <span class="source-label">${escapeHtml(srcName)}</span>
          <div class="card-actions">
            <button
              type="button"
              class="card-icon-btn ${isSaved ? "saved" : ""}"
              data-save-id="${ev.id}"
              aria-label="${isSaved ? "Remove from saved" : "Save event"}"
              aria-pressed="${isSaved}"
              title="${isSaved ? "Saved" : "Save event"}"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="${
                isSaved ? "currentColor" : "none"
              }" stroke="currentColor" stroke-width="2" aria-hidden="true">
                <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
              </svg>
            </button>
            <button type="button" class="card-text-btn" data-brief-id="${ev.id}">Brief</button>
            <a class="card-ext-link" href="${escapeHtml(ev.url)}" target="_blank" rel="noopener noreferrer">Open ↗</a>
          </div>
        </div>
      </article>
    `;
  }

  function renderEventsFeed() {
    const localGrid = $("events-grid-local");
    const onlineGrid = $("events-grid-online");
    const divider = $("online-divider");
    const empty = $("empty-state");
    const lmLocalWrap = $("load-more-local-wrap");
    const lmLocalBtn = $("load-more-local-btn");
    const lmOnlineWrap = $("load-more-online-wrap");
    const lmOnlineBtn = $("load-more-online-btn");

    let visible = state.events;
    if (state.savedOnly) {
      visible = visible.filter((e) => state.savedIds.has(e.id));
    }

    updateFilterControlsUI();
    renderActiveFilterChips(visible.length);

    if (!visible.length) {
      localGrid.innerHTML = "";
      onlineGrid.innerHTML = "";
      divider.hidden = true;
      lmLocalWrap.hidden = true;
      lmOnlineWrap.hidden = true;
      empty.hidden = false;
      $("empty-state-text").textContent = state.savedOnly
        ? "Bookmark any event card to keep track of it here."
        : "Try widening the distance radius, switching categories, or clearing your search query.";
      $("results-summary").textContent = state.savedOnly
        ? "0 saved events"
        : "0 matching events";
      return;
    }

    empty.hidden = true;

    const shouldSplitOnline =
      state.sort === "nearest" && state.mode === "all";

    if (shouldSplitOnline) {
      const localEvents = visible.filter((e) => e.mode !== "online");
      const onlineEvents = visible.filter((e) => e.mode === "online");
      const localSlice = localEvents.slice(0, state.visibleLocal);
      const onlineSlice = onlineEvents.slice(0, state.visibleOnline);

      localGrid.innerHTML = localSlice.map(renderEventCard).join("");
      const localRem = localEvents.length - localSlice.length;
      lmLocalWrap.hidden = localRem <= 0;
      if (localRem > 0) lmLocalBtn.textContent = `Show more events (${localRem} remaining)`;

      if (onlineEvents.length > 0 && localEvents.length > 0) {
        divider.hidden = false;
        $("online-divider-label").textContent = `Online & Global Events (${onlineEvents.length}) — open from anywhere`;
        onlineGrid.innerHTML = onlineSlice.map(renderEventCard).join("");
      } else {
        divider.hidden = true;
        onlineGrid.innerHTML = onlineSlice.map(renderEventCard).join("");
      }
      const onlineRem = onlineEvents.length - onlineSlice.length;
      lmOnlineWrap.hidden = onlineRem <= 0;
      if (onlineRem > 0) lmOnlineBtn.textContent = `Show more online events (${onlineRem} remaining)`;

      const distNote = state.radius ? ` within ${state.radius} km` : "";
      $("results-summary").textContent = `Showing ${localEvents.length} in-person/hybrid${distNote} and ${onlineEvents.length} online events, sorted nearest to ${state.location.label}.`;
    } else {
      divider.hidden = true;
      const flatSlice = visible.slice(0, state.visibleLocal);
      localGrid.innerHTML = flatSlice.map(renderEventCard).join("");
      onlineGrid.innerHTML = "";
      lmOnlineWrap.hidden = true;
      const rem = visible.length - flatSlice.length;
      lmLocalWrap.hidden = rem <= 0;
      if (rem > 0) lmLocalBtn.textContent = `Show more events (${rem} remaining)`;
      $("results-summary").textContent = `Showing ${visible.length} ${
        visible.length === 1 ? "event" : "events"
      }${state.savedOnly ? " saved" : ""}.`;
    }

    // Bind card buttons
    document.querySelectorAll("[data-brief-id]").forEach((btn) => {
      btn.addEventListener("click", () => openEventDetail(Number(btn.dataset.briefId)));
    });
    document.querySelectorAll("[data-save-id]").forEach((btn) => {
      btn.addEventListener("click", () => toggleSave(Number(btn.dataset.saveId)));
    });
  }

  function toggleSave(eventId) {
    if (state.savedIds.has(eventId)) {
      state.savedIds.delete(eventId);
      showToast("Removed from saved events");
    } else {
      state.savedIds.add(eventId);
      showToast("Saved event locally");
    }
    persistSavedIds();
    renderCategoryCounts();
    renderEventsFeed();
    if (state.activeDetailEvent && state.activeDetailEvent.id === eventId) {
      $("detail-save-btn").textContent = state.savedIds.has(eventId) ? "Saved" : "Save";
    }
  }

  // --- Detail Drawer ---
  async function openEventDetail(eventId) {
    let ev = state.events.find((e) => e.id === eventId);
    if (!ev && state.nearestEvent?.id === eventId) ev = state.nearestEvent;
    if (state.dataMode === "api") {
      try {
        const res = await fetch(
          `/api/events/${eventId}?lat=${state.location.lat}&lng=${state.location.lng}`
        );
        if (res.ok) ev = await res.json();
      } catch (_) {}
    } else if (ev && !ev.raw_description) {
      const descMap = await ensureStaticDescriptions();
      const loaded = descMap[String(ev.id)];
      if (loaded) ev = { ...ev, raw_description: loaded };
    }
    if (!ev) return;

    state.activeDetailEvent = ev;
    const catName = CATEGORY_LABELS[ev.category] || ev.category;
    const modeName = MODE_LABELS[ev.mode] || ev.mode;
    const srcName = SOURCE_LABELS[ev.source] || ev.source;

    $("detail-badges").innerHTML = `
      <span class="cat-badge" data-cat="${escapeHtml(ev.category)}">${escapeHtml(catName)}</span>
      <span class="mode-tag">${escapeHtml(modeName)}</span>
      <span class="source-label">${escapeHtml(srcName)}</span>
    `;
    $("detail-title").textContent = ev.title;
    $("detail-organizer").textContent = ev.organizer ? `Organized by ${ev.organizer}` : `Listed via ${srcName}`;

    const formatIsoDate = (iso) => {
      if (!iso) return "";
      const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})/);
      if (!m) return String(iso);
      const dt = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
      return dt.toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric", timeZone: "UTC" });
    };

    const stripParts = [];
    if (ev.distance_km != null && ev.mode !== "online") {
      const distLabel = formatDistance(ev.distance_km, ev.geo_precision);
      stripParts.push(
        distLabel === "In your city"
          ? `In your city · ${state.location.label}`
          : `${distLabel} from ${state.location.label}`
      );
    } else {
      stripParts.push("Online · Participate from anywhere");
    }
    if (ev.date_display) stripParts.push(ev.date_display);
    $("detail-distance-strip").textContent = stripParts.join(" · ");

    $("detail-summary").textContent = ev.summary;

    const facts = ev.highlights || [];
    $("detail-facts-section").hidden = facts.length === 0;
    $("detail-facts").innerHTML = facts.map((f) => `<li>${escapeHtml(f)}</li>`).join("");

    const feeHighlight = facts.find((f) => /^Fee:\s*/i.test(f));
    const dlRows = [];
    if (ev.location_display) dlRows.push(["Location", ev.location_display]);
    if (ev.venue && ev.venue !== ev.location_display) dlRows.push(["Venue", ev.venue]);
    if (ev.date_display) dlRows.push(["Dates", ev.date_display]);
    if (ev.deadline_date) dlRows.push(["Deadline", formatIsoDate(ev.deadline_date)]);
    if (ev.is_paid === true) {
      dlRows.push(["Registration", feeHighlight ? feeHighlight.replace(/^Fee:\s*/i, "") : "Paid (check source)"]);
    } else if (ev.is_paid === false) {
      dlRows.push(["Registration", "Free"]);
    }
    if (ev.prize_text) dlRows.push(["Prize Pool", ev.prize_text]);
    if (ev.team_size) dlRows.push(["Team Size", ev.team_size]);
    if (ev.registrations_count > 0) dlRows.push(["Registrations", ev.registrations_count.toLocaleString()]);
    if (ev.geo_precision === "country") {
      dlRows.push(["Location Note", "Approximate country-level pin — verify exact venue on original page"]);
    }
    dlRows.push(["Collected", relativeTime(ev.updated_at || ev.collected_at)]);
    $("detail-meta-dl").innerHTML = dlRows
      .map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd>`)
      .join("");

    const raw = (ev.raw_description || "").trim();
    if (raw && raw.length > ev.summary.length + 30) {
      $("detail-desc-section").hidden = false;
      $("detail-raw-desc").textContent = raw;
    } else {
      $("detail-desc-section").hidden = true;
    }

    $("detail-external-link").href = ev.url;
    const dirLink = $("detail-directions-link");
    if (
      ev.latitude != null &&
      ev.longitude != null &&
      ev.mode !== "online" &&
      ev.location_display !== "Location TBA" &&
      (ev.geo_precision === "venue" || ev.geo_precision === "city")
    ) {
      dirLink.href = `https://www.google.com/maps/dir/?api=1&destination=${ev.latitude},${ev.longitude}`;
      dirLink.hidden = false;
    } else {
      dirLink.hidden = true;
    }

    $("detail-save-btn").textContent = state.savedIds.has(ev.id) ? "Saved" : "Save";
    $("detail-save-btn").onclick = () => toggleSave(ev.id);
    $("detail-ics-btn").onclick = () => downloadIcs(ev);

    $("detail-backdrop").hidden = false;
    $("detail-drawer").hidden = false;
    syncUrlFromState();
  }

  function downloadIcs(ev) {
    const startRaw = (ev.start_date || ev.deadline_date || new Date().toISOString()).slice(0, 10).replace(/-/g, "");
    const endRaw = (ev.end_date || ev.start_date || ev.deadline_date || new Date().toISOString()).slice(0, 10).replace(/-/g, "");
    const esc = (s) => String(s || "").replace(/\n/g, "\\n").replace(/,/g, "\\,").replace(/;/g, "\\;");
    const ics = [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//EventScout//EN",
      "BEGIN:VEVENT",
      `UID:eventscout-${ev.id}@local`,
      `DTSTART;VALUE=DATE:${startRaw}`,
      `DTEND;VALUE=DATE:${endRaw}`,
      `SUMMARY:${esc(ev.title)}`,
      `DESCRIPTION:${esc(ev.summary + "\n\nMore info: " + ev.url)}`,
      `LOCATION:${esc(ev.location_display || "Online")}`,
      `URL:${ev.url}`,
      "END:VEVENT",
      "END:VCALENDAR",
    ].join("\r\n");

    const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${ev.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 40) || "event"}.ics`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("Calendar file (.ics) downloaded");
  }

  // --- Collector Drawer ---
  function renderCollectorDrawer(status) {
    const kpis = $("collector-kpis");
    kpis.innerHTML = `
      <div class="kpi-box">
        <div class="kpi-val">${status.total_events}</div>
        <div class="kpi-label">Active events</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-val">${status.geocoded_in_person_events}</div>
        <div class="kpi-label">Mapped venues</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-val">${status.interval_minutes}m</div>
        <div class="kpi-label">Auto interval</div>
      </div>
    `;

    const isStaticMode = status.mode === "static_pages" || state.dataMode === "static";
    $("collector-next-run").textContent = status.collecting
      ? "Sync in progress…"
      : isStaticMode
      ? `Auto-runs every ${Math.round((status.interval_minutes || 360) / 60)}h via GitHub Actions`
      : `Next auto-sync: ${formatTimeUntil(status.next_run_at)}`;

    const btn = $("collect-now-btn");
    btn.disabled = Boolean(status.collecting);
    btn.textContent = status.collecting
      ? "Collecting from 12 sources…"
      : isStaticMode
      ? "Reload Latest Snapshot"
      : "Collect Events Now";

    const actionsLink = $("collector-actions-link");
    if (actionsLink) {
      actionsLink.hidden = !isStaticMode;
      if (status.repo_actions_url) actionsLink.href = status.repo_actions_url;
    }

    const latestSources = status.last_run?.sources || {};
    const sourceKeys = Object.keys(SOURCE_LABELS);
    $("collector-sources-list").innerHTML = sourceKeys
      .map((k) => {
        const info = latestSources[k];
        const totalForSrc = status.counts_by_source?.[k] || 0;
        const st = info?.status || (totalForSrc > 0 ? "ok" : "empty");
        const meta = info
          ? `${totalForSrc} stored · ${info.fetched} fetched · +${info.added} new · ${(info.duration_ms / 1000).toFixed(1)}s`
          : `${totalForSrc} stored`;
        return `
          <div class="source-row">
            <div>
              <div class="source-row-name">${escapeHtml(SOURCE_LABELS[k] || k)}</div>
              <div class="source-row-meta">${escapeHtml(meta)}</div>
            </div>
            <span class="status-pill ${escapeHtml(st)}">${escapeHtml(st)}</span>
          </div>
        `;
      })
      .join("");

    const runs = status.recent_runs || [];
    $("collector-runs-list").innerHTML = runs.length
      ? runs
          .map(
            (r) => `
        <div class="run-row">
          <div>
            <div class="source-row-name">${escapeHtml(r.trigger)} run · ${escapeHtml(relativeTime(r.started_at))}</div>
            <div class="source-row-meta">+${r.added_count} added · ${r.updated_count} updated · ${(r.duration_ms / 1000).toFixed(1)}s</div>
          </div>
          <span class="status-pill ${escapeHtml(r.status)}">${escapeHtml(r.status)}</span>
        </div>
      `
          )
          .join("")
      : `<p class="mono-meta">No runs logged yet.</p>`;
  }

  async function triggerManualCollect() {
    const btn = $("collect-now-btn");
    if (state.dataMode === "static") {
      btn.disabled = true;
      btn.textContent = "Reloading snapshot…";
      try {
        state.staticDescriptionsCache = null;
        await ensureStaticEvents(true);
        const st = await fetchStatus(true, true);
        await fetchEvents();
        showToast(`Loaded latest snapshot · ${st?.total_events || state.events.length} events`);
      } catch (_) {
        showToast("Could not reload event snapshot");
      } finally {
        btn.disabled = false;
        btn.textContent = "Reload Latest Snapshot";
      }
      return;
    }
    btn.disabled = true;
    btn.textContent = "Starting collection…";
    try {
      const res = await fetch("/api/collect", { method: "POST" });
      const data = await res.json();
      showToast(data.started ? "Autonomous sync started" : "Sync already in progress");
      pollUntilSyncDone();
    } catch (_) {
      showToast("Failed to trigger collection");
      btn.disabled = false;
      btn.textContent = "Collect Events Now";
    }
  }

  function pollUntilSyncDone() {
    clearInterval(state.pollTimer);
    let attempts = 0;
    state.pollTimer = setInterval(async () => {
      attempts += 1;
      const st = await fetchStatus(!$("collector-drawer").hidden);
      if ((!st || !st.collecting) || attempts > 45) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        await fetchEvents();
        if (st && !st.collecting) {
          showToast(`Feed updated · ${st.total_events} active events`);
        }
      }
    }, 2200);
  }

  // --- Modal / Drawer Helpers ---
  function closeModals() {
    $("location-backdrop").hidden = true;
    $("location-modal").hidden = true;
    $("detail-backdrop").hidden = true;
    $("detail-drawer").hidden = true;
    $("collector-backdrop").hidden = true;
    $("collector-drawer").hidden = true;
    syncUrlFromState();
  }

  function resetPagination() {
    state.visibleLocal = 24;
    state.visibleOnline = 12;
  }

  function resetFilters() {
    state.category = "all";
    state.mode = "all";
    state.source = "all";
    state.fee = "all";
    state.team = "all";
    state.closingSoon = false;
    state.sort = "nearest";
    state.radius = "";
    state.q = "";
    state.savedOnly = false;
    resetPagination();

    $("search-input").value = "";
    $("search-clear-btn").hidden = true;
    const sug = $("search-suggestions");
    if (sug) sug.hidden = true;
    $("mode-select").value = "all";
    $("radius-select").value = "";
    $("sort-select").value = "nearest";
    $("source-select").value = "all";
    $("fee-select").value = "all";
    $("team-select").value = "all";
    $("closing-soon-btn").classList.remove("active");
    $("closing-soon-btn").setAttribute("aria-pressed", "false");
    $("saved-toggle-btn").classList.remove("active");
    $("saved-toggle-btn").setAttribute("aria-pressed", "false");

    updateFilterControlsUI();
    fetchEvents();
  }

  // --- Event Bindings ---
  function bindEvents() {
    // Location modal
    $("open-location-btn").addEventListener("click", () => {
      $("location-modal-status").textContent = "";
      $("location-backdrop").hidden = false;
      $("location-modal").hidden = false;
      setTimeout(() => $("location-search-input").focus(), 40);
    });
    $("close-location-btn").addEventListener("click", closeModals);
    $("location-backdrop").addEventListener("click", closeModals);
    $("modal-gps-btn").addEventListener("click", () => requestBrowserGps(true));
    $("modal-ip-btn").addEventListener("click", detectIpLocation);

    $("location-search-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = $("location-search-input").value.trim();
      if (!q) return;
      const statusEl = $("location-modal-status");
      statusEl.textContent = `Looking up "${q}"…`;
      statusEl.className = "location-status";
      try {
        let data = null;
        if (state.dataMode === "api") {
          const res = await fetch(`/api/geocode?q=${encodeURIComponent(q)}`);
          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "Location not found");
          }
          data = await res.json();
        } else {
          const norm = q.toLowerCase().replace(/['’]/g, "").replace(/[(),\-\/\.]+/g, " ").replace(/\s+/g, " ").trim();
          const hit = state.knownPlaces[norm];
          if (hit) {
            data = { latitude: hit[0], longitude: hit[1], display_name: hit[2] };
          } else {
            // Substring match against known places
            const key = Object.keys(state.knownPlaces)
              .sort((a, b) => b.length - a.length)
              .find((k) => k.length >= 4 && norm.includes(k));
            if (key) {
              const m = state.knownPlaces[key];
              data = { latitude: m[0], longitude: m[1], display_name: m[2] };
            } else {
              // Live OpenStreetMap Nominatim lookup from browser
              const nRes = await fetch(
                `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(q)}&format=json&limit=1`
              );
              if (nRes.ok) {
                const nArr = await nRes.json();
                if (Array.isArray(nArr) && nArr.length) {
                  const parts = String(nArr[0].display_name || q).split(",").map((s) => s.trim());
                  data = {
                    latitude: Number(nArr[0].lat),
                    longitude: Number(nArr[0].lon),
                    display_name: parts.length >= 2 ? `${parts[0]}, ${parts[1]}` : parts[0],
                  };
                }
              }
            }
          }
          if (!data) throw new Error(`Could not locate "${q}". Try a city or town name.`);
        }
        setActiveLocation({
          lat: data.latitude,
          lng: data.longitude,
          label: data.display_name,
          kind: "manual",
        });
        $("location-search-input").value = "";
        closeModals();
      } catch (err) {
        statusEl.textContent = err.message || "Could not find that city.";
        statusEl.className = "location-status error";
      }
    });

    $("banner-use-gps-btn").addEventListener("click", () => requestBrowserGps(false));
    $("banner-dismiss-btn").addEventListener("click", () => {
      state.gpsBannerDismissed = true;
      $("gps-banner").hidden = true;
    });

    // Collector drawer
    $("open-collector-btn").addEventListener("click", async () => {
      $("collector-backdrop").hidden = false;
      $("collector-drawer").hidden = false;
      const st = await fetchStatus(true);
      if (st?.collecting && !state.pollTimer) pollUntilSyncDone();
    });
    $("close-collector-btn").addEventListener("click", closeModals);
    $("collector-backdrop").addEventListener("click", closeModals);
    $("collect-now-btn").addEventListener("click", triggerManualCollect);

    // Detail drawer
    $("close-detail-btn").addEventListener("click", closeModals);
    $("detail-backdrop").addEventListener("click", closeModals);

    // Escape key closes overlays
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModals();
    });

    // Map recenter & full map toggle
    $("map-recenter-btn").addEventListener("click", () => {
      if (state.map) {
        state.map.setView([state.location.lat, state.location.lng], 8, { animate: true });
      }
    });
    $("view-list-btn").addEventListener("click", () => applyViewMode("list"));
    $("view-map-btn").addEventListener("click", () => applyViewMode("map", true));
    $("full-map-fit-btn").addEventListener("click", () => updateFullMap(true));

    // Pagination buttons
    $("load-more-local-btn").addEventListener("click", () => {
      state.visibleLocal += 24;
      renderEventsFeed();
    });
    $("load-more-online-btn").addEventListener("click", () => {
      state.visibleOnline += 12;
      renderEventsFeed();
    });

    // Search + quick suggestions + keyboard shortcut (/)
    let searchTimer = null;
    const searchInput = $("search-input");
    const suggestionsBox = $("search-suggestions");
    const showSuggestions = () => {
      if (suggestionsBox && !searchInput.value.trim()) {
        suggestionsBox.hidden = false;
      }
    };
    const hideSuggestions = () => {
      if (suggestionsBox) suggestionsBox.hidden = true;
    };

    searchInput.addEventListener("focus", showSuggestions);
    searchInput.addEventListener("input", (e) => {
      const val = e.target.value;
      updateFilterControlsUI();
      if (val.trim()) hideSuggestions();
      else showSuggestions();
      clearTimeout(searchTimer);
      const delay = state.dataMode === "static" ? 80 : 220;
      searchTimer = setTimeout(() => {
        state.q = val;
        resetPagination();
        fetchEvents();
      }, delay);
    });
    searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        hideSuggestions();
        if (searchInput.value) {
          e.stopPropagation();
          searchInput.value = "";
          state.q = "";
          resetPagination();
          updateFilterControlsUI();
          fetchEvents();
        } else {
          searchInput.blur();
        }
      }
    });
    $("search-clear-btn").addEventListener("click", () => {
      searchInput.value = "";
      state.q = "";
      resetPagination();
      updateFilterControlsUI();
      fetchEvents();
      searchInput.focus();
    });
    document.querySelectorAll(".suggestion-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const q = chip.dataset.query || "";
        searchInput.value = q;
        state.q = q;
        hideSuggestions();
        resetPagination();
        updateFilterControlsUI();
        fetchEvents();
      });
    });
    document.addEventListener("click", (e) => {
      if (!$("search-box").contains(e.target)) hideSuggestions();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
      const tag = (document.activeElement?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      const modalOpen = !$("location-modal").hidden || !$("detail-drawer").hidden || !$("collector-drawer").hidden;
      if (modalOpen) return;
      e.preventDefault();
      searchInput.focus();
      searchInput.scrollIntoView({ behavior: "smooth", block: "center" });
    });

    // Collapsible filter panel
    const setFilterPanelOpen = (open) => {
      const panel = $("filter-panel");
      const btn = $("toggle-filters-btn");
      panel.hidden = !open;
      btn.setAttribute("aria-expanded", String(open));
    };
    $("toggle-filters-btn").addEventListener("click", () => {
      setFilterPanelOpen($("filter-panel").hidden);
    });
    $("panel-done-btn").addEventListener("click", () => setFilterPanelOpen(false));
    $("panel-clear-btn").addEventListener("click", resetFilters);

    // Individual active chip removal
    $("active-chips-list").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-remove-filter]");
      if (btn) removeSingleFilter(btn.dataset.removeFilter);
    });

    // Category tabs
    document.querySelectorAll(".cat-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.category = tab.dataset.category;
        resetPagination();
        updateFilterControlsUI();
        fetchEvents();
      });
    });

    // Selects & toggles
    $("mode-select").addEventListener("change", (e) => {
      state.mode = e.target.value;
      resetPagination();
      updateFilterControlsUI();
      fetchEvents();
    });
    $("radius-select").addEventListener("change", (e) => {
      state.radius = e.target.value;
      resetPagination();
      updateFilterControlsUI();
      fetchEvents();
    });
    $("sort-select").addEventListener("change", (e) => {
      state.sort = e.target.value;
      resetPagination();
      fetchEvents();
    });
    $("source-select").addEventListener("change", (e) => {
      state.source = e.target.value;
      resetPagination();
      updateFilterControlsUI();
      fetchEvents();
    });
    $("fee-select").addEventListener("change", (e) => {
      state.fee = e.target.value;
      resetPagination();
      updateFilterControlsUI();
      fetchEvents();
    });
    $("team-select").addEventListener("change", (e) => {
      state.team = e.target.value;
      resetPagination();
      updateFilterControlsUI();
      fetchEvents();
    });
    $("closing-soon-btn").addEventListener("click", () => {
      state.closingSoon = !state.closingSoon;
      resetPagination();
      $("closing-soon-btn").classList.toggle("active", state.closingSoon);
      $("closing-soon-btn").setAttribute("aria-pressed", String(state.closingSoon));
      updateFilterControlsUI();
      fetchEvents();
    });
    $("saved-toggle-btn").addEventListener("click", () => {
      state.savedOnly = !state.savedOnly;
      resetPagination();
      $("saved-toggle-btn").classList.toggle("active", state.savedOnly);
      $("saved-toggle-btn").setAttribute("aria-pressed", String(state.savedOnly));
      renderEventsFeed();
      updateFullMap(true);
    });

    $("reset-filters-btn").addEventListener("click", resetFilters);
    $("empty-reset-btn").addEventListener("click", resetFilters);
  }

  async function detectDataMode() {
    const host = window.location.hostname;
    const isLocalHost = host === "localhost" || host === "127.0.0.1" || host === "0.0.0.0";
    if (!isLocalHost) {
      state.dataMode = "static";
      return;
    }
    try {
      const res = await fetch("/api/health", { cache: "no-store" });
      if (res.ok) {
        const ct = res.headers.get("content-type") || "";
        if (ct.includes("application/json")) {
          state.dataMode = "api";
          return;
        }
      }
    } catch (_) {}
    state.dataMode = "static";
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    const isSecure = window.location.protocol === "https:" || window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
    if (!isSecure) return;
    navigator.serviceWorker
      .register("/sw.js", { updateViaCache: "none" })
      .then((reg) => {
        reg.update().catch(() => {});
      })
      .catch(() => {});
  }

  // --- Boot ---
  async function init() {
    bindEvents();
    const hadUrlLocation = hydrateStateFromUrl();
    updateLocationUI();
    await detectDataMode();
    applyViewMode(state.view, true);
    await Promise.all([loadPresetCities(), fetchEvents(), fetchStatus(false)]);
    registerServiceWorker();

    // If Leaflet finishes loading slightly after DOMContentLoaded, ensure map renders
    if (!state.map && typeof window.L !== "undefined") {
      updateMap();
    } else if (!state.map) {
      let tries = 0;
      const t = setInterval(() => {
        tries += 1;
        if (initMapIfReady()) {
          clearInterval(t);
          updateMap();
          if (state.view === "map") updateFullMap(true);
        } else if (tries > 20) {
          clearInterval(t);
          $("map-fallback").hidden = false;
        }
      }, 250);
    }

    // Attempt automatic browser GPS only on first visit when no manual/URL location is set
    if (!hadUrlLocation && !loadSavedLocation() && navigator.geolocation) {
      requestBrowserGps(false);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
