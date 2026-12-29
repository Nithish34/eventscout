import { useEffect, useRef, useState } from "react";
import { BASEMAPS, CATEGORY_COLORS, CATEGORY_SINGULAR_LABELS, FALLBACK_BASEMAPS } from "../constants";
import {
  buildExternalDirectionsUrl,
  fetchTomTomRoute,
  formatDuration,
  formatRoadDistance,
  hasTomTomKey,
  isRoutableEvent,
} from "../services/tomtom";
import { escapeHtml, formatDistance, formatIsoDate } from "../utils/format";

function buildPopupHtml(ev, isNearest, isSaved, origin, routeInfo) {
  const showDir = isRoutableEvent(ev);
  const dateLabel =
    ev.date_display || (ev.deadline_date ? `Due ${formatIsoDate(ev.deadline_date)}` : "");
  const distText =
    isNearest && routeInfo && !routeInfo.unavailable
      ? `${formatRoadDistance(routeInfo.distanceKm)} road · ${formatDuration(routeInfo.durationSeconds)}`
      : formatDistance(ev.distance_km, ev.geo_precision);
  const locPart =
    ev.venue && ev.venue !== ev.city && ev.geo_precision === "venue"
      ? ev.venue.slice(0, 42)
      : ev.city || ev.location_display;
  const metaParts = [distText, locPart, dateLabel].filter(Boolean);

  return `
    <div class="popup-cat">${escapeHtml(CATEGORY_SINGULAR_LABELS[ev.category] || ev.category)}${
      isNearest ? " · Nearest" : ""
    }</div>
    <div class="popup-title">${escapeHtml(ev.title)}</div>
    <div class="popup-meta">${escapeHtml(metaParts.join(" · "))}</div>
    <div class="popup-summary">${escapeHtml((ev.summary || "").slice(0, 140))}${
      (ev.summary || "").length > 140 ? "…" : ""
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

export default function HeroMap({
  location,
  events,
  nearestEvent,
  radiusKm,
  modeFilter,
  savedIds,
  highlightedEventId,
  focusEventRequest,
  onOpenEventDetail,
  onToggleSave,
  onExpandMap,
  onRouteEvent,
  onNearestRouteChange,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const routeLayerRef = useRef(null);
  const markerMapRef = useRef(new Map());
  const tileLayersRef = useRef([]);
  const tileOkRef = useRef(false);
  const fellBackRef = useRef(false);
  const savedIdsRef = useRef(savedIds);
  const nearestRouteRef = useRef(null);
  const [fallbackVisible, setFallbackVisible] = useState(false);
  const [usingTomTom, setUsingTomTom] = useState(() => hasTomTomKey());
  const [nearestRoute, setNearestRoute] = useState(null);
  const [leafletReady, setLeafletReady] = useState(
    () => typeof window !== "undefined" && typeof window.L !== "undefined"
  );

  useEffect(() => {
    savedIdsRef.current = savedIds;
  }, [savedIds]);

  useEffect(() => {
    nearestRouteRef.current = nearestRoute;
    onNearestRouteChange?.(nearestRoute);
  }, [nearestRoute, onNearestRouteChange]);

  useEffect(() => {
    if (leafletReady) return undefined;
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (typeof window.L !== "undefined") {
        setLeafletReady(true);
        clearInterval(timer);
      } else if (tries > 24) {
        setFallbackVisible(true);
        clearInterval(timer);
      }
    }, 250);
    return () => clearInterval(timer);
  }, [leafletReady]);

  useEffect(() => {
    if (!leafletReady || mapRef.current || !containerRef.current) return;
    const L = window.L;
    try {
      const map = L.map(containerRef.current, {
        zoomControl: true,
        scrollWheelZoom: false,
        attributionControl: false,
        maxZoom: 18,
      }).setView([location.lat, location.lng], 6);

      const attachFallbackTiles = () => {
        if (fellBackRef.current) return;
        fellBackRef.current = true;
        setUsingTomTom(false);
        tileLayersRef.current.forEach((tl) => {
          try {
            map.removeLayer(tl);
          } catch {
            // Ignore
          }
        });
        const fbCfg = FALLBACK_BASEMAPS.light;
        const fbBase = L.tileLayer(fbCfg.base, { maxZoom: fbCfg.maxZoom });
        fbBase.on("tileerror", () => {
          if (!tileOkRef.current) setFallbackVisible(true);
        });
        fbBase.on("tileload", () => {
          tileOkRef.current = true;
          setFallbackVisible(false);
        });
        fbBase.addTo(map);
        const layers = [fbBase];
        if (fbCfg.overlay) {
          const ov = L.tileLayer(fbCfg.overlay, {
            maxZoom: fbCfg.maxZoom,
            pane: "overlayPane",
          }).addTo(map);
          layers.push(ov);
        }
        tileLayersRef.current = layers;
      };

      const cfg = BASEMAPS.light;
      let errCount = 0;
      const base = L.tileLayer(cfg.base, { maxZoom: cfg.maxZoom });
      base.on("tileerror", () => {
        errCount += 1;
        if (cfg.isTomTom && !tileOkRef.current && errCount >= 2) {
          attachFallbackTiles();
        } else if (!tileOkRef.current) {
          setFallbackVisible(true);
        }
      });
      base.on("tileload", () => {
        tileOkRef.current = true;
        setFallbackVisible(false);
      });
      base.addTo(map);
      const layers = [base];
      if (cfg.overlay) {
        layers.push(
          L.tileLayer(cfg.overlay, { maxZoom: cfg.maxZoom, pane: "overlayPane" }).addTo(map)
        );
      }
      tileLayersRef.current = layers;

      mapRef.current = map;
      routeLayerRef.current = L.layerGroup().addTo(map);
      layerRef.current = L.layerGroup().addTo(map);
    } catch {
      queueMicrotask(() => setFallbackVisible(true));
    }
  }, [leafletReady, location.lat, location.lng]);

  useEffect(() => {
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
        layerRef.current = null;
        routeLayerRef.current = null;
        tileLayersRef.current = [];
      }
    };
  }, []);

  // Fetch accurate TomTom driving route for the nearest event
  const nearestCanRoute = isRoutableEvent(nearestEvent);
  const nearestId = nearestEvent?.id ?? null;
  const nearestLat = nearestEvent?.latitude ?? null;
  const nearestLng = nearestEvent?.longitude ?? null;
  useEffect(() => {
    if (!hasTomTomKey() || !nearestCanRoute || nearestId == null) {
      queueMicrotask(() => setNearestRoute(null));
      return undefined;
    }
    const controller = new AbortController();
    let cancelled = false;
    fetchTomTomRoute({
      fromLat: location.lat,
      fromLng: location.lng,
      toLat: nearestLat,
      toLng: nearestLng,
      travelMode: "car",
      signal: controller.signal,
    })
      .then((res) => {
        if (!cancelled) {
          setNearestRoute(res && !res.unavailable ? { ...res, eventId: nearestId } : null);
        }
      })
      .catch(() => {
        if (!cancelled) setNearestRoute(null);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [location.lat, location.lng, nearestCanRoute, nearestId, nearestLat, nearestLng]);

  // Draw route polyline separately so straight fallback swaps smoothly to real road polyline
  useEffect(() => {
    const routeLayer = routeLayerRef.current;
    if (!leafletReady || !routeLayer) return;
    const L = window.L;
    routeLayer.clearLayers();

    if (!isRoutableEvent(nearestEvent)) return;

    const matchingRoute =
      nearestRoute && nearestRoute.eventId === nearestEvent.id && nearestRoute.points?.length > 1
        ? nearestRoute
        : null;

    if (matchingRoute) {
      // Subtle white casing underneath road route for crisp contrast on TomTom tiles
      L.polyline(matchingRoute.points, {
        color: "#ffffff",
        weight: 6,
        opacity: 0.85,
        lineJoin: "round",
        lineCap: "round",
        interactive: false,
      }).addTo(routeLayer);
      L.polyline(matchingRoute.points, {
        color: "#b34919",
        weight: 3.5,
        opacity: 0.92,
        lineJoin: "round",
        lineCap: "round",
        interactive: false,
      }).addTo(routeLayer);
    } else {
      L.polyline(
        [
          [location.lat, location.lng],
          [nearestEvent.latitude, nearestEvent.longitude],
        ],
        {
          color: "#b34919",
          weight: 2,
          dashArray: "5, 6",
          opacity: 0.65,
          interactive: false,
        }
      ).addTo(routeLayer);
    }
  }, [leafletReady, location.lat, location.lng, nearestEvent, nearestRoute]);

  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!leafletReady || !map || !layer) return;
    const L = window.L;

    layer.clearLayers();
    markerMapRef.current.clear();

    const uLat = location.lat;
    const uLng = location.lng;

    // Optional radius ring overlay when user filters by distance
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
      }).addTo(layer);
    }

    const userIcon = L.divIcon({
      className: "",
      html: `<div class="user-marker-dot" title="Your location"></div>`,
      iconSize: [14, 14],
      iconAnchor: [7, 7],
    });
    L.marker([uLat, uLng], { icon: userIcon, zIndexOffset: 1000 })
      .bindPopup(`<strong>Your location</strong><br/>${escapeHtml(location.label)}`)
      .addTo(layer);

    const geoEvents = events.filter(
      (e) => e.latitude != null && e.longitude != null && e.mode !== "online"
    );
    if (
      nearestEvent &&
      nearestEvent.latitude != null &&
      nearestEvent.longitude != null &&
      nearestEvent.mode !== "online" &&
      !geoEvents.some((e) => e.id === nearestEvent.id)
    ) {
      geoEvents.unshift(nearestEvent);
    }

    geoEvents.slice(0, 100).forEach((ev) => {
      const isNearest = nearestEvent && ev.id === nearestEvent.id;
      const color = CATEGORY_COLORS[ev.category] || "#0d5c54";
      const icon = L.divIcon({
        className: "",
        html: `<div class="event-marker-dot ${isNearest ? "nearest" : ""}" data-marker-id="${ev.id}" style="background:${
          isNearest ? "#b34919" : color
        }"></div>`,
        iconSize: isNearest ? [18, 18] : [13, 13],
        iconAnchor: isNearest ? [9, 9] : [6.5, 6.5],
      });

      const marker = L.marker([ev.latitude, ev.longitude], {
        icon,
        zIndexOffset: isNearest ? 900 : 100,
      }).addTo(layer);

      marker.bindPopup(
        () =>
          buildPopupHtml(
            ev,
            isNearest,
            savedIdsRef.current?.has(ev.id),
            location,
            isNearest && nearestRouteRef.current?.eventId === ev.id
              ? nearestRouteRef.current
              : null
          ),
        { maxWidth: 286 }
      );
      marker.on("popupopen", (pe) => {
        const root = pe.popup.getElement();
        if (!root) return;
        const openBtn = root.querySelector("[data-open-id]");
        if (openBtn) {
          openBtn.addEventListener("click", () => onOpenEventDetail(Number(openBtn.dataset.openId)));
        }
        const routeBtn = root.querySelector("[data-route-id]");
        if (routeBtn && onRouteEvent) {
          routeBtn.addEventListener("click", () => onRouteEvent(ev, "car"));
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
      markerMapRef.current.set(ev.id, marker);
    });

    if (radiusCircle) {
      map.fitBounds(radiusCircle.getBounds(), { padding: [18, 18], maxZoom: 12 });
    } else if (
      nearestEvent &&
      nearestEvent.latitude != null &&
      nearestEvent.longitude != null &&
      nearestEvent.mode !== "online"
    ) {
      const bounds = L.latLngBounds([
        [uLat, uLng],
        [nearestEvent.latitude, nearestEvent.longitude],
      ]);
      geoEvents.slice(0, 6).forEach((e) => {
        if (
          e.distance_km != null &&
          e.distance_km < Math.max(80, (nearestEvent.distance_km || 0) * 2.5)
        ) {
          bounds.extend([e.latitude, e.longitude]);
        }
      });
      map.fitBounds(bounds, { padding: [38, 38], maxZoom: 11 });
    } else {
      map.setView([uLat, uLng], 5);
    }

    const t = setTimeout(() => map.invalidateSize(), 120);
    return () => clearTimeout(t);
  }, [
    leafletReady,
    location,
    events,
    nearestEvent,
    radiusKm,
    modeFilter,
    onOpenEventDetail,
    onToggleSave,
    onRouteEvent,
  ]);

  // Subtle hover sync between event cards and map pins
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    el.querySelectorAll(".event-marker-dot.hovered").forEach((node) => {
      node.classList.remove("hovered");
    });
    if (highlightedEventId != null) {
      const target = el.querySelector(`[data-marker-id="${highlightedEventId}"]`);
      if (target) target.classList.add("hovered");
    }
  }, [highlightedEventId]);

  useEffect(() => {
    if (!focusEventRequest || !mapRef.current) return;
    const { ev } = focusEventRequest;
    if (ev && ev.latitude != null && ev.longitude != null) {
      mapRef.current.setView([ev.latitude, ev.longitude], 11, { animate: true });
      const marker = markerMapRef.current.get(ev.id);
      if (marker) marker.openPopup();
      containerRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [focusEventRequest]);

  const handleRecenter = () => {
    if (mapRef.current) {
      mapRef.current.setView([location.lat, location.lng], 8, { animate: true });
    }
  };

  let captionText = "Click any pin to inspect a summary";
  if (radiusKm && modeFilter !== "online") {
    captionText = `Showing ${Number(radiusKm).toLocaleString()} km ring around you`;
  } else if (nearestRoute && nearestEvent && nearestRoute.eventId === nearestEvent.id) {
    const delayPart =
      nearestRoute.trafficDelayMin > 0 ? ` · +${nearestRoute.trafficDelayMin}m traffic` : "";
    captionText = `${formatRoadDistance(nearestRoute.distanceKm)} road · ${formatDuration(
      nearestRoute.durationSeconds
    )}${delayPart}`;
  }

  return (
    <div className="nearest-map-wrap" aria-label="Interactive nearby events map">
      <div id="hero-map" className="hero-map" ref={containerRef} />
      <div className="map-overlay-bar">
        <span id="map-caption">
          {captionText}
          {usingTomTom ? <span className="map-attrib-inline"> · TomTom</span> : null}
        </span>
        <div className="map-overlay-actions">
          {onExpandMap ? (
            <button
              type="button"
              className="map-recenter-btn"
              id="hero-expand-map-btn"
              title="Open full clustered map view"
              onClick={onExpandMap}
            >
              Expand
            </button>
          ) : null}
          <button
            type="button"
            className="map-recenter-btn"
            id="map-recenter-btn"
            title="Recenter on your location"
            onClick={handleRecenter}
          >
            Center
          </button>
        </div>
      </div>
      <div className="map-fallback" id="map-fallback" hidden={!fallbackVisible}>
        <p>
          Interactive map tiles couldn&apos;t load offline. All event distances and summaries
          remain fully available below.
        </p>
      </div>
    </div>
  );
}
