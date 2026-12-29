import { useEffect, useState } from "react";
import { CATEGORY_LABELS, MODE_LABELS, SOURCE_LABELS } from "../constants";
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
import { downloadIcs, formatDistance, formatIsoDate, relativeTime } from "../utils/format";

export default function EventDetailDrawer({
  event,
  location,
  isSaved,
  onClose,
  onToggleSave,
  onShowRouteOnMap,
  onToast,
}) {
  const [travelMode, setTravelMode] = useState("car");
  const [routeState, setRouteState] = useState({ loading: false, data: null, error: "" });
  const [expandedEventId, setExpandedEventId] = useState(null);

  const open = Boolean(event);
  const showDirections = isRoutableEvent(event);
  const tomtomReady = hasTomTomKey();
  const stepsExpanded = Boolean(event && expandedEventId === event.id);
  const eventId = event?.id ?? null;
  const eventLat = event?.latitude ?? null;
  const eventLng = event?.longitude ?? null;

  // Fetch accurate TomTom route whenever drawer opens on a routable event or travel mode changes
  useEffect(() => {
    if (!open || !showDirections || !tomtomReady || eventId == null) {
      queueMicrotask(() => setRouteState({ loading: false, data: null, error: "" }));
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
      toLat: eventLat,
      toLng: eventLng,
      travelMode,
      signal: controller.signal,
    })
      .then((res) => {
        if (cancelled) return;
        if (!res || res.unavailable) {
          setRouteState({
            loading: false,
            data: null,
            error: res?.reason || "No drivable route found between these coordinates.",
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
          error: "Could not reach TomTom routing right now.",
        });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [open, showDirections, tomtomReady, travelMode, location.lat, location.lng, eventId, eventLat, eventLng]);

  const catName = event ? CATEGORY_LABELS[event.category] || event.category : "";
  const modeName = event ? MODE_LABELS[event.mode] || event.mode : "";
  const srcName = event ? SOURCE_LABELS[event.source] || event.source : "";

  const stripParts = [];
  if (event) {
    if (event.distance_km != null && event.mode !== "online") {
      if (routeState.data && !routeState.data.sameSpot) {
        stripParts.push(
          `${formatRoadDistance(routeState.data.distanceKm)} road · ${formatDuration(
            routeState.data.durationSeconds
          )} from ${location.label}`
        );
      } else {
        const distLabel = formatDistance(event.distance_km, event.geo_precision);
        stripParts.push(
          distLabel === "In your city"
            ? `In your city · ${location.label}`
            : `${distLabel} from ${location.label}`
        );
      }
    } else {
      stripParts.push("Online · Participate from anywhere");
    }
    if (event.mode !== "online" && event.venue && event.venue !== event.city) {
      stripParts.push(event.venue.length > 48 ? `${event.venue.slice(0, 48)}…` : event.venue);
    }
    if (event.date_display) stripParts.push(event.date_display);
  }

  const facts = event?.highlights || [];
  const feeHighlight = facts.find((f) => /^Fee:\s*/i.test(f));

  const dlRows = [];
  if (event) {
    if (event.location_display) dlRows.push(["Location", event.location_display]);
    if (event.venue && event.venue !== event.location_display) {
      dlRows.push(["Venue", event.venue]);
    }
    if (event.date_display) dlRows.push(["Dates", event.date_display]);
    if (event.deadline_date) {
      dlRows.push(["Deadline", formatIsoDate(event.deadline_date)]);
    }
    if (event.is_paid === true) {
      dlRows.push([
        "Registration",
        feeHighlight ? feeHighlight.replace(/^Fee:\s*/i, "") : "Paid (check source)",
      ]);
    } else if (event.is_paid === false) {
      dlRows.push(["Registration", "Free"]);
    }
    if (event.prize_text) dlRows.push(["Prize Pool", event.prize_text]);
    if (event.team_size) dlRows.push(["Team Size", event.team_size]);
    if (event.registrations_count > 0) {
      dlRows.push(["Registrations", event.registrations_count.toLocaleString()]);
    }
    if (event.geo_precision === "venue") {
      dlRows.push(["Map Pin", "Verified venue/campus coordinates"]);
    } else if (event.geo_precision === "city") {
      dlRows.push(["Map Pin", "Approximate city-level pin — confirm exact hall on source page"]);
    } else if (event.geo_precision === "country") {
      dlRows.push([
        "Location Note",
        "Approximate country-level pin — verify exact venue on original page",
      ]);
    }
    dlRows.push(["Collected", relativeTime(event.updated_at || event.collected_at)]);
  }

  const rawDesc = (event?.raw_description || "").trim();
  const showRawDesc = Boolean(event && rawDesc && rawDesc.length > (event.summary || "").length + 30);

  const handleDownloadIcs = () => {
    if (!event) return;
    downloadIcs(event);
    onToast("Calendar file (.ics) downloaded");
  };

  return (
    <>
      <div className="backdrop" id="detail-backdrop" hidden={!open} onClick={onClose} />
      <aside
        className="drawer"
        id="detail-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="detail-title"
        hidden={!open}
      >
        <div className="drawer-header">
          <div className="drawer-badges" id="detail-badges">
            {event ? (
              <>
                <span className="cat-badge" data-cat={event.category}>
                  {catName}
                </span>
                <span className="mode-tag">{modeName}</span>
                <span className="source-label">{srcName}</span>
              </>
            ) : null}
          </div>
          <button
            type="button"
            className="icon-close"
            id="close-detail-btn"
            aria-label="Close event brief"
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="drawer-body">
          <h2 className="drawer-title" id="detail-title">
            {event?.title || ""}
          </h2>
          <p className="drawer-organizer" id="detail-organizer">
            {event
              ? event.organizer
                ? `Organized by ${event.organizer}`
                : `Listed via ${srcName}`
              : ""}
          </p>

          <div className="drawer-highlight-strip" id="detail-distance-strip">
            {stripParts.join(" · ")}
          </div>

          <section className="drawer-section">
            <h3>Event Summary</h3>
            <p className="drawer-summary" id="detail-summary">
              {event?.summary || ""}
            </p>
          </section>

          <section className="drawer-section" id="detail-facts-section" hidden={facts.length === 0}>
            <h3>Key Details</h3>
            <ul className="facts-list" id="detail-facts">
              {facts.map((fact, idx) => (
                <li key={`${idx}-${fact}`}>{fact}</li>
              ))}
            </ul>
          </section>

          <section className="drawer-section" id="detail-meta-section">
            <h3>Logistics</h3>
            <dl className="meta-dl" id="detail-meta-dl">
              {dlRows.map(([k, v]) => (
                <div key={k} style={{ display: "contents" }}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
              {event?.also_listed_on?.length ? (
                <div style={{ display: "contents" }}>
                  <dt>Also Listed</dt>
                  <dd className="also-listed-links">
                    {event.also_listed_on.map((alt) => (
                      <a
                        key={`${alt.source}-${alt.url}`}
                        href={alt.url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {SOURCE_LABELS[alt.source] || alt.source} ↗
                      </a>
                    ))}
                  </dd>
                </div>
              ) : null}
            </dl>
          </section>

          {showDirections ? (
            <section className="drawer-section drawer-directions-card" id="detail-directions-section">
              <div className="drawer-directions-head">
                <h3>Directions &amp; Route</h3>
                {tomtomReady ? <span className="tomtom-badge">TomTom Live</span> : null}
              </div>

              {tomtomReady ? (
                <>
                  <div className="route-mode-tabs" role="group" aria-label="Travel mode">
                    {TRAVEL_MODES.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        id={`detail-mode-${m.id}`}
                        className={`route-mode-btn ${travelMode === m.id ? "active" : ""}`}
                        aria-pressed={travelMode === m.id}
                        onClick={() => setTravelMode(m.id)}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>

                  {routeState.loading ? (
                    <p className="drawer-route-status">Fetching accurate TomTom route…</p>
                  ) : routeState.error ? (
                    <p className="drawer-route-status is-error">{routeState.error}</p>
                  ) : routeState.data ? (
                    <div className="drawer-route-summary" id="detail-route-summary">
                      <div className="drawer-route-metrics">
                        <strong className="route-metric-main">
                          {formatDuration(routeState.data.durationSeconds)}
                        </strong>
                        <span className="route-metric-sep">·</span>
                        <span className="route-metric-dist">
                          {formatRoadDistance(routeState.data.distanceKm)} by road
                        </span>
                        {routeState.data.trafficDelayMin > 0 ? (
                          <span className="route-delay-pill">
                            +{routeState.data.trafficDelayMin}m traffic
                          </span>
                        ) : travelMode === "car" || travelMode === "motorcycle" ? (
                          <span className="route-clear-pill">No major delay</span>
                        ) : null}
                      </div>

                      <div className="drawer-route-actions">
                        {onShowRouteOnMap ? (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            id="detail-show-route-btn"
                            onClick={() => onShowRouteOnMap(event, travelMode)}
                          >
                            Show route on map
                          </button>
                        ) : null}
                        {routeState.data.instructions?.length ? (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            id="detail-steps-toggle-btn"
                            onClick={() =>
                              setExpandedEventId((cur) => (cur === event.id ? null : event.id))
                            }
                          >
                            {stepsExpanded
                              ? "Hide turn-by-turn"
                              : `Turn-by-turn (${routeState.data.instructions.length})`}
                          </button>
                        ) : null}
                      </div>

                      {stepsExpanded && routeState.data.instructions?.length ? (
                        <ol className="route-steps-list" id="detail-route-steps">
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
                    </div>
                  ) : null}
                </>
              ) : (
                <p className="drawer-route-status">
                  Straight-line distance shown from {location.label}. Open Directions below for
                  turn-by-turn navigation.
                </p>
              )}
              {event?.geo_precision === "venue" ? (
                <p className="drawer-route-note">
                  Verified venue pin
                  {event.venue ? ` · Routing to ${event.venue}` : ""}.
                </p>
              ) : event?.geo_precision === "city" ? (
                <p className="drawer-route-note">
                  City-level pin only — external Directions searches by venue/campus name; verify
                  exact hall on the official page.
                </p>
              ) : null}
            </section>
          ) : null}

          <section className="drawer-section" id="detail-desc-section" hidden={!showRawDesc}>
            <h3>Source Overview</h3>
            <p className="drawer-raw-desc" id="detail-raw-desc">
              {showRawDesc ? rawDesc : ""}
            </p>
          </section>
        </div>

        <div className="drawer-footer">
          <a
            href={event?.url || "#"}
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-primary"
            id="detail-external-link"
          >
            Open Original Page ↗
          </a>
          <a
            href={showDirections ? buildExternalDirectionsUrl(event, location) : "#"}
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-secondary"
            id="detail-directions-link"
            hidden={!showDirections}
          >
            Directions
          </a>
          <button
            type="button"
            className="btn btn-secondary"
            id="detail-ics-btn"
            onClick={handleDownloadIcs}
          >
            Add .ics
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            id="detail-save-btn"
            onClick={() => event && onToggleSave(event.id)}
          >
            {isSaved ? "Saved" : "Save"}
          </button>
        </div>
      </aside>
    </>
  );
}
