"""SQLite storage layer for EventScout."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "events.db"

_local = threading.local()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_db_path() -> Path:
    custom = os.environ.get("EVENTSCOUT_DB_PATH")
    return Path(custom) if custom else DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Path | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_key TEXT NOT NULL UNIQUE,
                fingerprint TEXT NOT NULL,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                mode TEXT NOT NULL,
                summary TEXT NOT NULL,
                raw_description TEXT NOT NULL DEFAULT '',
                highlights_json TEXT NOT NULL DEFAULT '[]',
                organizer TEXT NOT NULL DEFAULT '',
                venue TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                country TEXT NOT NULL DEFAULT '',
                location_display TEXT NOT NULL DEFAULT '',
                latitude REAL,
                longitude REAL,
                geo_precision TEXT NOT NULL DEFAULT 'none',
                start_date TEXT,
                end_date TEXT,
                deadline_date TEXT,
                date_display TEXT NOT NULL DEFAULT '',
                prize_text TEXT NOT NULL DEFAULT '',
                team_size TEXT NOT NULL DEFAULT '',
                is_paid INTEGER,
                registrations_count INTEGER,
                themes_json TEXT NOT NULL DEFAULT '[]',
                eligibility_json TEXT NOT NULL DEFAULT '[]',
                url TEXT NOT NULL,
                image_url TEXT NOT NULL DEFAULT '',
                collected_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_events_category ON events(category);
            CREATE INDEX IF NOT EXISTS idx_events_mode ON events(mode);
            CREATE INDEX IF NOT EXISTS idx_events_source ON events(source);
            CREATE INDEX IF NOT EXISTS idx_events_active ON events(is_active);
            CREATE INDEX IF NOT EXISTS idx_events_fingerprint ON events(fingerprint);
            CREATE INDEX IF NOT EXISTS idx_events_lat_lng ON events(latitude, longitude);

            CREATE TABLE IF NOT EXISTS collector_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                trigger TEXT NOT NULL,
                status TEXT NOT NULL,
                sources_json TEXT NOT NULL DEFAULT '{}',
                added_count INTEGER NOT NULL DEFAULT 0,
                updated_count INTEGER NOT NULL DEFAULT 0,
                total_active INTEGER NOT NULL DEFAULT 0,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                error_message TEXT
            );

            CREATE TABLE IF NOT EXISTS geocode_cache (
                query_key TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                precision TEXT NOT NULL,
                cached_at TEXT NOT NULL
            );
            """
        )
        # Safe additive migration for pre-existing local SQLite databases
        cols = {r[1] for r in conn.execute("PRAGMA table_info(events)").fetchall()}
        if "eligibility_json" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN eligibility_json TEXT NOT NULL DEFAULT '[]'")
        conn.commit()
    finally:
        conn.close()


def upsert_event(conn: sqlite3.Connection, event: dict[str, Any]) -> str:
    """Insert or update an event. Returns 'added' or 'updated'."""
    now = utc_now_iso()
    highlights_json = json.dumps(event.get("highlights") or [], ensure_ascii=False)
    themes_json = json.dumps(event.get("themes") or [], ensure_ascii=False)
    eligibility_json = json.dumps(event.get("eligibility") or [], ensure_ascii=False)

    existing = conn.execute(
        "SELECT id, collected_at, summary, raw_description, latitude, longitude, geo_precision "
        "FROM events WHERE external_key = ?",
        (event["external_key"],),
    ).fetchone()

    if existing is None:
        # Check cross-source duplicate by normalized fingerprint (title + city)
        dup = conn.execute(
            "SELECT id, source, summary, raw_description, prize_text, latitude, longitude, geo_precision "
            "FROM events WHERE fingerprint = ? AND is_active = 1 LIMIT 1",
            (event["fingerprint"],),
        ).fetchone()
        if dup is not None and dup["source"] != event["source"]:
            # Prefer updating the richer record rather than creating a duplicate card
            new_desc = event.get("raw_description") or ""
            old_desc = dup["raw_description"] or ""
            keep_existing_text = len(old_desc) > len(new_desc) + 80
            lat = event.get("latitude") if event.get("latitude") is not None else dup["latitude"]
            lng = event.get("longitude") if event.get("longitude") is not None else dup["longitude"]
            prec = event.get("geo_precision", "none")
            if lat == dup["latitude"] and lng == dup["longitude"] and prec == "none":
                prec = dup["geo_precision"]
            conn.execute(
                """
                UPDATE events
                SET summary = ?,
                    raw_description = ?,
                    prize_text = CASE WHEN prize_text = '' THEN ? ELSE prize_text END,
                    latitude = ?,
                    longitude = ?,
                    geo_precision = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    dup["summary"] if keep_existing_text else event["summary"],
                    old_desc if keep_existing_text else new_desc,
                    event.get("prize_text") or "",
                    lat,
                    lng,
                    prec,
                    now,
                    dup["id"],
                ),
            )
            return "updated"

        conn.execute(
            """
            INSERT INTO events (
                external_key, fingerprint, source, title, category, mode,
                summary, raw_description, highlights_json, organizer, venue,
                city, state, country, location_display, latitude, longitude,
                geo_precision, start_date, end_date, deadline_date, date_display,
                prize_text, team_size, is_paid, registrations_count, themes_json,
                eligibility_json, url, image_url, collected_at, updated_at, is_active
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, 1
            )
            """,
            (
                event["external_key"],
                event["fingerprint"],
                event["source"],
                event["title"],
                event["category"],
                event["mode"],
                event["summary"],
                event.get("raw_description") or "",
                highlights_json,
                event.get("organizer") or "",
                event.get("venue") or "",
                event.get("city") or "",
                event.get("state") or "",
                event.get("country") or "",
                event.get("location_display") or "",
                event.get("latitude"),
                event.get("longitude"),
                event.get("geo_precision") or "none",
                event.get("start_date"),
                event.get("end_date"),
                event.get("deadline_date"),
                event.get("date_display") or "",
                event.get("prize_text") or "",
                event.get("team_size") or "",
                None if event.get("is_paid") is None else int(bool(event["is_paid"])),
                event.get("registrations_count"),
                themes_json,
                eligibility_json,
                event["url"],
                event.get("image_url") or "",
                now,
                now,
            ),
        )
        return "added"

    # Preserve existing richer fields if a subsequent scrape returned fewer details
    new_lat = event.get("latitude") if event.get("latitude") is not None else existing["latitude"]
    new_lng = event.get("longitude") if event.get("longitude") is not None else existing["longitude"]
    new_prec = event.get("geo_precision") or existing["geo_precision"]
    if event.get("latitude") is None and existing["latitude"] is not None:
        new_prec = existing["geo_precision"]

    new_summary = event["summary"]
    new_raw = event.get("raw_description") or ""
    if len(new_raw) < 40 and len(existing["raw_description"] or "") >= 80:
        new_raw = existing["raw_description"]
        new_summary = existing["summary"]

    conn.execute(
        """
        UPDATE events
        SET title = ?,
            category = ?,
            mode = ?,
            summary = ?,
            raw_description = ?,
            highlights_json = ?,
            organizer = ?,
            venue = ?,
            city = ?,
            state = ?,
            country = ?,
            location_display = ?,
            latitude = ?,
            longitude = ?,
            geo_precision = ?,
            start_date = ?,
            end_date = ?,
            deadline_date = ?,
            date_display = ?,
            prize_text = ?,
            team_size = ?,
            is_paid = ?,
            registrations_count = ?,
            themes_json = ?,
            eligibility_json = ?,
            url = ?,
            image_url = CASE WHEN ? != '' THEN ? ELSE image_url END,
            updated_at = ?,
            is_active = 1
        WHERE id = ?
        """,
        (
            event["title"],
            event["category"],
            event["mode"],
            new_summary,
            new_raw,
            highlights_json,
            event.get("organizer") or "",
            event.get("venue") or "",
            event.get("city") or "",
            event.get("state") or "",
            event.get("country") or "",
            event.get("location_display") or "",
            new_lat,
            new_lng,
            new_prec,
            event.get("start_date"),
            event.get("end_date"),
            event.get("deadline_date"),
            event.get("date_display") or "",
            event.get("prize_text") or "",
            event.get("team_size") or "",
            None if event.get("is_paid") is None else int(bool(event["is_paid"])),
            event.get("registrations_count"),
            themes_json,
            eligibility_json,
            event["url"],
            event.get("image_url") or "",
            event.get("image_url") or "",
            now,
            existing["id"],
        ),
    )
    return "updated"


def row_to_event_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Serialize a database event row into an API-ready dictionary."""
    try:
        highlights = json.loads(row["highlights_json"] or "[]")
    except Exception:
        highlights = []
    try:
        themes = json.loads(row["themes_json"] or "[]")
    except Exception:
        themes = []
    try:
        eligibility = json.loads(row["eligibility_json"] or "[]") if "eligibility_json" in row.keys() else []
    except Exception:
        eligibility = []

    return {
        "id": row["id"],
        "external_key": row["external_key"],
        "source": row["source"],
        "title": row["title"],
        "category": row["category"],
        "mode": row["mode"],
        "summary": row["summary"],
        "raw_description": row["raw_description"],
        "highlights": highlights,
        "organizer": row["organizer"],
        "venue": row["venue"],
        "city": row["city"],
        "state": row["state"],
        "country": row["country"],
        "location_display": row["location_display"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "geo_precision": row["geo_precision"],
        "start_date": row["start_date"],
        "end_date": row["end_date"],
        "deadline_date": row["deadline_date"],
        "date_display": row["date_display"],
        "prize_text": row["prize_text"],
        "team_size": row["team_size"],
        "is_paid": None if row["is_paid"] is None else bool(row["is_paid"]),
        "registrations_count": row["registrations_count"],
        "themes": themes,
        "eligibility": eligibility,
        "url": row["url"],
        "image_url": row["image_url"],
        "collected_at": row["collected_at"],
        "updated_at": row["updated_at"],
    }


def start_collector_run(conn: sqlite3.Connection, trigger: str) -> int:
    cur = conn.execute(
        """
        INSERT INTO collector_runs (started_at, trigger, status)
        VALUES (?, ?, 'running')
        """,
        (utc_now_iso(), trigger),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_collector_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    sources: dict[str, Any],
    added: int,
    updated: int,
    duration_ms: int,
    error_message: str | None = None,
) -> None:
    total_active = conn.execute("SELECT COUNT(*) FROM events WHERE is_active = 1").fetchone()[0]
    conn.execute(
        """
        UPDATE collector_runs
        SET finished_at = ?,
            status = ?,
            sources_json = ?,
            added_count = ?,
            updated_count = ?,
            total_active = ?,
            duration_ms = ?,
            error_message = ?
        WHERE id = ?
        """,
        (
            utc_now_iso(),
            status,
            json.dumps(sources, ensure_ascii=False),
            added,
            updated,
            int(total_active),
            duration_ms,
            error_message,
            run_id,
        ),
    )
    conn.commit()


def get_cached_geocode(conn: sqlite3.Connection, query_key: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT display_name, latitude, longitude, precision FROM geocode_cache WHERE query_key = ?",
        (query_key,),
    ).fetchone()
    if row is None:
        return None
    return {
        "display_name": row["display_name"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "precision": row["precision"],
    }


def set_cached_geocode(
    conn: sqlite3.Connection,
    query_key: str,
    display_name: str,
    latitude: float | None,
    longitude: float | None,
    precision: str,
) -> None:
    conn.execute(
        """
        INSERT INTO geocode_cache (query_key, display_name, latitude, longitude, precision, cached_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(query_key) DO UPDATE SET
            display_name = excluded.display_name,
            latitude = excluded.latitude,
            longitude = excluded.longitude,
            precision = excluded.precision,
            cached_at = excluded.cached_at
        """,
        (query_key, display_name, latitude, longitude, precision, utc_now_iso()),
    )
    conn.commit()


def prune_expired_events(conn: sqlite3.Connection, cutoff_iso: str) -> int:
    """Deactivate events whose latest known date is strictly before cutoff_iso (YYYY-MM-DD)."""
    rows = conn.execute(
        "SELECT id, start_date, end_date, deadline_date FROM events WHERE is_active = 1"
    ).fetchall()
    expired_ids: list[int] = []
    for r in rows:
        known = [str(d)[:10] for d in (r["end_date"], r["start_date"], r["deadline_date"]) if d]
        if known and max(known) < cutoff_iso:
            expired_ids.append(int(r["id"]))
    if expired_ids:
        conn.executemany("UPDATE events SET is_active = 0 WHERE id = ?", [(i,) for i in expired_ids])
        conn.commit()
    return len(expired_ids)


def export_geocode_cache(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Export all cached geocode entries to a portable JSON-serializable dict."""
    rows = conn.execute(
        "SELECT query_key, display_name, latitude, longitude, precision FROM geocode_cache ORDER BY query_key ASC"
    ).fetchall()
    return {
        r["query_key"]: {
            "display_name": r["display_name"],
            "latitude": r["latitude"],
            "longitude": r["longitude"],
            "precision": r["precision"],
        }
        for r in rows
    }


def import_geocode_cache(conn: sqlite3.Connection, data: dict[str, dict[str, Any]]) -> int:
    """Seed SQLite geocode_cache from a portable JSON dict. Returns count imported."""
    now = utc_now_iso()
    count = 0
    for key, val in (data or {}).items():
        if not isinstance(val, dict) or "display_name" not in val:
            continue
        conn.execute(
            """
            INSERT INTO geocode_cache (query_key, display_name, latitude, longitude, precision, cached_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(query_key) DO NOTHING
            """,
            (
                str(key),
                str(val["display_name"]),
                val.get("latitude"),
                val.get("longitude"),
                str(val.get("precision") or "none"),
                now,
            ),
        )
        count += 1
    conn.commit()
    return count
