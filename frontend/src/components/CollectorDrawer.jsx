import { REPO_ACTIONS_URL, SOURCE_LABELS } from "../constants";
import { formatTimeUntil, relativeTime } from "../utils/format";

export default function CollectorDrawer({
  open,
  dataMode,
  status,
  actionBusy,
  onClose,
  onTriggerAction,
}) {
  const isStaticMode = status?.mode === "static_pages" || dataMode === "static";
  const collecting = Boolean(status?.collecting);
  const latestSources = status?.last_run?.sources || {};
  const runs = status?.recent_runs || [];
  const sourceKeys = Object.keys(SOURCE_LABELS);

  const nextRunText = collecting
    ? "Sync in progress…"
    : isStaticMode
    ? `Auto-runs every ${Math.round((status?.interval_minutes || 360) / 60)}h via GitHub Actions`
    : `Next auto-sync: ${formatTimeUntil(status?.next_run_at)}`;

  const actionLabel = collecting
    ? "Collecting from 22 sources…"
    : actionBusy
    ? isStaticMode
      ? "Reloading snapshot…"
      : "Starting collection…"
    : isStaticMode
    ? "Reload Latest Snapshot"
    : "Collect Events Now";

  return (
    <>
      <div className="backdrop" id="collector-backdrop" hidden={!open} onClick={onClose} />
      <aside
        className="drawer"
        id="collector-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="collector-title"
        hidden={!open}
      >
        <div className="drawer-header">
          <span className="eyebrow">Autonomous Collection Engine</span>
          <button
            type="button"
            className="icon-close"
            id="close-collector-btn"
            aria-label="Close collector status"
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="drawer-body">
          <h2 className="drawer-title" id="collector-title">
            Live Feed &amp; Schedule
          </h2>
          <p className="drawer-summary" id="collector-intro">
            EventScout automatically polls 22 open event APIs, RSS/Atom feeds, community calendars,
            JSON-LD hubs, and CFP datasets in parallel, deduplicates cross-source listings, geocodes
            venues, and extracts concise summaries.
          </p>

          <div className="collector-kpis" id="collector-kpis">
            <div className="kpi-box">
              <div className="kpi-val">{status?.total_events ?? "—"}</div>
              <div className="kpi-label">Active events</div>
            </div>
            <div className="kpi-box">
              <div className="kpi-val">{status?.geocoded_in_person_events ?? "—"}</div>
              <div className="kpi-label">Mapped venues</div>
            </div>
            <div className="kpi-box">
              <div className="kpi-val">
                {status?.interval_minutes != null ? `${status.interval_minutes}m` : "—"}
              </div>
              <div className="kpi-label">Auto interval</div>
            </div>
          </div>

          <div className="collector-action-row">
            <button
              type="button"
              className="btn btn-primary"
              id="collect-now-btn"
              disabled={collecting || actionBusy}
              onClick={onTriggerAction}
            >
              {actionLabel}
            </button>
            <a
              href={status?.repo_actions_url || REPO_ACTIONS_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="btn btn-secondary"
              id="collector-actions-link"
              hidden={!isStaticMode}
            >
              View runs ↗
            </a>
            <span className="mono-meta" id="collector-next-run">
              {nextRunText}
            </span>
          </div>

          <section className="drawer-section">
            <h3>Source Health (Latest Run)</h3>
            <div id="collector-sources-list" className="sources-list">
              {sourceKeys.map((k) => {
                const info = latestSources[k];
                const totalForSrc = status?.counts_by_source?.[k] || 0;
                const st = info?.status || (totalForSrc > 0 ? "ok" : "empty");
                const meta = info
                  ? `${totalForSrc} stored · ${info.fetched} fetched · +${info.added} new · ${(
                      info.duration_ms / 1000
                    ).toFixed(1)}s`
                  : `${totalForSrc} stored`;
                return (
                  <div className="source-row" key={k}>
                    <div>
                      <div className="source-row-name">{SOURCE_LABELS[k] || k}</div>
                      <div className="source-row-meta">{meta}</div>
                    </div>
                    <span className={`status-pill ${st}`}>{st}</span>
                  </div>
                );
              })}
            </div>
          </section>

          <section className="drawer-section">
            <h3>Recent Collection Runs</h3>
            <div id="collector-runs-list" className="runs-list">
              {runs.length ? (
                runs.map((r) => (
                  <div className="run-row" key={r.id ?? `${r.trigger}-${r.started_at}`}>
                    <div>
                      <div className="source-row-name">
                        {r.trigger} run · {relativeTime(r.started_at)}
                      </div>
                      <div className="source-row-meta">
                        +{r.added_count} added · {r.updated_count} updated ·{" "}
                        {(r.duration_ms / 1000).toFixed(1)}s
                      </div>
                    </div>
                    <span className={`status-pill ${r.status}`}>{r.status}</span>
                  </div>
                ))
              ) : (
                <p className="mono-meta">No runs logged yet.</p>
              )}
            </div>
          </section>
        </div>
      </aside>
    </>
  );
}
