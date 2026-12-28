import { CATEGORY_LABELS, MODE_LABELS, SOURCE_LABELS } from "../constants";
import { downloadIcs, formatDistance, formatIsoDate, relativeTime } from "../utils/format";

export default function EventDetailDrawer({
  event,
  location,
  isSaved,
  onClose,
  onToggleSave,
  onToast,
}) {
  const open = Boolean(event);
  const catName = event ? CATEGORY_LABELS[event.category] || event.category : "";
  const modeName = event ? MODE_LABELS[event.mode] || event.mode : "";
  const srcName = event ? SOURCE_LABELS[event.source] || event.source : "";

  const stripParts = [];
  if (event) {
    if (event.distance_km != null && event.mode !== "online") {
      const distLabel = formatDistance(event.distance_km, event.geo_precision);
      stripParts.push(
        distLabel === "In your city"
          ? `In your city · ${location.label}`
          : `${distLabel} from ${location.label}`
      );
    } else {
      stripParts.push("Online · Participate from anywhere");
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
    if (event.geo_precision === "country") {
      dlRows.push([
        "Location Note",
        "Approximate country-level pin — verify exact venue on original page",
      ]);
    }
    dlRows.push(["Collected", relativeTime(event.updated_at || event.collected_at)]);
  }

  const rawDesc = (event?.raw_description || "").trim();
  const showRawDesc = Boolean(event && rawDesc && rawDesc.length > (event.summary || "").length + 30);

  const showDirections = Boolean(
    event &&
      event.latitude != null &&
      event.longitude != null &&
      event.mode !== "online" &&
      event.location_display !== "Location TBA" &&
      (event.geo_precision === "venue" || event.geo_precision === "city")
  );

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
            href={
              showDirections
                ? `https://www.google.com/maps/dir/?api=1&destination=${event.latitude},${event.longitude}`
                : "#"
            }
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
