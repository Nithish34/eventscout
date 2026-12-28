"""Generate static RSS 2.0 XML feeds, iCalendar (.ics) subscriptions, and changes.json."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any

SITE_URL = "https://eventscout.nithishramesh634.workers.dev"

RSS_FEEDS = [
    ("all", "EventScout — All Upcoming Tech Events", None),
    ("hackathon", "EventScout — Hackathons", "hackathon"),
    ("paper_presentation", "EventScout — Paper Presentations & CFPs", "paper_presentation"),
    ("ctf", "EventScout — Cybersecurity CTFs", "ctf"),
    ("conference", "EventScout — Technical Conferences", "conference"),
    ("meetup", "EventScout — Tech Meetups", "meetup"),
]


def _rfc2822(iso_str: str | None) -> str:
    if iso_str:
        try:
            s = str(iso_str).replace("Z", "+00:00")
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return format_datetime(dt)
        except Exception:
            pass
    return format_datetime(datetime.now(timezone.utc))


def _ics_escape(val: str) -> str:
    return (
        str(val or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def build_rss_xml(title: str, events: list[dict[str, Any]], self_path: str, limit: int = 60) -> str:
    """Build valid RSS 2.0 XML for a list of EventScout event dicts."""
    now_rfc = format_datetime(datetime.now(timezone.utc))
    ranked = sorted(
        events,
        key=lambda e: (e.get("collected_at") or "", e.get("updated_at") or "", e.get("id") or 0),
        reverse=True,
    )[:limit]

    items_xml: list[str] = []
    for ev in ranked:
        ev_title = html.escape(ev.get("title") or "Untitled Event")
        ev_link = html.escape(ev.get("url") or f"{SITE_URL}/?event={ev.get('id', '')}")
        guid = f"eventscout-{ev.get('external_key') or ev.get('id')}"
        meta_bits = [
            b
            for b in [
                ev.get("category", "").replace("_", " ").title(),
                ev.get("mode", "").title(),
                ev.get("location_display") or "",
                ev.get("date_display") or "",
                f"Prize: {ev['prize_text']}" if ev.get("prize_text") else "",
            ]
            if b
        ]
        desc = " · ".join(meta_bits) + "\n\n" + (ev.get("summary") or "")
        items_xml.append(
            "    <item>\n"
            f"      <title>{ev_title}</title>\n"
            f"      <link>{ev_link}</link>\n"
            f'      <guid isPermaLink="false">{html.escape(guid)}</guid>\n'
            f"      <pubDate>{_rfc2822(ev.get('collected_at') or ev.get('updated_at'))}</pubDate>\n"
            f"      <category>{html.escape(ev.get('category') or 'event')}</category>\n"
            f"      <description>{html.escape(desc.strip())}</description>\n"
            "    </item>"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        f"    <title>{html.escape(title)}</title>\n"
        f"    <link>{SITE_URL}</link>\n"
        f'    <atom:link href="{SITE_URL}{self_path}" rel="self" type="application/rss+xml" />\n'
        "    <description>Autonomous feed of upcoming hackathons, paper presentations, CTFs, conferences, workshops, and meetups.</description>\n"
        "    <language>en</language>\n"
        f"    <lastBuildDate>{now_rfc}</lastBuildDate>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n</rss>\n"
    )


def build_ics_calendar(cal_name: str, events: list[dict[str, Any]], limit: int = 250) -> str:
    """Build valid RFC 5545 iCalendar feed for dated upcoming events."""
    dated = [
        ev
        for ev in events
        if (ev.get("start_date") or ev.get("deadline_date") or ev.get("end_date"))
    ]
    dated.sort(
        key=lambda e: str(e.get("deadline_date") or e.get("start_date") or e.get("end_date"))[:10]
    )

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//EventScout//Autonomous Event Feed//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(cal_name)}",
        "X-PUBLISHED-TTL:PT6H",
    ]
    for ev in dated[:limit]:
        s_raw = str(ev.get("start_date") or ev.get("deadline_date") or ev.get("end_date"))[:10].replace("-", "")
        e_raw = str(ev.get("end_date") or ev.get("start_date") or ev.get("deadline_date"))[:10].replace("-", "")
        if len(s_raw) != 8 or not s_raw.isdigit():
            continue
        if len(e_raw) != 8 or not e_raw.isdigit():
            e_raw = s_raw
        uid = f"eventscout-{ev.get('id')}@eventscout.workers.dev"
        summary = ev.get("title") or "Event"
        desc = f"{ev.get('summary') or ''}\n\nSource: {ev.get('source', '')}\nMore info: {ev.get('url', '')}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTART;VALUE=DATE:{s_raw}",
                f"DTEND;VALUE=DATE:{e_raw}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                f"LOCATION:{_ics_escape(ev.get('location_display') or 'Online')}",
                f"URL:{ev.get('url') or ''}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def generate_outbound_feeds(
    events: list[dict[str, Any]],
    dist_dir: Path,
    static_data_dir: Path | None = None,
    generated_at: str | None = None,
) -> dict[str, int]:
    """Write RSS feeds, iCal calendars, and changes.json into dist/."""
    feeds_dir = dist_dir / "feeds"
    cals_dir = dist_dir / "calendars"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    cals_dir.mkdir(parents=True, exist_ok=True)

    rss_count = 0
    for slug, title, cat in RSS_FEEDS:
        subset = events if cat is None else [e for e in events if e.get("category") == cat]
        xml = build_rss_xml(title, subset, f"/feeds/{slug}.xml")
        (feeds_dir / f"{slug}.xml").write_text(xml, encoding="utf-8")
        rss_count += 1

    india_events = [
        e
        for e in events
        if "india" in (e.get("country") or "").lower()
        or "india" in (e.get("location_display") or "").lower()
    ]
    calendars = [
        ("all", "EventScout — All Events", events),
        ("india", "EventScout — India Tech Events", india_events),
        ("ctf", "EventScout — Cybersecurity CTFs", [e for e in events if e.get("category") == "ctf"]),
        (
            "paper_presentation",
            "EventScout — Paper Presentations & CFPs",
            [e for e in events if e.get("category") == "paper_presentation"],
        ),
    ]
    for slug, name, subset in calendars:
        ics = build_ics_calendar(name, subset)
        (cals_dir / f"{slug}.ics").write_text(ics, encoding="utf-8")

    # Emit changes.json with newest 40 additions
    newest = sorted(
        events,
        key=lambda e: (e.get("collected_at") or "", e.get("id") or 0),
        reverse=True,
    )[:40]
    changes_payload = {
        "generated_at": generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "total_events": len(events),
        "new_event_ids": [e.get("id") for e in newest if e.get("id") is not None],
        "recent": [
            {
                "id": e.get("id"),
                "title": e.get("title"),
                "source": e.get("source"),
                "category": e.get("category"),
                "location_display": e.get("location_display"),
                "url": e.get("url"),
                "collected_at": e.get("collected_at"),
            }
            for e in newest[:20]
        ],
    }
    changes_text = json.dumps(changes_payload, ensure_ascii=False, separators=(",", ":"))
    (dist_dir / "static" / "data" / "changes.json").write_text(changes_text, encoding="utf-8")
    if static_data_dir is not None:
        static_data_dir.mkdir(parents=True, exist_ok=True)
        (static_data_dir / "changes.json").write_text(changes_text, encoding="utf-8")

    return {"rss_feeds": rss_count, "calendars": len(calendars)}
