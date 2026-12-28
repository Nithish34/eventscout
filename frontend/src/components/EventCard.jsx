import { CATEGORY_SINGULAR_LABELS, MODE_LABELS, SOURCE_LABELS } from "../constants";
import { formatDistance, formatIsoDate, getUrgencyBadge } from "../utils/format";

export default function EventCard({
  ev,
  isSaved,
  isNearest,
  onToggleSave,
  onOpenBrief,
  onHoverEvent,
}) {
  const catName = CATEGORY_SINGULAR_LABELS[ev.category] || ev.category;
  const modeName = MODE_LABELS[ev.mode] || ev.mode;
  const srcName = SOURCE_LABELS[ev.source] || ev.source;
  const distText =
    ev.mode === "online"
      ? "Online"
      : ev.distance_km != null
      ? formatDistance(ev.distance_km, ev.geo_precision)
      : "Location TBA";

  const urgency = getUrgencyBadge(ev);
  const dateLabel =
    ev.date_display || (ev.deadline_date ? `Due ${formatIsoDate(ev.deadline_date)}` : "");

  return (
    <article
      className={`event-card ${isNearest ? "is-nearest" : ""}`}
      data-id={ev.id}
      onMouseEnter={() => onHoverEvent?.(ev.id)}
      onMouseLeave={() => onHoverEvent?.(null)}
    >
      <div className="card-top">
        <div className="card-top-left">
          <span className="cat-badge" data-cat={ev.category}>{catName}</span>
          <span className="mode-tag">{modeName}</span>
          {urgency ? (
            <span className={`urgency-badge ${urgency.urgent ? "urgent" : ""}`}>
              {urgency.label}
            </span>
          ) : null}
        </div>
        <span
          className={`card-distance ${ev.mode === "online" ? "online" : ""}`}
          title={
            ev.geo_precision === "country"
              ? "Approximate country-level distance"
              : "Distance from your current location"
          }
        >
          {distText}
        </span>
      </div>

      <h3 className="card-title">
        <a href={ev.url} target="_blank" rel="noopener noreferrer">
          {ev.title}
        </a>
      </h3>
      <p className="card-org">{ev.organizer || "\u00a0"}</p>

      <p className="card-summary">{ev.summary}</p>

      <div className="card-facts">
        {dateLabel ? <span className="card-fact">{dateLabel}</span> : null}
        {ev.mode !== "online" && ev.location_display ? (
          <span className="card-fact">{ev.location_display}</span>
        ) : null}
        {ev.prize_text ? (
          <span className="card-fact prize">{ev.prize_text}</span>
        ) : ev.team_size ? (
          <span className="card-fact">{ev.team_size}</span>
        ) : null}
        {!dateLabel && !(ev.mode !== "online" && ev.location_display) && !ev.prize_text && !ev.team_size ? (
          <span className="card-fact">Open for registration</span>
        ) : null}
      </div>

      <div className="card-footer">
        <span className="source-label">{srcName}</span>
        <div className="card-actions">
          <button
            type="button"
            className={`card-icon-btn ${isSaved ? "saved" : ""}`}
            data-save-id={ev.id}
            aria-label={isSaved ? "Remove from saved" : "Save event"}
            aria-pressed={isSaved}
            title={isSaved ? "Saved" : "Save event"}
            onClick={() => onToggleSave(ev.id)}
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill={isSaved ? "currentColor" : "none"}
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
          </button>
          <button
            type="button"
            className="card-text-btn"
            data-brief-id={ev.id}
            onClick={() => onOpenBrief(ev.id)}
          >
            Brief
          </button>
          <a
            className="card-ext-link"
            href={ev.url}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open ↗
          </a>
        </div>
      </div>
    </article>
  );
}
