import { useEffect, useMemo, useRef, useState } from "react";
import {
  BASEMAPS,
  CATEGORY_COLORS,
  CATEGORY_KEYS,
  CATEGORY_LABELS,
  CATEGORY_SINGULAR_LABELS,
} from "../constants";
import { escapeHtml, formatDistance, formatIsoDate, getUrgencyBadge } from "../utils/format";

function buildPopupHtml(ev, isSaved) {
  const urgency = getUrgencyBadge(ev);
  const showDir =
    ev.latitude != null &&
    ev.longitude != null &&
    ev.mode !== "online" &&
    ev.location_display !== "Location TBA" &&
    (ev.geo_precision === "venue" || ev.geo_precision === "city");
  const dateLabel =
    ev.date_display || (ev.deadline_date ? `Due ${formatIsoDate(ev.deadline_date)}` : "");
  const metaParts = [
    formatDistance(ev.distance_km, ev.geo_precision),
    ev.city || ev.location_display,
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
          ? `<a class="popup-link" href="https://www.google.com/maps/dir/?api=1&destination=${ev.latitude},${ev.longitude}" target="_blank" rel="noopener noreferrer">Directions ↗</a>`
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
  const tileLayersRef = useRef([]);
  const markerMapRef = useRef(new Map());
  const hasFitOnceRef = useRef(false);
  const savedIdsRef = useRef(savedIds);
  const moveSearchRef = useRef(false);
  const onChangeBoundsRef = useRef(onChangeMapBounds);

  const [basemap, setBasemap] = useState("light");
  const [searchAsMove, setSearchAsMove] = useState(false);
  const [pendingBounds, setPendingBounds] = useState(null);
  const [fitNonce, setFitNonce] = useState(0);
  const [focusedId, setFocusedId] = useState(null);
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
    layerRef.current = clusterLayer;
  }, [visible, leafletReady, location.lat, location.lng]);

  // Swap basemap tiles directly on map when user picks Light / Street / Dark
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
    const nextLayers = [];
    const cfg = BASEMAPS[basemap] || BASEMAPS.light;
    const baseLayer = L.tileLayer(cfg.base, { maxZoom: cfg.maxZoom }).addTo(map);
    nextLayers.push(baseLayer);
    if (cfg.overlay) {
      const overlayLayer = L.tileLayer(cfg.overlay, {
        maxZoom: cfg.maxZoom,
        pane: "overlayPane",
      }).addTo(map);
      nextLayers.push(overlayLayer);
    }
    tileLayersRef.current = nextLayers;
  }, [visible, leafletReady, basemap]);

  useEffect(() => {
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
        layerRef.current = null;
        circleLayerRef.current = null;
        tileLayersRef.current = [];
      }
    };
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
      marker.bindPopup(() => buildPopupHtml(ev, savedIdsRef.current?.has(ev.id)), {
        maxWidth: 280,
      });
      marker.on("popupopen", (pe) => {
        setFocusedId(ev.id);
        const root = pe.popup.getElement();
        if (!root) return;
        const openBtn = root.querySelector("[data-open-id]");
        if (openBtn) {
          openBtn.addEventListener("click", () => onOpenEventDetail(Number(openBtn.dataset.openId)));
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

    const shouldFit = (!hasFitOnceRef.current && !mapBounds) || fitNonce > 0;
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
                <button
                  key={ev.id}
                  type="button"
                  className={`map-sidebar-item ${focusedId === ev.id ? "active" : ""}`}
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
              ))}
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}
