import { useState } from "react";
import { CATEGORY_SINGULAR_LABELS, MODE_LABELS, SOURCE_LABELS } from "../constants";
import { formatDuration, formatRoadDistance } from "../services/tomtom";
import { formatDistance, formatIsoDate } from "../utils/format";
import HeroMap from "./HeroMap";

export default function NearestHero({
  location,
  events,
  nearestEvent,
  nearestIsFiltered,
  radiusKm,
  modeFilter,
  savedIds,
  highlightedEventId,
  gpsBannerDismissed,
  onUseGps,
  onDismissBanner,
  onOpenEventDetail,
  onToggleSave,
  onExpandMap,
  onRouteEvent,
}) {
  const [focusReq, setFocusReq] = useState(null);
  const [nearestRoute, setNearestRoute] = useState(null);
  const showGpsBanner = location.kind === "default" && !gpsBannerDismissed;

  const ev = nearestEvent;
  const activeRoute =
    ev && nearestRoute && nearestRoute.eventId === ev.id ? nearestRoute : null;
  const catName = ev ? CATEGORY_SINGULAR_LABELS[ev.category] || ev.category : "Syncing";
  const distText = ev
    ? ev.distance_km != null && ev.mode !== "online"
      ? activeRoute
        ? `${formatRoadDistance(activeRoute.distanceKm)} road`
        : (() => {
            const dfmt = formatDistance(ev.distance_km, ev.geo_precision);
            return dfmt === "In your city" ? dfmt : `${dfmt} away`;
          })()
      : "Online"
    : "—";
  const canLocate = Boolean(
    ev && ev.latitude != null && ev.longitude != null && ev.mode !== "online"
  );

  return (
    <section className="nearest-hero" id="nearest-hero" aria-labelledby="nearest-title">
      <div className="nearest-copy">
        <div className="eyebrow-row">
          <span className="eyebrow" id="nearest-eyebrow">
            {ev
              ? nearestIsFiltered
                ? `Nearest ${catName} to ${location.label}`
                : `Nearest Event to ${location.label}`
              : `Nearest to ${location.label}`}
          </span>
          <span className="eyebrow-sep" aria-hidden="true">·</span>
          <span className="eyebrow-note" id="nearest-scope-note">
            {ev ? `Via ${SOURCE_LABELS[ev.source] || ev.source}` : "Auto-collected from 22 live sources"}
          </span>
        </div>

        <h1 className="nearest-title" id="nearest-title">
          {ev ? ev.title : "Finding the nearest upcoming event…"}
        </h1>

        <div className="nearest-stats" id="nearest-stats">
          <span className="distance-pill" id="nearest-distance">{distText}</span>
          {activeRoute ? (
            <span className="eta-pill" id="nearest-eta">
              {formatDuration(activeRoute.durationSeconds)} drive
              {activeRoute.trafficDelayMin > 0 ? ` (+${activeRoute.trafficDelayMin}m)` : ""}
            </span>
          ) : null}
          <span className="cat-badge" id="nearest-category" data-cat={ev?.category || ""}>
            {catName}
          </span>
          <span className="mode-tag" id="nearest-mode">
            {ev ? MODE_LABELS[ev.mode] || ev.mode : ""}
          </span>
          <span className="mono-meta" id="nearest-date">
            {ev
              ? ev.date_display || (ev.deadline_date ? `Due ${formatIsoDate(ev.deadline_date)}` : "")
              : ""}
          </span>
        </div>

        <p className="nearest-summary" id="nearest-summary">
          {ev
            ? ev.summary
            : "EventScout autonomously gathers hackathons, paper presentations, workshops, ideathons, and technical conferences, then calculates great-circle distance from your current location."}
        </p>

        <div className="nearest-venue-line" id="nearest-venue-line">
          {ev?.location_display ? <span className="venue-item">{ev.location_display}</span> : null}
          {ev?.organizer ? <span className="venue-item">Hosted by {ev.organizer}</span> : null}
          {ev?.prize_text ? (
            <span className="venue-item">
              Prize: <strong>{ev.prize_text}</strong>
            </span>
          ) : null}
        </div>

        <div className="nearest-actions">
          <a
            href={ev?.url || "#"}
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-primary"
            id="nearest-open-link"
            hidden={!ev}
          >
            Open Event Page
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path d="M7 17L17 7" />
              <path d="M7 7h10v10" />
            </svg>
          </a>
          <button
            type="button"
            className="btn btn-secondary"
            id="nearest-brief-btn"
            hidden={!ev}
            onClick={() => ev && onOpenEventDetail(ev.id)}
          >
            Read Full Brief
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            id="nearest-map-btn"
            hidden={!canLocate}
            onClick={() => ev && setFocusReq({ ev, nonce: Date.now() })}
          >
            Locate on Map
          </button>
        </div>

        <div className="gps-banner" id="gps-banner" hidden={!showGpsBanner}>
          <span id="gps-banner-text">
            Showing distances from {location.label} (default).
          </span>
          <button type="button" className="inline-action" id="banner-use-gps-btn" onClick={onUseGps}>
            Use my GPS
          </button>
          <button
            type="button"
            className="inline-action muted"
            id="banner-dismiss-btn"
            aria-label="Dismiss location notice"
            onClick={onDismissBanner}
          >
            Dismiss
          </button>
        </div>
      </div>

      <HeroMap
        location={location}
        events={events}
        nearestEvent={nearestEvent}
        radiusKm={radiusKm}
        modeFilter={modeFilter}
        savedIds={savedIds}
        highlightedEventId={highlightedEventId}
        focusEventRequest={focusReq}
        onOpenEventDetail={onOpenEventDetail}
        onToggleSave={onToggleSave}
        onExpandMap={onExpandMap}
        onRouteEvent={onRouteEvent}
        onNearestRouteChange={setNearestRoute}
      />
    </section>
  );
}
