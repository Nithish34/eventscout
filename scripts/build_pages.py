#!/usr/bin/env python3
"""Build a self-contained static Cloudflare Pages bundle for EventScout.

Usage:
  python3 scripts/build_pages.py            # Export current SQLite DB to static/data/ & dist/
  python3 scripts/build_pages.py --collect  # Run live 5-source collection first, then export
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.collector import run_collection  # noqa: E402
from backend.db import get_connection, init_db, row_to_event_dict  # noqa: E402
from backend.geo import COUNTRY_CENTROIDS, KNOWN_PLACES, PRESET_CITIES  # noqa: E402

STATIC_DIR = ROOT / "static"
STATIC_DATA_DIR = STATIC_DIR / "data"
DIST_DIR = ROOT / "dist"


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def export_static_data() -> dict[str, int]:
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

    events = [row_to_event_dict(r) for r in rows]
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
        "total_events": len(events),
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

    if events:
        # Write fresh snapshot from SQLite DB under static/data/
        STATIC_DATA_DIR.mkdir(parents=True, exist_ok=True)
        _write_json(STATIC_DATA_DIR / "events.json", {"generated_at": generated_at, "events": events})
        _write_json(STATIC_DATA_DIR / "status.json", status_payload)
        _write_json(STATIC_DATA_DIR / "cities.json", cities_payload)
        exported_events = len(events)
    else:
        # On fresh Cloudflare Pages Git builds (no local SQLite DB), reuse committed snapshot
        if not (STATIC_DATA_DIR / "events.json").exists():
            raise RuntimeError("No events in SQLite DB and no static/data/events.json snapshot found. Run with --collect first.")
        snapshot = json.loads((STATIC_DATA_DIR / "events.json").read_text(encoding="utf-8"))
        exported_events = len(snapshot.get("events") or [])
        if not (STATIC_DATA_DIR / "cities.json").exists():
            _write_json(STATIC_DATA_DIR / "cities.json", cities_payload)

    # Assemble clean Cloudflare Pages output in dist/
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "static" / "data").mkdir(parents=True, exist_ok=True)

    shutil.copy2(STATIC_DIR / "index.html", DIST_DIR / "index.html")
    shutil.copy2(STATIC_DIR / "styles.css", DIST_DIR / "static" / "styles.css")
    shutil.copy2(STATIC_DIR / "app.js", DIST_DIR / "static" / "app.js")
    shutil.copy2(STATIC_DATA_DIR / "events.json", DIST_DIR / "static" / "data" / "events.json")
    shutil.copy2(STATIC_DATA_DIR / "status.json", DIST_DIR / "static" / "data" / "status.json")
    shutil.copy2(STATIC_DATA_DIR / "cities.json", DIST_DIR / "static" / "data" / "cities.json")

    # Cloudflare Pages headers for caching and security
    (DIST_DIR / "_headers").write_text(
        """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN

/static/data/*.json
  Cache-Control: public, max-age=300, must-revalidate

/static/styles.css
  Cache-Control: public, max-age=3600

/static/app.js
  Cache-Control: public, max-age=3600
""",
        encoding="utf-8",
    )

    return {"events": exported_events, "geocoded": int(geocoded_count), "runs": len(recent_runs)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Cloudflare Pages static bundle for EventScout.")
    parser.add_argument("--collect", action="store_true", help="Run live 5-source collection before exporting.")
    args = parser.parse_args()

    init_db()
    if args.collect:
        print("Running autonomous 5-source collection...")
        report = run_collection(trigger="github_actions")
        print(json.dumps(report, indent=2))
        if report.get("status") == "error":
            print("Warning: all live collectors failed; keeping existing DB if populated.", file=sys.stderr)

    stats = export_static_data()
    print(f"Built Cloudflare Pages bundle in {DIST_DIR}: {stats}")


if __name__ == "__main__":
    main()
