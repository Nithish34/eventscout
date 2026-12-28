import { useEffect, useRef, useState } from "react";
import { CATEGORY_COLORS, CATEGORY_SINGULAR_LABELS } from "../constants";
import { escapeHtml, formatDistance, formatIsoDate } from "../utils/format";

function buildPopupHtml(ev, isNearest, isSaved) {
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
          ? `<a class="popup-link" href="https://www.google.com/maps/dir/?api=1&destination=${ev.latitude},${ev.longitude}" target="_blank" rel="noopener noreferrer">Directions ↗</a>`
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
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const markerMapRef = useRef(new Map());
  const tileOkRef = useRef(false);
  const savedIdsRef = useRef(savedIds);
  const [fallbackVisible, setFallbackVisible] = useState(false);
  const [leafletReady, setLeafletReady] = useState(
    () => typeof window !== "undefined" && typeof window.L !== "undefined"
  );

  useEffect(() => {
    savedIdsRef.current = savedIds;
  }, [savedIds]);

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
      }).setView([location.lat, location.lng], 6);

      const base = L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 16, attribution: "Tiles &copy; Esri" }
      );
      base.on("tileerror", () => {
        if (!tileOkRef.current) setFallbackVisible(true);
      });
      base.on("tileload", () => {
        tileOkRef.current = true;
        setFallbackVisible(false);
      });
      base.addTo(map);
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 16, pane: "overlayPane" }
      ).addTo(map);

      mapRef.current = map;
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
      }
    };
  }, []);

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

    if (
      nearestEvent &&
      nearestEvent.latitude != null &&
      nearestEvent.longitude != null &&
      nearestEvent.mode !== "online"
    ) {
      L.polyline(
        [
          [uLat, uLng],
          [nearestEvent.latitude, nearestEvent.longitude],
        ],
        {
          color: "#b34919",
          weight: 2,
          dashArray: "5, 6",
          opacity: 0.72,
        }
      ).addTo(layer);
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

      marker.bindPopup(() => buildPopupHtml(ev, isNearest, savedIdsRef.current?.has(ev.id)), {
        maxWidth: 278,
      });
      marker.on("popupopen", (pe) => {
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
  }, [leafletReady, location, events, nearestEvent, radiusKm, modeFilter, onOpenEventDetail, onToggleSave]);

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

  return (
    <div className="nearest-map-wrap" aria-label="Interactive nearby events map">
      <div id="hero-map" className="hero-map" ref={containerRef} />
      <div className="map-overlay-bar">
        <span id="map-caption">
          {radiusKm && modeFilter !== "online"
            ? `Showing ${Number(radiusKm).toLocaleString()} km ring around you`
            : "Click any pin to inspect a summary"}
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
