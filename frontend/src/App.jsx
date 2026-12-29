import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import CollectorDrawer from "./components/CollectorDrawer";
import EventCard from "./components/EventCard";
import EventDetailDrawer from "./components/EventDetailDrawer";
import FullMap from "./components/FullMap";
import Header from "./components/Header";
import LocationModal from "./components/LocationModal";
import NearestHero from "./components/NearestHero";
import SearchAndFilters from "./components/SearchAndFilters";
import Toast from "./components/Toast";
import {
  CATEGORY_LABELS,
  DEFAULT_LOCATION,
  STORAGE_LOC_KEY,
  STORAGE_SAVED_KEY,
} from "./constants";
import {
  detectDataMode,
  detectLocationViaIp,
  fetchApiEventDetail,
  fetchApiEvents,
  fetchApiStatus,
  fetchCitiesData,
  fetchStaticDescriptions,
  fetchStaticEventsSnapshot,
  fetchStaticStatus,
  triggerApiCollect,
} from "./services/api";
import {
  hydrateInitialStateFromUrl,
  queryStaticEvents,
  syncUrlFromState,
} from "./utils/events";
import { relativeTime } from "./utils/format";
import { findClosestPreset } from "./utils/geo";

const EMPTY_EVENTS = [];

const DEFAULT_FILTERS = {
  category: "all",
  mode: "all",
  source: "all",
  country: "all",
  fee: "all",
  team: "all",
  dateWindow: "all",
  dateFrom: "",
  dateTo: "",
  closingSoon: false,
  hasPrize: false,
  q: "",
  sort: "nearest",
  radius: "",
};

function loadSavedLocation() {
  try {
    const raw = localStorage.getItem(STORAGE_LOC_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (
      parsed &&
      typeof parsed.lat === "number" &&
      typeof parsed.lng === "number" &&
      parsed.label
    ) {
      return parsed;
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

function loadSavedIds() {
  try {
    const raw = localStorage.getItem(STORAGE_SAVED_KEY);
    if (!raw) return new Set();
    const arr = JSON.parse(raw);
    return new Set(Array.isArray(arr) ? arr.map(Number) : []);
  } catch {
    return new Set();
  }
}

export default function App() {
  const initialHydration = useMemo(() => {
    const urlState = hydrateInitialStateFromUrl(DEFAULT_FILTERS);
    const savedLoc = loadSavedLocation();
    return {
      ...urlState,
      location: urlState.urlLocation || savedLoc || DEFAULT_LOCATION,
      hasPresetLocation: Boolean(urlState.urlLocation || savedLoc),
    };
  }, []);

  const [dataMode, setDataMode] = useState(null); // null | "api" | "static"
  const [location, setLocation] = useState(initialHydration.location);
  const [filters, setFilters] = useState(initialHydration.filters);
  const [mapBounds, setMapBounds] = useState(initialHydration.mapBounds || null);
  const [highlightedEventId, setHighlightedEventId] = useState(null);
  const [routeEventRequest, setRouteEventRequest] = useState(null);
  const [view, setView] = useState(initialHydration.view);
  const [savedIds, setSavedIds] = useState(() => loadSavedIds());
  const [savedOnly, setSavedOnly] = useState(false);

  const [presetCities, setPresetCities] = useState([]);
  const [knownPlaces, setKnownPlaces] = useState({});
  const [status, setStatus] = useState(null);
  const [staticRawEvents, setStaticRawEvents] = useState([]);
  const [apiFeed, setApiFeed] = useState({
    events: [],
    nearest_event: null,
    nearest_is_filtered: false,
    counts_by_category: { all: 0 },
    counts_by_country: {},
    counts_by_source: {},
    counts_by_mode: { all: 0, offline: 0, hybrid: 0, online: 0 },
  });
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  const [visibleLocal, setVisibleLocal] = useState(24);
  const [visibleOnline, setVisibleOnline] = useState(12);
  const [gpsBannerDismissed, setGpsBannerDismissed] = useState(false);

  const [locationModalOpen, setLocationModalOpen] = useState(false);
  const [locationModalStatus, setLocationModalStatus] = useState("");
  const [collectorOpen, setCollectorOpen] = useState(false);
  const [collectorBusy, setCollectorBusy] = useState(false);
  const [activeDetailEvent, setActiveDetailEvent] = useState(null);
  const [toastMessage, setToastMessage] = useState("");

  const toastTimerRef = useRef(null);
  const pollTimerRef = useRef(null);
  const descriptionsRef = useRef(null);
  const eventsStampRef = useRef(null);
  const resyncedStampRef = useRef(null);
  const deepLinkHandledRef = useRef(false);
  const presetCitiesRef = useRef([]);

  useEffect(() => {
    presetCitiesRef.current = presetCities;
  }, [presetCities]);

  const showToast = useCallback((msg) => {
    setToastMessage(msg);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => {
      setToastMessage("");
    }, 3200);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, []);

  const persistAndSetLocation = useCallback(
    (loc, announce = true) => {
      setLocation(loc);
      setVisibleLocal(24);
      setVisibleOnline(12);
      try {
        localStorage.setItem(STORAGE_LOC_KEY, JSON.stringify(loc));
      } catch {
        // Ignore storage errors
      }
      if (announce) showToast(`Location updated to ${loc.label}`);
    },
    [showToast]
  );

  const requestBrowserGps = useCallback(
    (showFeedbackInModal = false) => {
      if (!navigator.geolocation) {
        if (showFeedbackInModal) {
          setLocationModalStatus("GPS is not supported by this browser. Search a city below.");
        }
        return;
      }
      if (showFeedbackInModal) setLocationModalStatus("Requesting GPS coordinates…");
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const lat = pos.coords.latitude;
          const lng = pos.coords.longitude;
          const closest = findClosestPreset(lat, lng, presetCitiesRef.current);
          const label =
            closest && closest.km <= 65
              ? closest.city.name
              : `Near ${lat.toFixed(2)}°, ${lng.toFixed(2)}°`;
          persistAndSetLocation({ label, lat, lng, kind: "gps" }, true);
          if (showFeedbackInModal) {
            setLocationModalStatus("");
            setLocationModalOpen(false);
          }
        },
        () => {
          if (showFeedbackInModal) {
            setLocationModalStatus(
              "Location permission denied or unavailable. Try IP estimate or pick a city below."
            );
          }
        },
        { enableHighAccuracy: false, timeout: 7000, maximumAge: 300000 }
      );
    },
    [persistAndSetLocation]
  );

  const handleDetectIp = useCallback(async () => {
    setLocationModalStatus("Estimating location via IP…");
    try {
      const detected = await detectLocationViaIp(dataMode || "static");
      if (!detected) throw new Error("IP location unavailable");
      persistAndSetLocation(
        {
          label: detected.display_name,
          lat: Number(detected.latitude),
          lng: Number(detected.longitude),
          kind: "ip",
        },
        true
      );
      setLocationModalStatus("");
      setLocationModalOpen(false);
    } catch {
      setLocationModalStatus("IP geolocation unavailable. Search or select a city below.");
    }
  }, [dataMode, persistAndSetLocation]);

  // Boot: detect API vs static mode, load initial snapshot/cities/status
  useEffect(() => {
    let cancelled = false;
    async function boot() {
      const mode = await detectDataMode();
      if (cancelled) return;
      setDataMode(mode);

      try {
        const citiesRes = await fetchCitiesData(mode);
        if (!cancelled) {
          setPresetCities(citiesRes.cities || []);
          setKnownPlaces(citiesRes.places || {});
        }
      } catch {
        // Non-fatal
      }

      if (mode === "static") {
        try {
          const [snap, st] = await Promise.all([
            fetchStaticEventsSnapshot(false),
            fetchStaticStatus(false).catch(() => null),
          ]);
          if (cancelled) return;

          let nextEvents = snap.events;
          let nextStamp = snap.generatedAt;
          eventsStampRef.current = nextStamp;

          // If status.json is newer than events.json (e.g. partial CDN refresh), force-reload once
          if (
            st?.generated_at &&
            nextStamp &&
            st.generated_at > nextStamp &&
            resyncedStampRef.current !== st.generated_at
          ) {
            resyncedStampRef.current = st.generated_at;
            try {
              const freshSnap = await fetchStaticEventsSnapshot(true);
              if (!cancelled) {
                nextEvents = freshSnap.events;
                nextStamp = freshSnap.generatedAt;
                eventsStampRef.current = nextStamp;
                descriptionsRef.current = null;
              }
            } catch {
              // Keep initial snapshot
            }
          }

          setStaticRawEvents(nextEvents);
          if (st) setStatus(st);
          setLoadError(null);
        } catch (err) {
          if (!cancelled) {
            setLoadError(err.message || "Could not load event snapshot");
          }
        } finally {
          if (!cancelled) setLoading(false);
        }
      } else {
        try {
          const st = await fetchApiStatus();
          if (!cancelled && st) setStatus(st);
        } catch {
          // Non-fatal
        }
      }

      if (!cancelled && !initialHydration.hasPresetLocation) {
        requestBrowserGps(false);
      }
    }
    boot();
    return () => {
      cancelled = true;
    };
  }, [initialHydration.hasPresetLocation, requestBrowserGps]);

  // Live API mode: fetch filtered events whenever location, filters, or map bounds change
  useEffect(() => {
    if (dataMode !== "api") return undefined;
    let cancelled = false;
    async function load() {
      try {
        const data = await fetchApiEvents({ location, filters, mapBounds });
        if (cancelled) return;
        setApiFeed({
          events: data.events || EMPTY_EVENTS,
          nearest_event: data.nearest_event || null,
          nearest_is_filtered: Boolean(data.nearest_is_filtered),
          counts_by_category: data.counts_by_category || { all: 0 },
          counts_by_country: data.counts_by_country || {},
          counts_by_source: data.counts_by_source || {},
          counts_by_mode: data.counts_by_mode || { all: 0, offline: 0, hybrid: 0, online: 0 },
        });
        setLoadError(null);
      } catch (err) {
        if (!cancelled) setLoadError(err.message || "Could not fetch events");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [dataMode, location, filters, mapBounds]);

  // Static mode: compute filtered feed & cross-filtered counts client-side
  const staticFeed = useMemo(() => {
    if (dataMode !== "static") return null;
    return queryStaticEvents(staticRawEvents, location, filters, mapBounds);
  }, [dataMode, staticRawEvents, location, filters, mapBounds]);

  const activeFeed = dataMode === "static" ? staticFeed : apiFeed;
  const allMatchedEvents = activeFeed?.events || EMPTY_EVENTS;
  const nearestEvent = activeFeed?.nearest_event || null;
  const nearestIsFiltered = Boolean(activeFeed?.nearest_is_filtered);
  const countsByCategory = activeFeed?.counts_by_category || { all: 0 };
  const countsByCountry = activeFeed?.counts_by_country || {};
  const countsBySource = activeFeed?.counts_by_source || {};
  const countsByMode = activeFeed?.counts_by_mode || { all: 0, offline: 0, hybrid: 0, online: 0 };

  const openEventDetail = useCallback(
    async (eventId) => {
      let ev = allMatchedEvents.find((e) => e.id === eventId);
      if (!ev && staticRawEvents.length) {
        ev = staticRawEvents.find((e) => e.id === eventId);
      }
      if (!ev && nearestEvent?.id === eventId) ev = nearestEvent;

      if (dataMode === "api") {
        try {
          const detail = await fetchApiEventDetail(eventId, location);
          if (detail) ev = detail;
        } catch {
          // Fall back to list item
        }
      } else if (ev && !ev.raw_description) {
        if (!descriptionsRef.current) {
          descriptionsRef.current = await fetchStaticDescriptions(false);
        }
        const loaded = descriptionsRef.current?.[String(ev.id)];
        if (loaded) ev = { ...ev, raw_description: loaded };
      }

      if (ev) setActiveDetailEvent(ev);
    },
    [allMatchedEvents, staticRawEvents, nearestEvent, dataMode, location]
  );

  // Open deep-linked ?event=<id> once initial data finishes loading
  useEffect(() => {
    if (
      deepLinkHandledRef.current ||
      loading ||
      !dataMode ||
      initialHydration.deepLinkEventId == null
    ) {
      return;
    }
    deepLinkHandledRef.current = true;
    openEventDetail(initialHydration.deepLinkEventId);
  }, [loading, dataMode, initialHydration.deepLinkEventId, openEventDetail]);

  // Keep URL query params in sync
  useEffect(() => {
    syncUrlFromState({
      filters,
      view,
      location,
      activeDetailEventId: activeDetailEvent?.id ?? null,
      mapBounds,
    });
  }, [filters, view, location, activeDetailEvent, mapBounds]);

  // Close open modals/drawers on Escape
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        if (locationModalOpen) setLocationModalOpen(false);
        if (collectorOpen) setCollectorOpen(false);
        if (activeDetailEvent) setActiveDetailEvent(null);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [locationModalOpen, collectorOpen, activeDetailEvent]);

  const handleToggleSave = useCallback(
    (eventId) => {
      setSavedIds((prev) => {
        const next = new Set(prev);
        let msg;
        if (next.has(eventId)) {
          next.delete(eventId);
          msg = "Removed from saved";
        } else {
          next.add(eventId);
          msg = "Saved to your list";
        }
        try {
          localStorage.setItem(STORAGE_SAVED_KEY, JSON.stringify([...next]));
        } catch {
          // Ignore storage errors
        }
        showToast(msg);
        return next;
      });
    },
    [showToast]
  );

  const handleChangeFilter = useCallback((key, value) => {
    setFilters((prev) => {
      const next = { ...prev, [key]: value };
      if (key === "dateWindow" && value !== "custom") {
        next.dateFrom = "";
        next.dateTo = "";
      }
      return next;
    });
    setVisibleLocal(24);
    setVisibleOnline(12);
  }, []);

  const handleApplyPreset = useCallback((preset, isActive) => {
    setFilters((prev) => {
      const next = { ...prev };
      Object.entries(preset.patch).forEach(([k, v]) => {
        next[k] = isActive ? DEFAULT_FILTERS[k] : v;
      });
      if (next.dateWindow !== "custom") {
        next.dateFrom = "";
        next.dateTo = "";
      }
      return next;
    });
    setVisibleLocal(24);
    setVisibleOnline(12);
  }, []);

  const handleRemoveFilter = useCallback((key) => {
    if (key === "savedOnly") {
      setSavedOnly(false);
    } else if (key === "mapBounds") {
      setMapBounds(null);
    } else if (key === "dateRange") {
      setFilters((prev) => ({ ...prev, dateFrom: "", dateTo: "", dateWindow: "all" }));
    } else {
      setFilters((prev) => ({ ...prev, [key]: DEFAULT_FILTERS[key] }));
    }
    setVisibleLocal(24);
    setVisibleOnline(12);
  }, []);

  const handleResetFilters = useCallback(() => {
    setFilters(DEFAULT_FILTERS);
    setMapBounds(null);
    setSavedOnly(false);
    setVisibleLocal(24);
    setVisibleOnline(12);
  }, []);

  const handleCopyShareLink = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      showToast("Shareable filter link copied");
    } catch {
      showToast("Copy the URL from your browser address bar");
    }
  }, [showToast]);

  const handleRouteEvent = useCallback((ev, mode = "car") => {
    if (!ev) return;
    setActiveDetailEvent(null);
    setView("map");
    setRouteEventRequest({ ev, mode, nonce: Date.now() });
    setTimeout(() => {
      document.getElementById("results-summary")?.scrollIntoView({ behavior: "smooth" });
    }, 60);
  }, []);

  const handleClearRouteRequest = useCallback(() => {
    setRouteEventRequest(null);
  }, []);

  const pollUntilSyncDone = useCallback(() => {
    if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    let attempts = 0;
    pollTimerRef.current = setInterval(async () => {
      attempts += 1;
      try {
        const st = await fetchApiStatus();
        if (st) setStatus(st);
        if (!st || !st.collecting || attempts > 45) {
          clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
          // Refresh feed via re-fetch
          const fresh = await fetchApiEvents({ location, filters });
          setApiFeed({
            events: fresh.events || [],
            nearest_event: fresh.nearest_event || null,
            nearest_is_filtered: Boolean(fresh.nearest_is_filtered),
            counts_by_category: fresh.counts_by_category || { all: 0 },
          });
          if (st && !st.collecting) {
            showToast(`Feed updated · ${st.total_events} active events`);
          }
        }
      } catch {
        // Keep polling until max attempts
      }
    }, 2200);
  }, [location, filters, showToast]);

  const handleCollectorAction = useCallback(async () => {
    if (dataMode === "static") {
      setCollectorBusy(true);
      try {
        descriptionsRef.current = null;
        const [snap, st] = await Promise.all([
          fetchStaticEventsSnapshot(true),
          fetchStaticStatus(true),
        ]);
        eventsStampRef.current = snap.generatedAt;
        setStaticRawEvents(snap.events);
        if (st) setStatus(st);
        showToast(`Loaded latest snapshot · ${st?.total_events || snap.events.length} events`);
      } catch {
        showToast("Could not reload event snapshot");
      } finally {
        setCollectorBusy(false);
      }
      return;
    }

    setCollectorBusy(true);
    try {
      const data = await triggerApiCollect();
      showToast(data.started ? "Autonomous sync started" : "Sync already in progress");
      pollUntilSyncDone();
    } catch {
      showToast("Failed to trigger collection");
    } finally {
      setCollectorBusy(false);
    }
  }, [dataMode, showToast, pollUntilSyncDone]);

  const displayedEvents = useMemo(() => {
    return savedOnly
      ? allMatchedEvents.filter((e) => savedIds.has(e.id))
      : allMatchedEvents;
  }, [allMatchedEvents, savedOnly, savedIds]);

  const shouldSplitOnline = filters.sort === "nearest" && filters.mode === "all";
  const localEvents = useMemo(() => {
    return shouldSplitOnline
      ? displayedEvents.filter((e) => e.mode !== "online")
      : displayedEvents;
  }, [displayedEvents, shouldSplitOnline]);

  const onlineEvents = useMemo(() => {
    return shouldSplitOnline
      ? displayedEvents.filter((e) => e.mode === "online")
      : [];
  }, [displayedEvents, shouldSplitOnline]);

  const localSlice = localEvents.slice(0, visibleLocal);
  const onlineSlice = onlineEvents.slice(0, visibleOnline);
  const localRemaining = Math.max(0, localEvents.length - visibleLocal);
  const onlineRemaining = Math.max(0, onlineEvents.length - visibleOnline);

  const catLabel =
    filters.category === "all"
      ? "upcoming events"
      : (CATEGORY_LABELS[filters.category] || "events").toLowerCase();

  let resultsSummaryText = "";
  if (loading && !displayedEvents.length) {
    resultsSummaryText = "Loading collected events…";
  } else if (loadError) {
    resultsSummaryText = `Unable to load events (${loadError}).`;
  } else if (savedOnly) {
    resultsSummaryText = `Showing ${displayedEvents.length} saved ${
      displayedEvents.length === 1 ? "event" : "events"
    }`;
  } else {
    resultsSummaryText = `Showing ${displayedEvents.length} ${catLabel}`;
    if (shouldSplitOnline && onlineEvents.length) {
      resultsSummaryText += ` (${localEvents.length} in-person/hybrid · ${onlineEvents.length} online)`;
    }
    if (filters.sort === "nearest") {
      resultsSummaryText += ` · nearest to ${location.label}`;
    }
  }

  const lastSyncTimestamp = status?.last_run?.finished_at || status?.generated_at;

  return (
    <>
      <Header
        location={location}
        status={status}
        onOpenLocation={() => {
          setLocationModalStatus("");
          setLocationModalOpen(true);
        }}
        onOpenCollector={() => setCollectorOpen(true)}
      />

      <main id="top" className="container main-content">
        <NearestHero
          location={location}
          events={allMatchedEvents}
          nearestEvent={nearestEvent}
          nearestIsFiltered={nearestIsFiltered}
          radiusKm={filters.radius}
          modeFilter={filters.mode}
          savedIds={savedIds}
          highlightedEventId={highlightedEventId}
          gpsBannerDismissed={gpsBannerDismissed}
          onUseGps={() => requestBrowserGps(false)}
          onDismissBanner={() => setGpsBannerDismissed(true)}
          onOpenEventDetail={openEventDetail}
          onToggleSave={handleToggleSave}
          onExpandMap={() => {
            setView("map");
            document.getElementById("results-summary")?.scrollIntoView({ behavior: "smooth" });
          }}
          onRouteEvent={handleRouteEvent}
        />

        <SearchAndFilters
          filters={filters}
          countsByCategory={countsByCategory}
          countsByCountry={countsByCountry}
          countsBySource={countsBySource}
          countsByMode={countsByMode}
          mapBounds={mapBounds}
          savedOnly={savedOnly}
          savedCount={savedIds.size}
          visibleCount={displayedEvents.length}
          onChangeFilter={handleChangeFilter}
          onApplyPreset={handleApplyPreset}
          onToggleSavedOnly={() => {
            setSavedOnly((s) => !s);
            setVisibleLocal(24);
            setVisibleOnline(12);
          }}
          onRemoveFilter={handleRemoveFilter}
          onResetFilters={handleResetFilters}
          onCopyShareLink={handleCopyShareLink}
        />

        <div className="results-bar">
          <p className="results-summary" id="results-summary">
            {resultsSummaryText}
          </p>
          <div className="view-toggle" role="group" aria-label="Display mode">
            <div className="segmented-toggle" role="group" aria-label="Display mode">
              <button
                type="button"
                className={`seg-btn ${view === "list" ? "active" : ""}`}
                id="view-list-btn"
                aria-pressed={view === "list"}
                onClick={() => setView("list")}
              >
                List
              </button>
              <button
                type="button"
                className={`seg-btn ${view === "map" ? "active" : ""}`}
                id="view-map-btn"
                aria-pressed={view === "map"}
                onClick={() => setView("map")}
              >
                Map
              </button>
            </div>
          </div>
        </div>

        <FullMap
          visible={view === "map"}
          location={location}
          events={allMatchedEvents}
          nearestEvent={nearestEvent}
          activeCategory={filters.category}
          radiusKm={filters.radius}
          modeFilter={filters.mode}
          savedOnly={savedOnly}
          savedIds={savedIds}
          mapBounds={mapBounds}
          routeEventRequest={routeEventRequest}
          onClearRouteRequest={handleClearRouteRequest}
          onSelectCategory={(cat) => handleChangeFilter("category", cat)}
          onChangeMapBounds={setMapBounds}
          onRequestGps={requestBrowserGps}
          onOpenEventDetail={openEventDetail}
          onToggleSave={handleToggleSave}
        />

        <section
          id="events-container"
          aria-label="Event listings"
          hidden={view === "map"}
        >
          {!loading && displayedEvents.length === 0 ? (
            <div className="empty-state" id="empty-state">
              <h2>
                {savedOnly ? "No saved events yet" : "No events match these filters"}
              </h2>
              <p id="empty-state-text">
                {savedOnly
                  ? "Bookmark any hackathon, paper presentation, or conference card to track it here."
                  : "Try widening the distance radius, switching categories, or clearing your search query."}
              </p>
              <button
                type="button"
                className="btn btn-secondary"
                id="empty-reset-btn"
                onClick={handleResetFilters}
              >
                Clear all filters
              </button>
            </div>
          ) : (
            <>
              <div className="events-grid" id="events-grid-local">
                {localSlice.map((ev) => (
                  <EventCard
                    key={ev.id}
                    ev={ev}
                    isSaved={savedIds.has(ev.id)}
                    isNearest={Boolean(nearestEvent && ev.id === nearestEvent.id)}
                    onToggleSave={handleToggleSave}
                    onOpenBrief={openEventDetail}
                    onHoverEvent={setHighlightedEventId}
                  />
                ))}
              </div>
              <div
                className="load-more-wrap"
                id="load-more-local-wrap"
                hidden={localRemaining === 0}
              >
                <button
                  type="button"
                  className="btn btn-secondary load-more-btn"
                  id="load-more-local-btn"
                  onClick={() => setVisibleLocal((n) => n + 24)}
                >
                  Show more events ({localRemaining} left)
                </button>
              </div>

              <div
                className="online-divider"
                id="online-divider"
                hidden={onlineEvents.length === 0}
              >
                <div className="online-divider-line" />
                <span className="online-divider-label" id="online-divider-label">
                  Online &amp; Global Events ({onlineEvents.length}) — accessible from anywhere
                </span>
                <div className="online-divider-line" />
              </div>

              <div className="events-grid" id="events-grid-online">
                {onlineSlice.map((ev) => (
                  <EventCard
                    key={ev.id}
                    ev={ev}
                    isSaved={savedIds.has(ev.id)}
                    isNearest={Boolean(nearestEvent && ev.id === nearestEvent.id)}
                    onToggleSave={handleToggleSave}
                    onOpenBrief={openEventDetail}
                    onHoverEvent={setHighlightedEventId}
                  />
                ))}
              </div>
              <div
                className="load-more-wrap"
                id="load-more-online-wrap"
                hidden={onlineRemaining === 0}
              >
                <button
                  type="button"
                  className="btn btn-secondary load-more-btn"
                  id="load-more-online-btn"
                  onClick={() => setVisibleOnline((n) => n + 24)}
                >
                  Show more online events ({onlineRemaining} left)
                </button>
              </div>
            </>
          )}
        </section>
      </main>

      <footer className="site-footer">
        <div className="container footer-inner">
          <div>
            <strong className="footer-brand">EventScout</strong>
            <p className="footer-copy">
              Autonomously aggregates public listings from 22 open sources — APIs, RSS/Atom feeds,
              GitHub CFP datasets, and JSON-LD hubs — on a rolling schedule. Every event displays a
              grounded summary extracted directly from its source.
            </p>
            <div className="footer-feeds" aria-label="Subscription feeds">
              <a href="/feeds/all.xml" target="_blank" rel="noopener noreferrer">RSS Feed</a>
              <span aria-hidden="true">·</span>
              <a href="/calendars/all.ics" target="_blank" rel="noopener noreferrer">Calendar (.ics)</a>
              <span aria-hidden="true">·</span>
              <a href="/calendars/india.ics" target="_blank" rel="noopener noreferrer">India (.ics)</a>
              <span aria-hidden="true">·</span>
              <a href="/feeds/ctf.xml" target="_blank" rel="noopener noreferrer">CTFs RSS</a>
              <span aria-hidden="true">·</span>
              <a href="/feeds/paper_presentation.xml" target="_blank" rel="noopener noreferrer">CFPs RSS</a>
            </div>
          </div>
          <div className="footer-meta">
            <span>Your coordinates stay in your browser.</span>
            <span id="footer-last-sync">
              {lastSyncTimestamp ? `Last sync: ${relativeTime(lastSyncTimestamp)}` : "Last sync: —"}
            </span>
          </div>
        </div>
      </footer>

      <LocationModal
        open={locationModalOpen}
        dataMode={dataMode || "static"}
        presetCities={presetCities}
        knownPlaces={knownPlaces}
        statusText={locationModalStatus}
        onStatusChange={setLocationModalStatus}
        onClose={() => setLocationModalOpen(false)}
        onRequestGps={requestBrowserGps}
        onDetectIp={handleDetectIp}
        onSelectLocation={persistAndSetLocation}
      />

      <EventDetailDrawer
        event={activeDetailEvent}
        location={location}
        isSaved={Boolean(activeDetailEvent && savedIds.has(activeDetailEvent.id))}
        onClose={() => setActiveDetailEvent(null)}
        onToggleSave={handleToggleSave}
        onShowRouteOnMap={handleRouteEvent}
        onToast={showToast}
      />

      <CollectorDrawer
        open={collectorOpen}
        dataMode={dataMode || "static"}
        status={status}
        actionBusy={collectorBusy}
        onClose={() => setCollectorOpen(false)}
        onTriggerAction={handleCollectorAction}
      />

      <Toast message={toastMessage} />
    </>
  );
}
