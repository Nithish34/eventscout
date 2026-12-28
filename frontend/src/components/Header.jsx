import { relativeTime } from "../utils/format";

const META_MAP = {
  gps: "Live GPS · Change",
  manual: "Selected · Change",
  ip: "Approx. IP · Change",
  default: "Default · Change",
};

export default function Header({ location, status, onOpenLocation, onOpenCollector }) {
  const collecting = Boolean(status?.collecting);
  const last = status?.last_run?.finished_at || status?.generated_at;
  const syncLabel = collecting
    ? "Syncing…"
    : last
    ? `Synced ${relativeTime(last)}`
    : "Auto-Sync";

  return (
    <header className="site-header" role="banner">
      <div className="container header-inner">
        <a href="#top" className="brand" id="brand-home" aria-label="EventScout Home">
          <svg
            className="brand-mark"
            width="26"
            height="26"
            viewBox="0 0 28 28"
            fill="none"
            aria-hidden="true"
          >
            <circle cx="14" cy="14" r="12" stroke="currentColor" strokeWidth="2" />
            <path d="M14 5.5L17.2 14L14 22.5L10.8 14L14 5.5Z" fill="currentColor" opacity="0.16" />
            <path d="M14 6.5L16.5 14L14 14L11.5 14L14 6.5Z" fill="currentColor" />
            <circle cx="14" cy="14" r="2.2" fill="#FFFFFF" stroke="currentColor" strokeWidth="1.6" />
          </svg>
          <span className="brand-name">EventScout</span>
        </a>

        <div className="header-controls">
          <button
            type="button"
            className="location-trigger"
            id="open-location-btn"
            aria-haspopup="dialog"
            aria-controls="location-modal"
            onClick={onOpenLocation}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0Z" />
              <circle cx="12" cy="10" r="3" />
            </svg>
            <span className="location-trigger-text">
              <span id="header-location-label">{location.label}</span>
              <span id="header-location-meta" className="location-meta">
                {META_MAP[location.kind] || "Change"}
              </span>
            </span>
          </button>

          <button
            type="button"
            className={`sync-trigger ${collecting ? "syncing" : ""}`}
            id="open-collector-btn"
            aria-haspopup="dialog"
            aria-controls="collector-drawer"
            title="Autonomous collector status and manual refresh"
            onClick={onOpenCollector}
          >
            <svg
              id="sync-icon"
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path d="M21 12a9 9 0 1 1-2.64-6.36" />
              <polyline points="21 3 21 9 15 9" />
            </svg>
            <span id="header-sync-label">{syncLabel}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
