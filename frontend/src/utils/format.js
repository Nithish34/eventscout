export function formatDistance(km, precision) {
  if (km == null || Number.isNaN(Number(km))) return "Online";
  const val = Number(km);
  if (precision === "city" && val < 1.5) return "In your city";
  let txt;
  if (val < 1) txt = `${Math.max(100, Math.round(val * 1000))} m`;
  else if (val < 10) txt = `${val.toFixed(1)} km`;
  else txt = `${Math.round(val).toLocaleString()} km`;
  if (precision === "country") return `~${txt}`;
  return txt;
}

export function formatIsoDate(iso) {
  if (!iso) return "";
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return String(iso);
  const dt = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return dt.toLocaleDateString("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function relativeTime(isoStr) {
  if (!isoStr) return "never";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return isoStr;
  const diffSec = Math.round((Date.now() - dt.getTime()) / 1000);
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

export function formatTimeUntil(isoStr) {
  if (!isoStr) return "scheduled";
  const dt = new Date(isoStr);
  const diffMin = Math.round((dt.getTime() - Date.now()) / 60000);
  if (diffMin <= 0) return "due shortly";
  if (diffMin < 60) return `in ${diffMin} min`;
  const h = Math.floor(diffMin / 60);
  const m = diffMin % 60;
  return m ? `in ${h}h ${m}m` : `in ${h}h`;
}

export function todayUtcDate() {
  const now = new Date();
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
}

export function todayUtcIso() {
  return todayUtcDate().toISOString().slice(0, 10);
}

export function isExpiredEvent(ev) {
  const dates = [ev.end_date, ev.start_date, ev.deadline_date]
    .filter(Boolean)
    .map((d) => String(d).slice(0, 10));
  if (!dates.length) return false;
  dates.sort();
  return dates[dates.length - 1] < todayUtcIso();
}

export function isSoloEvent(ev) {
  const ts = String(ev.team_size || "").toLowerCase();
  return (
    ts.includes("individual") ||
    ts.trim() === "1" ||
    ts.startsWith("1–") ||
    ts.startsWith("1-")
  );
}

export function getUrgencyBadge(ev) {
  const raw = ev.deadline_date || ev.start_date || ev.end_date;
  if (!raw) return null;
  const match = String(raw).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return null;
  const target = new Date(
    Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  );
  const days = Math.round((target - todayUtcDate()) / 86400000);
  if (days < 0 || days > 7) return null;
  if (days === 0) return { label: "Today", urgent: true };
  if (days === 1) return { label: "1d left", urgent: true };
  if (days <= 3) return { label: `${days}d left`, urgent: true };
  return { label: `${days}d left`, urgent: false };
}

export function isClosingSoonEvent(ev) {
  return Boolean(getUrgencyBadge(ev));
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function downloadIcs(ev) {
  const startRaw = (ev.start_date || ev.deadline_date || new Date().toISOString())
    .slice(0, 10)
    .replace(/-/g, "");
  const endRaw = (ev.end_date || ev.start_date || ev.deadline_date || new Date().toISOString())
    .slice(0, 10)
    .replace(/-/g, "");
  const esc = (s) =>
    String(s || "")
      .replace(/\n/g, "\\n")
      .replace(/,/g, "\\,")
      .replace(/;/g, "\\;");
  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//EventScout//EN",
    "BEGIN:VEVENT",
    `UID:eventscout-${ev.id}@local`,
    `DTSTART;VALUE=DATE:${startRaw}`,
    `DTEND;VALUE=DATE:${endRaw}`,
    `SUMMARY:${esc(ev.title)}`,
    `DESCRIPTION:${esc(`${ev.summary}\n\nMore info: ${ev.url}`)}`,
    `LOCATION:${esc(ev.location_display || "Online")}`,
    `URL:${ev.url}`,
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");

  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${
    ev.title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .slice(0, 40) || "event"
  }.ics`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
