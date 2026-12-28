#!/usr/bin/env python3
"""Build a self-contained static Cloudflare Workers/Pages bundle for EventScout.

Usage:
  python3 scripts/build_pages.py            # Export current SQLite DB (or reuse committed snapshot) to dist/
  python3 scripts/build_pages.py --collect  # Run live 12-source collection first, then export
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.collector import run_collection  # noqa: E402
from backend.db import (  # noqa: E402
    export_geocode_cache,
    get_connection,
    import_geocode_cache,
    init_db,
    row_to_event_dict,
)
from backend.geo import COUNTRY_CENTROIDS, KNOWN_PLACES, PRESET_CITIES  # noqa: E402

STATIC_DIR = ROOT / "static"
STATIC_DATA_DIR = STATIC_DIR / "data"
FRONTEND_DIR = ROOT / "frontend"
FRONTEND_DIST_DIR = FRONTEND_DIR / "dist"
DATA_DIR = ROOT / "data"
GEOCACHE_FILE = DATA_DIR / "geocode_cache.json"
DIST_DIR = ROOT / "dist"


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _build_frontend() -> None:
    pkg = FRONTEND_DIR / "package.json"
    if not pkg.exists():
        raise RuntimeError(f"React frontend not found at {FRONTEND_DIR}")
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("npm is required to build the React frontend in frontend/.")
    if not (FRONTEND_DIR / "node_modules").exists():
        print("Installing frontend dependencies (npm ci)...")
        subprocess.run([npm, "--prefix", str(FRONTEND_DIR), "ci", "--no-audit", "--no-fund"], check=True)
    print("Building React + Vite frontend...")
    subprocess.run([npm, "--prefix", str(FRONTEND_DIR), "run", "build"], check=True)


def _seed_geocode_cache() -> None:
    if not GEOCACHE_FILE.exists():
        return
    try:
        cached = json.loads(GEOCACHE_FILE.read_text(encoding="utf-8"))
        conn = get_connection()
        try:
            imported = import_geocode_cache(conn, cached)
            if imported:
                print(f"Seeded {imported} cached geocode entries from {GEOCACHE_FILE.name}")
        finally:
            conn.close()
    except Exception as exc:
        print(f"Warning: could not seed geocode cache: {exc}", file=sys.stderr)


def _persist_geocode_cache() -> None:
    conn = get_connection()
    try:
        data = export_geocode_cache(conn)
    finally:
        conn.close()
    if data:
        _write_json(GEOCACHE_FILE, data)


def export_static_data(build_frontend: bool = False) -> dict[str, int]:
    init_db()
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM events WHERE is_active = 1 ORDER BY id ASC").fetchall()
        runs_rows = conn.execute("SELECT * FROM collector_runs ORDER BY id DESC LIMIT 8").fetchall()
        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM events WHERE is_active = 1 GROUP BY category"
        ).fetchall()
        src_rows = conn.execute(
            "SELECT source, COUNT(*) AS cnt FROM events WHERE is_active = 1 GROUP BY source"
        ).fetchall()
        geocoded_count = conn.execute(
            "SELECT COUNT(*) FROM events WHERE is_active = 1 AND latitude IS NOT NULL AND mode != 'online'"
        ).fetchone()[0]
    finally:
        conn.close()

    full_events = [row_to_event_dict(r) for r in rows]
    recent_runs = []
    for r in runs_rows:
        try:
            srcs = json.loads(r["sources_json"] or "{}")
        except Exception:
            srcs = {}
        recent_runs.append(
            {
                "id": r["id"],
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
                "trigger": r["trigger"],
                "status": r["status"],
                "added_count": r["added_count"],
                "updated_count": r["updated_count"],
                "total_active": r["total_active"],
                "duration_ms": r["duration_ms"],
                "sources": srcs,
                "error_message": r["error_message"],
            }
        )

    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    status_payload = {
        "collecting": False,
        "mode": "static_pages",
        "interval_minutes": 360,
        "generated_at": generated_at,
        "next_run_at": None,
        "repo_actions_url": "https://github.com/Nithish34/eventscout/actions/workflows/collect-events.yml",
        "total_events": len(full_events),
        "geocoded_in_person_events": int(geocoded_count),
        "counts_by_category": {r["category"]: int(r["cnt"]) for r in cat_rows},
        "counts_by_source": {r["source"]: int(r["cnt"]) for r in src_rows},
        "last_run": recent_runs[0] if recent_runs else None,
        "recent_runs": recent_runs,
    }

    cities_payload = {
        "cities": PRESET_CITIES,
        "places": {k: [v[0], v[1], v[2]] for k, v in KNOWN_PLACES.items()},
        "countries": {k: [v[0], v[1]] for k, v in COUNTRY_CENTROIDS.items()},
    }

    if full_events:
        # Split heavy raw_description (~48% of payload) into lazy-loaded descriptions.json
        slim_events = []
        descriptions: dict[str, str] = {}
        for ev in full_events:
            raw_desc = (ev.get("raw_description") or "").strip()
            if raw_desc:
                descriptions[str(ev["id"])] = raw_desc
            slim = {k: v for k, v in ev.items() if k != "raw_description"}
            slim_events.append(slim)

        STATIC_DATA_DIR.mkdir(parents=True, exist_ok=True)
        _write_json(STATIC_DATA_DIR / "events.json", {"generated_at": generated_at, "events": slim_events})
        _write_json(STATIC_DATA_DIR / "descriptions.json", {"generated_at": generated_at, "descriptions": descriptions})
        _write_json(STATIC_DATA_DIR / "status.json", status_payload)
        _write_json(STATIC_DATA_DIR / "cities.json", cities_payload)
        exported_events = len(slim_events)
    else:
        # On fresh Cloudflare Git builds (no local SQLite DB), reuse committed snapshot
        if not (STATIC_DATA_DIR / "events.json").exists():
            raise RuntimeError(
                "No events in SQLite DB and no static/data/events.json snapshot found. Run with --collect first."
            )
        snapshot = json.loads((STATIC_DATA_DIR / "events.json").read_text(encoding="utf-8"))
        exported_events = len(snapshot.get("events") or [])
        if not (STATIC_DATA_DIR / "cities.json").exists():
            _write_json(STATIC_DATA_DIR / "cities.json", cities_payload)
        if not (STATIC_DATA_DIR / "descriptions.json").exists():
            _write_json(STATIC_DATA_DIR / "descriptions.json", {"generated_at": generated_at, "descriptions": {}})

    if build_frontend:
        _build_frontend()

    # Assemble clean Cloudflare Workers Static Assets / Pages output in dist/
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "static" / "data").mkdir(parents=True, exist_ok=True)

    if FRONTEND_DIST_DIR.exists():
        shutil.copytree(FRONTEND_DIST_DIR, DIST_DIR, dirs_exist_ok=True)
    else:
        # Fallback for --collect CI runs without prebuilt Vite output
        shutil.copy2(STATIC_DIR / "index.html", DIST_DIR / "index.html")
        shutil.copy2(STATIC_DIR / "styles.css", DIST_DIR / "static" / "styles.css")
        shutil.copy2(STATIC_DIR / "app.js", DIST_DIR / "static" / "app.js")
        for root_asset in ("manifest.json", "sw.js"):
            src = STATIC_DIR / root_asset
            if src.exists():
                shutil.copy2(src, DIST_DIR / root_asset)

    for name in ("events.json", "descriptions.json", "status.json", "cities.json"):
        src = STATIC_DATA_DIR / name
        if src.exists():
            shutil.copy2(src, DIST_DIR / "static" / "data" / name)

    # Generate static RSS 2.0 XML feeds, iCalendar (.ics) subscriptions, and changes.json
    feed_stats = {"rss_feeds": 0, "calendars": 0}
    try:
        from backend.feeds import generate_outbound_feeds

        events_for_feeds = full_events
        if not events_for_feeds and (DIST_DIR / "static" / "data" / "events.json").exists():
            events_for_feeds = json.loads(
                (DIST_DIR / "static" / "data" / "events.json").read_text(encoding="utf-8")
            ).get("events") or []
        if events_for_feeds:
            feed_stats = generate_outbound_feeds(
                events_for_feeds,
                dist_dir=DIST_DIR,
                static_data_dir=STATIC_DATA_DIR if full_events else None,
                generated_at=generated_at,
            )
    except Exception as exc:
        print(f"Warning: could not generate RSS/iCal feeds: {exc}", file=sys.stderr)

    # Security, immutable content-hashed Vite assets, and always-fresh ETag revalidation headers
    (DIST_DIR / "_headers").write_text(
        """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN

/
  Cache-Control: public, max-age=0, must-revalidate

/index.html
  Cache-Control: public, max-age=0, must-revalidate

/sw.js
  Cache-Control: no-cache, must-revalidate

/manifest.json
  Cache-Control: public, max-age=3600

/assets/*
  Cache-Control: public, max-age=31536000, immutable

/static/data/*.json
  Cache-Control: public, max-age=0, must-revalidate

/feeds/*.xml
  Content-Type: application/rss+xml; charset=utf-8
  Cache-Control: public, max-age=0, must-revalidate

/calendars/*.ics
  Content-Type: text/calendar; charset=utf-8
  Cache-Control: public, max-age=0, must-revalidate
""",
        encoding="utf-8",
    )

    events_bytes = (DIST_DIR / "static" / "data" / "events.json").stat().st_size
    desc_bytes = (DIST_DIR / "static" / "data" / "descriptions.json").stat().st_size
    return {
        "events": exported_events,
        "geocoded": int(geocoded_count),
        "runs": len(recent_runs),
        "events_json_bytes": events_bytes,
        "descriptions_json_bytes": desc_bytes,
        "frontend_built": FRONTEND_DIST_DIR.exists(),
        **feed_stats,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Cloudflare static bundle for EventScout.")
    parser.add_argument("--collect", action="store_true", help="Run live 22-source collection before exporting.")
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Skip running npm run build for frontend/ (useful in data-only CI jobs).",
    )
    args = parser.parse_args()

    init_db()
    if args.collect:
        _seed_geocode_cache()
        print("Running autonomous 22-source collection...")
        report = run_collection(trigger="github_actions")
        _persist_geocode_cache()
        print(json.dumps(report, indent=2))
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            lines = [
                "### EventScout Collection Summary",
                f"- **Status:** `{report.get('status')}` | **Active events:** `{report.get('total_active')}` | **Duration:** `{(report.get('duration_ms', 0) / 1000):.1f}s`",
                "",
                "| Source | Status | Fetched | Added | Updated | Error |",
                "| --- | --- | ---: | ---: | ---: | --- |",
            ]
            for sname, info in (report.get("sources") or {}).items():
                lines.append(
                    f"| {sname} | `{info.get('status')}` | {info.get('fetched', 0)} | {info.get('added', 0)} | {info.get('updated', 0)} | {info.get('error') or '—'} |"
                )
            with open(summary_path, "a", encoding="utf-8") as sf:
                sf.write("\n".join(lines) + "\n")
        if report.get("status") == "error":
            print("Error: all live collectors failed.", file=sys.stderr)
            sys.exit(1)

    should_build_frontend = not args.skip_frontend and not args.collect
    stats = export_static_data(build_frontend=should_build_frontend)
    print(f"Built Cloudflare bundle in {DIST_DIR}: {stats}")


if __name__ == "__main__":
    main()
