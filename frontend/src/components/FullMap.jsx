import { useEffect, useMemo, useRef, useState } from "react";
import { CATEGORY_COLORS, CATEGORY_SINGULAR_LABELS } from "../constants";
import { escapeHtml, formatDistance, getUrgencyBadge } from "../utils/format";

export default function FullMap({
  visible,
  location,
  events,
  nearestEvent,
  savedOnly,
  savedIds,
  onOpenEventDetail,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const hasFitOnceRef = useRef(false);
  const [fitNonce, setFitNonce] = useState(0);
  const [leafletReady, setLeafletReady] = useState(
    () => typeof window !== "undefined" && typeof window.L !== "undefined"
  );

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

  useEffect(() => {
    if (!visible || !leafletReady || mapRef.current || !containerRef.current) return;
    const L = window.L;
    const map = L.map(containerRef.current, {
      zoomControl: true,
      scrollWheelZoom: true,
      attributionControl: false,
    }).setView([location.lat, location.lng], 5);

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

    mapRef.current = map;
    layerRef.current = clusterLayer;
  }, [visible, leafletReady, location.lat, location.lng]);

  useEffect(() => {
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
        layerRef.current = null;
      }
    };
  }, []);

  const geoEvents = useMemo(() => {
    const visibleList = savedOnly ? events.filter((e) => savedIds.has(e.id)) : events;
    return visibleList.filter(
      (e) => e.latitude != null && e.longitude != null && e.mode !== "online"
    );
  }, [events, savedOnly, savedIds]);

  useEffect(() => {
    if (!visible || !leafletReady || !mapRef.current || !layerRef.current) return;
    const L = window.L;
    const map = mapRef.current;
    const layer = layerRef.current;
    layer.clearLayers();

    const uLat = location.lat;
    const uLng = location.lng;
    const bounds = L.latLngBounds([[uLat, uLng]]);

    const userIcon = L.divIcon({
      className: "",
      html: `<div class="user-marker-dot" title="Your location"></div>`,
      iconSize: [14, 14],
      iconAnchor: [7, 7],
    });
    L.marker([uLat, uLng], { icon: userIcon, zIndexOffset: 1000 })
      .bindPopup(`<strong>Your location</strong><br/>${escapeHtml(location.label)}`)
      .addTo(layer);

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
      const urgency = getUrgencyBadge(ev);
      const popupHtml = `
        <div class="popup-cat">${escapeHtml(CATEGORY_SINGULAR_LABELS[ev.category] || ev.category)}${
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
        if (btn) {
          btn.addEventListener("click", () => onOpenEventDetail(Number(btn.dataset.openId)));
        }
      });
      layer.addLayer(marker);
      bounds.extend([ev.latitude, ev.longitude]);
    });

    const shouldFit = !hasFitOnceRef.current || fitNonce > 0;
    const t = setTimeout(() => {
      map.invalidateSize();
      if (shouldFit && geoEvents.length) {
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 11 });
        hasFitOnceRef.current = true;
      }
    }, 80);
    return () => clearTimeout(t);
  }, [visible, leafletReady, location, geoEvents, nearestEvent, fitNonce, onOpenEventDetail]);

  return (
    <section
      id="full-map-section"
      className="full-map-section"
      aria-label="Full interactive event map"
      hidden={!visible}
    >
      <div className="full-map-bar">
        <span id="full-map-status">
          Showing {geoEvents.length} mapped in-person &amp; hybrid events near {location.label}
        </span>
        <button
          type="button"
          className="map-recenter-btn"
          id="full-map-fit-btn"
          onClick={() => setFitNonce((n) => n + 1)}
        >
          Fit all pins
        </button>
      </div>
      <div id="full-map" className="full-map-canvas" ref={containerRef} />
    </section>
  );
}
