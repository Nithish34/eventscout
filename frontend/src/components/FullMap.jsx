import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BASEMAPS,
  CATEGORY_COLORS,
  CATEGORY_KEYS,
  CATEGORY_LABELS,
  CATEGORY_SINGULAR_LABELS,
  FALLBACK_BASEMAPS,
  TRAFFIC_OVERLAY_URL,
} from "../constants";
import {
  buildExternalDirectionsUrl,
  fetchTomTomRoute,
  formatDuration,
  formatRoadDistance,
  formatStepDistance,
  hasTomTomKey,
  isRoutableEvent,
  TRAVEL_MODES,
} from "../services/tomtom";
import { escapeHtml, formatDistance, formatIsoDate, getUrgencyBadge } from "../utils/format";

function buildPopupHtml(ev, isSaved, origin) {
  const urgency = getUrgencyBadge(ev);
  const showDir = isRoutableEvent(ev);
  const dateLabel =
    ev.date_display || (ev.deadline_date ? `Due ${formatIsoDate(ev.deadline_date)}` : "");
  const locPart =
    ev.venue && ev.venue !== ev.city && ev.geo_precision === "venue"
      ? ev.venue.slice(0, 42)
      : ev.city || ev.location_display;
  const metaParts = [
    formatDistance(ev.distance_km, ev.geo_precision),
    locPart,
    dateLabel,
  ].filter(Boolean);

  return `
    <div class="popup-cat">${escapeHtml(CATEGORY_SINGULAR_LABELS[ev.category] || ev.category)}${
      urgency ? ` · ${escapeHtml(urgency.label)}` : ""
    }</div>
    <div class="popup-title">${escapeHtml(ev.title)}</div>
    <div class="popup-meta">${escapeHtml(metaParts.join(" · "))}</div>
    <div class="popup-summary">${escapeHtml((ev.summary || "").slice(0, 145))}${
      (ev.summary || "").length > 145 ? "…" : ""
    }</div>
    <div class="popup-actions">
      <button type="button" class="popup-btn" data-open-id="${ev.id}">Read brief</button>
      <button type="button" class="popup-btn-sec ${isSaved ? "saved" : ""}" data-save-id="${ev.id}">${
        isSaved ? "Saved" : "Save"
      }</button>
      ${
        showDir
          ? `<button type="button" class="popup-btn-sec" data-route-id="${ev.id}">Route</button>`
          : ""
      }
      ${
        showDir
          ? `<a class="popup-link" href="${escapeHtml(
              buildExternalDirectionsUrl(ev, origin)
            )}" target="_blank" rel="noopener noreferrer">Maps ↗</a>`
          : ""
      }
    </div>
  `;
}

export default function FullMap({
  visible,
  location,
  events,
  nearestEvent,
  activeCategory,
  radiusKm,
  modeFilter,
  savedOnly,
  savedIds,
  mapBounds,
  routeEventRequest,
  onClearRouteRequest,
  onSelectCategory,
  onChangeMapBounds,
  onRequestGps,
  onOpenEventDetail,
  onToggleSave,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const circleLayerRef = useRef(null);
  const routeLayerRef = useRef(null);
  const tileLayersRef = useRef([]);
  const trafficLayerRef = useRef(null);
  const markerMapRef = useRef(new Map());
  const hasFitOnceRef = useRef(false);
  const fellBackRef = useRef(false);
  const savedIdsRef = useRef(savedIds);
  const moveSearchRef = useRef(false);
  const onChangeBoundsRef = useRef(onChangeMapBounds);

  const [basemap, setBasemap] = useState("light");
  const [trafficOn, setTrafficOn] = useState(false);
  const [usingTomTom, setUsingTomTom] = useState(() => hasTomTomKey());
  const [searchAsMove, setSearchAsMove] = useState(false);
  const [pendingBounds, setPendingBounds] = useState(null);
  const [fitNonce, setFitNonce] = useState(0);
  const [focusedId, setFocusedId] = useState(null);

  // Active TomTom route state
  const [routeTarget, setRouteTarget] = useState(null);
  const [routeMode, setRouteMode] = useState("car");
  const [routeState, setRouteState] = useState({ loading: false, data: null, error: "" });
  const [routeStepsOpen, setRouteStepsOpen] = useState(false);

  const [leafletReady, setLeafletReady] = useState(
    () => typeof window !== "undefined" && typeof window.L !== "undefined"
  );

  useEffect(() => {
    savedIdsRef.current = savedIds;
  }, [savedIds]);

  useEffect(() => {
    moveSearchRef.current = searchAsMove;
  }, [searchAsMove]);

  useEffect(() => {
    onChangeBoundsRef.current = onChangeMapBounds;
  }, [onChangeMapBounds]);

  // Accept incoming route request (from HeroMap or EventDetailDrawer)
  useEffect(() => {
    if (!routeEventRequest?.ev) return;
    const { ev, mode } = routeEventRequest;
    queueMicrotask(() => {
      setRouteTarget(ev);
      setFocusedId(ev.id);
      if (mode && TRAVEL_MODES.some((m) => m.id === mode)) {
        setRouteMode(mode);
      }
      setRouteStepsOpen(false);
      onClearRouteRequest?.();
    });
  }, [routeEventRequest, onClearRouteRequest]);

  useEffect(() => {
    if (!visible || leafletReady) return undefined;
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (typeof window.L !== "undefined") {
        setLeafletReady(true);
        clearInterval(timer);
      } else if (tries > 24) {
        clearInterval(timer);
      }
    }, 250);
    return () => clearInterval(timer);
  }, [visible, leafletReady]);

  // Initialize Leaflet map once visible (explicit maxZoom required for MarkerClusterGroup)
  useEffect(() => {
    if (!visible || !leafletReady || mapRef.current || !containerRef.current) return;
    const L = window.L;
    const map = L.map(containerRef.current, {
      zoomControl: true,
      scrollWheelZoom: true,
      attributionControl: false,
      maxZoom: 18,
      minZoom: 2,
    }).setView([location.lat, location.lng], 5);

    const circleLayer = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);
    const clusterLayer =
      typeof L.markerClusterGroup === "function"
        ? L.markerClusterGroup({
            maxClusterRadius: 46,
            showCoverageOnHover: false,
            spiderfyOnMaxZoom: true,
            zoomToBoundsOnClick: true,
          })
        : L.layerGroup();
    clusterLayer.addTo(map);

    map.on("moveend", () => {
      const b = map.getBounds();
      const next = {
        south: Number(b.getSouth().toFixed(4)),
        west: Number(b.getWest().toFixed(4)),
        north: Number(b.getNorth().toFixed(4)),
        east: Number(b.getEast().toFixed(4)),
      };
      if (moveSearchRef.current && onChangeBoundsRef.current) {
        onChangeBoundsRef.current(next);
        setPendingBounds(null);
      } else {
        setPendingBounds(next);
      }
    });

    mapRef.current = map;
    circleLayerRef.current = circleLayer;
    routeLayerRef.current = routeLayer;
    layerRef.current = clusterLayer;
  }, [visible, leafletReady, location.lat, location.lng]);

  // Swap basemap tiles directly on map when user picks Light / Traffic / Dark
  useEffect(() => {
    const map = mapRef.current;
    if (!visible || !leafletReady || !map) return;
    const L = window.L;
    tileLayersRef.current.forEach((tl) => {
      try {
        map.removeLayer(tl);
      } catch {
        // Ignore already-removed layer
      }
    });
    const sourceMap = fellBackRef.current ? FALLBACK_BASEMAPS : BASEMAPS;
    const cfg = sourceMap[basemap] || sourceMap.light;
    const nextLayers = [];
    let loadedAny = false;
    let errCount = 0;

    const baseLayer = L.tileLayer(cfg.base, { maxZoom: cfg.maxZoom });
    baseLayer.on("tileload", () => {
      loadedAny = true;
    });
    baseLayer.on("tileerror", () => {
      errCount += 1;
      if (cfg.isTomTom && !loadedAny && !fellBackRef.current && errCount >= 2) {
        fellBackRef.current = true;
        setUsingTomTom(false);
        nextLayers.forEach((tl) => {
          try {
            map.removeLayer(tl);
          } catch {
            // Ignore
          }
        });
        const fbCfg = FALLBACK_BASEMAPS[basemap] || FALLBACK_BASEMAPS.light;
        const fbBase = L.tileLayer(fbCfg.base, { maxZoom: fbCfg.maxZoom }).addTo(map);
        const fbLayers = [fbBase];
        if (fbCfg.overlay) {
          fbLayers.push(
            L.tileLayer(fbCfg.overlay, {
              maxZoom: fbCfg.maxZoom,
              pane: "overlayPane",
            }).addTo(map)
          );
        }
        tileLayersRef.current = fbLayers;
      }
    });
    baseLayer.addTo(map);
    nextLayers.push(baseLayer);

    if (cfg.overlay) {
      const overlayLayer = L.tileLayer(cfg.overlay, {
        maxZoom: cfg.maxZoom,
        pane: "overlayPane",
        opacity: cfg.hasTraffic ? 0.85 : 1,
      }).addTo(map);
      nextLayers.push(overlayLayer);
    }
    tileLayersRef.current = nextLayers;
  }, [visible, leafletReady, basemap]);

  // Independent live TomTom traffic flow overlay toggle on any basemap
  useEffect(() => {
    const map = mapRef.current;
    if (!visible || !leafletReady || !map) return;
    const L = window.L;
    if (trafficLayerRef.current) {
      try {
        map.removeLayer(trafficLayerRef.current);
      } catch {
        // Ignore
      }
      trafficLayerRef.current = null;
    }
    const basemapAlreadyHasTraffic =
      !fellBackRef.current && BASEMAPS[basemap]?.hasTraffic;
    if (trafficOn && TRAFFIC_OVERLAY_URL && !fellBackRef.current && !basemapAlreadyHasTraffic) {
      trafficLayerRef.current = L.tileLayer(TRAFFIC_OVERLAY_URL, {
        maxZoom: 18,
        pane: "overlayPane",
        opacity: 0.85,
      }).addTo(map);
    }
  }, [visible, leafletReady, trafficOn, basemap]);

  useEffect(() => {
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
        layerRef.current = null;
        circleLayerRef.current = null;
        routeLayerRef.current = null;
        trafficLayerRef.current = null;
        tileLayersRef.current = [];
      }
    };
  }, []);

  // Fetch TomTom route when routeTarget or routeMode changes
  useEffect(() => {
    if (!visible || !routeTarget || !isRoutableEvent(routeTarget)) {
      return undefined;
    }
    if (!hasTomTomKey()) {
      queueMicrotask(() => {
        setRouteState({
          loading: false,
          data: null,
          error: "TomTom API key is not configured for live routing. Use Maps ↗ below.",
        });
      });
      return undefined;
    }

    const controller = new AbortController();
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) setRouteState({ loading: true, data: null, error: "" });
    });

    fetchTomTomRoute({
      fromLat: location.lat,
      fromLng: location.lng,
      toLat: routeTarget.latitude,
      toLng: routeTarget.longitude,
      travelMode: routeMode,
      signal: controller.signal,
    })
      .then((res) => {
        if (cancelled) return;
        if (!res || res.unavailable) {
          setRouteState({
            loading: false,
            data: null,
            error: res?.reason || "No road route available for this destination.",
          });
        } else {
          setRouteState({ loading: false, data: res, error: "" });
        }
      })
      .catch((err) => {
        if (cancelled || err?.name === "AbortError") return;
        setRouteState({
          loading: false,
          data: null,
          error: "Could not load TomTom route. Try again or open Maps ↗.",
        });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [visible, routeTarget, routeMode, location.lat, location.lng]);

  // Draw active route polyline and fit map bounds to the route
  useEffect(() => {
    const map = mapRef.current;
    const routeLayer = routeLayerRef.current;
    if (!visible || !leafletReady || !map || !routeLayer) return;
    const L = window.L;
    routeLayer.clearLayers();

    if (!routeTarget || !isRoutableEvent(routeTarget)) return;

    const pts = routeState.data?.points;
    if (pts && pts.length > 1) {
      L.polyline(pts, {
        color: "#ffffff",
        weight: 7,
        opacity: 0.9,
        lineJoin: "round",
        lineCap: "round",
      }).addTo(routeLayer);

      const line = L.polyline(pts, {
        color: routeMode === "pedestrian" ? "#1d4973" : "#0d5c54",
        weight: 4.5,
        opacity: 0.95,
        lineJoin: "round",
        lineCap: "round",
      }).addTo(routeLayer);

      // Highlight destination ring
      L.circleMarker([routeTarget.latitude, routeTarget.longitude], {
        radius: 11,
        color: "#b34919",
        weight: 3,
        fillColor: "#b34919",
        fillOpacity: 0.18,
      }).addTo(routeLayer);

      setTimeout(() => {
        map.invalidateSize();
        map.fitBounds(line.getBounds(), { padding: [48, 48], maxZoom: 15 });
      }, 60);
    } else if (routeState.loading || routeState.error) {
      const straight = L.polyline(
        [
          [location.lat, location.lng],
          [routeTarget.latitude, routeTarget.longitude],
        ],
        {
          color: "#b34919",
          weight: 2.5,
          dashArray: "6, 6",
          opacity: 0.7,
        }
      ).addTo(routeLayer);
      if (routeState.loading) {
        setTimeout(() => {
          map.invalidateSize();
          map.fitBounds(straight.getBounds(), { padding: [48, 48], maxZoom: 14 });
        }, 60);
      }
    }
  }, [visible, leafletReady, routeTarget, routeState, routeMode, location.lat, location.lng]);

  const startRoute = useCallback((ev, mode = "car") => {
    if (!isRoutableEvent(ev)) return;
    setRouteTarget(ev);
    setRouteMode(mode);
    setFocusedId(ev.id);
    setRouteStepsOpen(false);
    mapRef.current?.closePopup();
  }, []);

  const clearRoute = useCallback(() => {
    setRouteTarget(null);
    setRouteState({ loading: false, data: null, error: "" });
    setRouteStepsOpen(false);
    routeLayerRef.current?.clearLayers();
  }, []);

  const geoEvents = useMemo(() => {
    const visibleList = savedOnly ? events.filter((e) => savedIds.has(e.id)) : events;
    return visibleList.filter(
      (e) => e.latitude != null && e.longitude != null && e.mode !== "online"
    );
  }, [events, savedOnly, savedIds]);

  const legendCounts = useMemo(() => {
    const map = {};
    geoEvents.forEach((ev) => {
      map[ev.category] = (map[ev.category] || 0) + 1;
    });
    return map;
  }, [geoEvents]);

  // Render markers and optional radius ring
  useEffect(() => {
    if (!visible || !leafletReady || !mapRef.current || !layerRef.current || !circleLayerRef.current) {
      return;
    }
    const L = window.L;
    const map = mapRef.current;
    const layer = layerRef.current;
    const circleLayer = circleLayerRef.current;
    layer.clearLayers();
    circleLayer.clearLayers();
    markerMapRef.current.clear();

    const uLat = location.lat;
    const uLng = location.lng;
    const bounds = L.latLngBounds([[uLat, uLng]]);

    let radiusCircle = null;
    if (radiusKm && Number(radiusKm) > 0 && modeFilter !== "online") {
      radiusCircle = L.circle([uLat, uLng], {
        radius: Number(radiusKm) * 1000,
        color: "#0d5c54",
        weight: 1.75,
        dashArray: "6, 6",
        fillColor: "#0d5c54",
        fillOpacity: 0.06,
        interactive: false,
      }).addTo(circleLayer);
    }

    const userIcon = L.divIcon({
      className: "",
      html: `<div class="user-marker-dot" title="Your location"></div>`,
      iconSize: [14, 14],
      iconAnchor: [7, 7],
    });
    L.marker([uLat, uLng], { icon: userIcon, zIndexOffset: 1000 })
      .bindPopup(`<strong>Your location</strong><br/>${escapeHtml(location.label)}`)
      .addTo(circleLayer);

    geoEvents.forEach((ev) => {
      const isNearest = nearestEvent && ev.id === nearestEvent.id;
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
      marker.bindPopup(() => buildPopupHtml(ev, savedIdsRef.current?.has(ev.id), location), {
        maxWidth: 290,
      });
      marker.on("popupopen", (pe) => {
        setFocusedId(ev.id);
        const root = pe.popup.getElement();
        if (!root) return;
        const openBtn = root.querySelector("[data-open-id]");
        if (openBtn) {
          openBtn.addEventListener("click", () => onOpenEventDetail(Number(openBtn.dataset.openId)));
        }
        const routeBtn = root.querySelector("[data-route-id]");
        if (routeBtn) {
          routeBtn.addEventListener("click", () => startRoute(ev, routeMode));
        }
        const saveBtn = root.querySelector("[data-save-id]");
        if (saveBtn && onToggleSave) {
          saveBtn.addEventListener("click", () => {
            const id = Number(saveBtn.dataset.saveId);
            onToggleSave(id);
            const nowSaved = !saveBtn.classList.contains("saved");
            saveBtn.classList.toggle("saved", nowSaved);
            saveBtn.textContent = nowSaved ? "Saved" : "Save";
          });
        }
      });
      layer.addLayer(marker);
      markerMapRef.current.set(ev.id, marker);
      bounds.extend([ev.latitude, ev.longitude]);
    });

    const shouldFit = (!hasFitOnceRef.current && !mapBounds && !routeTarget) || fitNonce > 0;
    const t = setTimeout(() => {
      map.invalidateSize();
      if (shouldFit) {
        if (radiusCircle) {
          map.fitBounds(radiusCircle.getBounds(), { padding: [26, 26], maxZoom: 12 });
        } else if (geoEvents.length) {
          map.fitBounds(bounds, { padding: [36, 36], maxZoom: 11 });
        }
        hasFitOnceRef.current = true;
      }
    }, 90);
    return () => clearTimeout(t);
  }, [
    visible,
    leafletReady,
    location,
    geoEvents,
    nearestEvent,
    radiusKm,
    modeFilter,
    mapBounds,
    fitNonce,
    routeTarget,
    routeMode,
    startRoute,
    onOpenEventDetail,
    onToggleSave,
  ]);

  const handleSearchThisArea = () => {
    if (!mapRef.current) return;
    const b = mapRef.current.getBounds();
    const next = {
      south: Number(b.getSouth().toFixed(4)),
      west: Number(b.getWest().toFixed(4)),
      north: Number(b.getNorth().toFixed(4)),
      east: Number(b.getEast().toFixed(4)),
    };
    onChangeMapBounds?.(next);
    setPendingBounds(null);
  };

  const handleClearArea = () => {
    onChangeMapBounds?.(null);
    setPendingBounds(null);
    setFitNonce((n) => n + 1);
  };

  const handleFocusEvent = (ev) => {
    setFocusedId(ev.id);
    const map = mapRef.current;
    const marker = markerMapRef.current.get(ev.id);
    if (!map || !marker) return;
    const openIt = () => marker.openPopup();
    if (layerRef.current && typeof layerRef.current.zoomToShowLayer === "function") {
      layerRef.current.zoomToShowLayer(marker, openIt);
    } else {
      map.setView([ev.latitude, ev.longitude], Math.max(map.getZoom(), 11), { animate: true });
      openIt();
    }
  };

  const sidebarEvents = geoEvents.slice(0, 40);
  const currentBasemapHasTraffic = usingTomTom && Boolean(BASEMAPS[basemap]?.hasTraffic);

  return (
    <section
      id="full-map-section"
      className="full-map-section"
      aria-label="Full interactive event map"
      hidden={!visible}
    >
      <div className="full-map-bar">
        <span id="full-map-status">
          Showing <strong>{geoEvents.length}</strong> mapped in-person &amp; hybrid events
          {mapBounds ? " inside map area" : ` near ${location.label}`}
          {usingTomTom ? <span className="map-attrib-inline"> · TomTom Maps</span> : null}
        </span>
        <div className="full-map-controls">
          <div className="basemap-switch" role="group" aria-label="Map style">
            {Object.entries(BASEMAPS).map(([key, cfg]) => (
              <button
                key={key}
                type="button"
                id={`basemap-${key}-btn`}
                className={`basemap-btn ${basemap === key ? "active" : ""}`}
                aria-pressed={basemap === key}
                onClick={() => setBasemap(key)}
              >
                {cfg.label}
              </button>
            ))}
          </div>

          {TRAFFIC_OVERLAY_URL && !currentBasemapHasTraffic && usingTomTom ? (
            <button
              type="button"
              id="full-map-traffic-btn"
              className={`map-recenter-btn ${trafficOn ? "is-active" : ""}`}
              aria-pressed={trafficOn}
              onClick={() => setTrafficOn((on) => !on)}
            >
              {trafficOn ? "Traffic On" : "Traffic"}
            </button>
          ) : null}

          <label className="map-move-toggle" htmlFor="map-search-move-chk">
            <input
              type="checkbox"
              id="map-search-move-chk"
              checked={searchAsMove}
              onChange={(e) => setSearchAsMove(e.target.checked)}
            />
            <span>Search as I move</span>
          </label>

          {mapBounds ? (
            <button
              type="button"
              className="map-recenter-btn"
              id="full-map-clear-area-btn"
              onClick={handleClearArea}
            >
              Clear area
            </button>
          ) : null}

          <button
            type="button"
            className="map-recenter-btn"
            id="full-map-locate-btn"
            onClick={() => onRequestGps?.(false)}
          >
            Locate me
          </button>

          <button
            type="button"
            className="map-recenter-btn"
            id="full-map-fit-btn"
            onClick={() => setFitNonce((n) => n + 1)}
          >
            Fit all pins
          </button>
        </div>
      </div>

      {/* Interactive Category Legend */}
      <div className="map-legend-bar" id="map-legend-bar" aria-label="Filter map by category">
        {CATEGORY_KEYS.filter((k) => k !== "all").map((key) => {
          const count = legendCounts[key] || 0;
          const isActive = activeCategory === key;
          return (
            <button
              key={key}
              type="button"
              className={`legend-chip ${isActive ? "active" : ""} ${count === 0 ? "is-empty" : ""}`}
              data-legend-cat={key}
              onClick={() => onSelectCategory?.(isActive ? "all" : key)}
            >
              <span
                className="legend-dot"
                style={{ background: CATEGORY_COLORS[key] || "#0d5c54" }}
                aria-hidden="true"
              />
              <span>{CATEGORY_LABELS[key]}</span>
              <span className="legend-count">{count}</span>
            </button>
          );
        })}
      </div>

      <div className="full-map-layout">
        <div className="full-map-canvas-wrap">
          {pendingBounds && !searchAsMove ? (
            <button
              type="button"
              className="map-area-floating-btn"
              id="search-this-area-btn"
              onClick={handleSearchThisArea}
            >
              Search this area
            </button>
          ) : null}

          {/* Floating TomTom Directions / Route Panel */}
          {routeTarget ? (
            <div className="map-route-panel" id="map-route-panel" role="region" aria-label="Route directions">
              <div className="map-route-head">
                <div className="map-route-titles">
                  <span className="map-route-kicker">TomTom Directions</span>
                  <strong className="map-route-dest">{routeTarget.title}</strong>
                </div>
                <button
                  type="button"
                  className="map-route-close"
                  id="map-route-close-btn"
                  aria-label="Clear route"
                  onClick={clearRoute}
                >
                  ×
                </button>
              </div>

              <div className="route-mode-tabs" role="group" aria-label="Travel mode">
                {TRAVEL_MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    className={`route-mode-btn ${routeMode === m.id ? "active" : ""}`}
                    aria-pressed={routeMode === m.id}
                    onClick={() => setRouteMode(m.id)}
                  >
                    {m.label}
                  </button>
                ))}
              </div>

              {routeState.loading ? (
                <div className="map-route-status">Calculating live TomTom route…</div>
              ) : routeState.error ? (
                <div className="map-route-status is-error">{routeState.error}</div>
              ) : routeState.data ? (
                <>
                  <div className="map-route-metrics">
                    <span className="route-metric-main">
                      {formatDuration(routeState.data.durationSeconds)}
                    </span>
                    <span className="route-metric-sep">·</span>
                    <span className="route-metric-dist">
                      {formatRoadDistance(routeState.data.distanceKm)}
                    </span>
                    {routeState.data.trafficDelayMin > 0 ? (
                      <span className="route-delay-pill">
                        +{routeState.data.trafficDelayMin}m traffic
                      </span>
                    ) : routeMode === "car" || routeMode === "motorcycle" ? (
                      <span className="route-clear-pill">Clear traffic</span>
                    ) : null}
                  </div>
                  <div className="map-route-actions">
                    {routeState.data.instructions?.length ? (
                      <button
                        type="button"
                        className="route-steps-toggle"
                        id="map-route-steps-btn"
                        onClick={() => setRouteStepsOpen((o) => !o)}
                      >
                        {routeStepsOpen
                          ? "Hide steps"
                          : `Turn-by-turn (${routeState.data.instructions.length})`}
                      </button>
                    ) : null}
                    <a
                      href={buildExternalDirectionsUrl(routeTarget, location)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="route-ext-link"
                    >
                      Google Maps ↗
                    </a>
                  </div>
                  {routeStepsOpen && routeState.data.instructions?.length ? (
                    <ol className="route-steps-list map-route-steps" id="map-route-steps-list">
                      {routeState.data.instructions.map((step, idx) => (
                        <li key={`${idx}-${step.routeOffsetInMeters}`}>
                          <span className="route-step-msg">{step.message}</span>
                          {step.routeOffsetInMeters > 0 ? (
                            <span className="route-step-dist">
                              {formatStepDistance(step.routeOffsetInMeters)}
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ol>
                  ) : null}
                </>
              ) : null}
            </div>
          ) : null}

          <div id="full-map" className="full-map-canvas" ref={containerRef} />
        </div>

        <aside className="map-sidebar" id="map-sidebar" aria-label="Nearby mapped events">
          <div className="map-sidebar-head">
            <span>Closest on map</span>
            <span className="tab-count">{geoEvents.length}</span>
          </div>
          {sidebarEvents.length === 0 ? (
            <p className="map-sidebar-empty">
              No mapped events in this view. Zoom out or clear filters.
            </p>
          ) : (
            <div className="map-sidebar-list">
              {sidebarEvents.map((ev) => (
                <div
                  key={ev.id}
                  className={`map-sidebar-item ${focusedId === ev.id ? "active" : ""}`}
                >
                  <button
                    type="button"
                    className="map-sidebar-main-btn"
                    onClick={() => handleFocusEvent(ev)}
                  >
                    <div className="map-sidebar-meta">
                      <span
                        className="legend-dot"
                        style={{ background: CATEGORY_COLORS[ev.category] || "#0d5c54" }}
                        aria-hidden="true"
                      />
                      <span className="map-sidebar-cat">
                        {CATEGORY_SINGULAR_LABELS[ev.category] || ev.category}
                      </span>
                      <span className="map-sidebar-dist">
                        {formatDistance(ev.distance_km, ev.geo_precision)}
                      </span>
                    </div>
                    <div className="map-sidebar-title">{ev.title}</div>
                    <div className="map-sidebar-loc">
                      {ev.city || ev.location_display}
                      {ev.date_display ? ` · ${ev.date_display}` : ""}
                    </div>
                  </button>
                  {isRoutableEvent(ev) ? (
                    <div className="map-sidebar-item-actions">
                      <button
                        type="button"
                        className={`sidebar-route-btn ${routeTarget?.id === ev.id ? "active" : ""}`}
                        onClick={() => startRoute(ev, routeMode)}
                      >
                        Route
                      </button>
                      <button
                        type="button"
                        className="sidebar-brief-btn"
                        onClick={() => onOpenEventDetail(ev.id)}
                      >
                        Brief
                      </button>
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}
