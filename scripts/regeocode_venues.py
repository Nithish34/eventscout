#!/usr/bin/env python3
"""Audit and upgrade in-person/hybrid event coordinates to exact venue precision.

Uses the curated campus dictionary + strictly validated TomTom Fuzzy Search POI
matching (when TOMTOM_API_KEY is set). Never writes secrets to disk.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db import export_geocode_cache, get_connection, init_db  # noqa: E402
from backend.geo import (  # noqa: E402
    _extract_venue_query,
    _is_country_level_hit,
    geocode_tomtom_poi,
    haversine_km,
    lookup_known_campus,
    lookup_known_place,
    normalize_place,
    resolve_event_coordinates,
)

EVENTS_FILE = ROOT / "static" / "data" / "events.json"
DESCS_FILE = ROOT / "static" / "data" / "descriptions.json"
STATUS_FILE = ROOT / "static" / "data" / "status.json"
GEOCACHE_FILE = ROOT / "data" / "geocode_cache.json"

_COLLEGE_IN_DESC_RE = re.compile(
    r"([A-Z][A-Za-z&.\- ]{3,60}\b(?:College of Engineering|Institute of Technology|"
    r"Institute of Science and Technology|University|College|Institute of Engineering|"
    r"Engineering College)(?:\s*\([A-Za-z]{2,8}\))?)"
)


def _load_env_key() -> None:
    if os.environ.get("TOMTOM_API_KEY", "").strip():
        return
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("TOMTOM_API_KEY="):
            os.environ["TOMTOM_API_KEY"] = line.split("=", 1)[1].strip()
            break


def _is_generic_bad_coord(lat: float | None, lng: float | None) -> bool:
    if lat is None or lng is None:
        return True
    if abs(lat - 22.3511) < 0.05 and abs(lng - 78.6677) < 0.05:
        return True
    if abs(lat - 39.8283) < 0.05 and abs(lng - (-98.5795)) < 0.05:
        return True
    return False


def main() -> None:
    _load_env_key()
    has_key = bool(os.environ.get("TOMTOM_API_KEY", "").strip())
    print(f"TomTom key active: {has_key}")

    init_db()
    payload = json.loads(EVENTS_FILE.read_text(encoding="utf-8"))
    events: list[dict[str, Any]] = payload["events"]
    descs_payload = json.loads(DESCS_FILE.read_text(encoding="utf-8")) if DESCS_FILE.exists() else {}
    descs: dict[str, str] = descs_payload.get("descriptions") or {}

    before_prec = Counter(e.get("geo_precision") for e in events if e.get("mode") != "online")
    print(f"BEFORE in-person/hybrid precision: {dict(before_prec)}")

    # 1. Identify events needing venue upgrade or bad-centroid cleanup
    candidates: list[dict[str, Any]] = []
    fixed_campus = 0
    fixed_country_tag = 0
    fixed_desc_org = 0

    for ev in events:
        if ev.get("mode") == "online":
            continue
        lat = ev.get("latitude")
        lng = ev.get("longitude")
        prec = ev.get("geo_precision") or "none"

        # Fix KnowAFest / country-center mistags
        if prec == "city" and _is_generic_bad_coord(lat, lng):
            ev["geo_precision"] = "country"
            prec = "country"
            fixed_country_tag += 1
            # Try to recover college name from organizer or opening of description
            if not (ev.get("venue") or "").strip():
                raw_desc = descs.get(str(ev["id"]), "")[:450]
                m = _COLLEGE_IN_DESC_RE.search(raw_desc)
                if m:
                    candidate_college = m.group(1).strip(" ,.-;:")
                    ev["venue"] = candidate_college
                    fixed_desc_org += 1

        # Already verified exact venue (e.g., Luma GPS, Unstop lat/lng, HackClub)? Keep!
        if prec == "venue" and lat is not None and lng is not None:
            continue

        # Check curated campus dictionary first (instant, exact!)
        campus = lookup_known_campus(
            ev.get("venue") or "",
            ev.get("organizer") or "",
            ev.get("location_display") or "",
        )
        if campus is not None:
            ev["latitude"] = campus[0]
            ev["longitude"] = campus[1]
            ev["geo_precision"] = "venue"
            fixed_campus += 1
            continue

        # Build clean venue/institution query for TomTom Fuzzy Search
        vq = _extract_venue_query(
            venue=ev.get("venue") or "",
            organizer=ev.get("organizer") or "",
            city=ev.get("city") or "",
            state=ev.get("state") or "",
            country=ev.get("country") or "",
        )
        if vq:
            candidates.append({"ev": ev, "vq": vq})

    print(f"Campus dictionary upgrades: {fixed_campus}")
    print(f"Bad India/US country-center mistags fixed: {fixed_country_tag} (recovered venue text: {fixed_desc_org})")
    print(f"Events queued for TomTom Fuzzy Search POI verification: {len(candidates)}")

    # 2. Deduplicate unique POI queries to save API quota & run in parallel
    unique_jobs: dict[str, dict[str, Any]] = {}
    for item in candidates:
        ev = item["ev"]
        vq = item["vq"]
        city = ev.get("city") or ""
        state = ev.get("state") or ""
        country = ev.get("country") or ""
        full_q = ", ".join(
            [vq] + [p for p in (city, country) if p and p.lower() not in vq.lower()]
        )
        key = normalize_place(full_q or vq)
        if key not in unique_jobs:
            city_fb = lookup_known_place(city, ev.get("location_display") or "", state)
            city_coords = (
                (city_fb[0], city_fb[1])
                if city_fb is not None and city_fb[3] in ("city", "venue") and not _is_generic_bad_coord(city_fb[0], city_fb[1])
                else (
                    (float(ev["latitude"]), float(ev["longitude"]))
                    if ev.get("geo_precision") == "city" and not _is_generic_bad_coord(ev.get("latitude"), ev.get("longitude"))
                    else None
                )
            )
            unique_jobs[key] = {
                "vq": vq,
                "city": city,
                "state": state,
                "country": country,
                "city_coords": city_coords,
                "items": [],
            }
        unique_jobs[key]["items"].append(ev)

    print(f"Unique POI queries to resolve: {len(unique_jobs)}")
    resolved_results: dict[str, dict[str, Any] | None] = {}
    lock = threading.Lock()
    db_conn = get_connection()

    if has_key and unique_jobs:
        def _worker(job_key: str, job: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
            wconn = get_connection()
            try:
                hit = geocode_tomtom_poi(
                    job["vq"],
                    city=job["city"],
                    state=job["state"],
                    country=job["country"],
                    city_coords=job["city_coords"],
                    conn=wconn,
                )
                return job_key, hit
            finally:
                wconn.close()

        done = 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = [pool.submit(_worker, k, j) for k, j in unique_jobs.items()]
            for fut in as_completed(futs):
                jk, hit = fut.result()
                with lock:
                    resolved_results[jk] = hit
                    done += 1
                    if done % 100 == 0 or done == len(unique_jobs):
                        print(f"  Progress: {done}/{len(unique_jobs)} queries checked...")

    tomtom_upgraded = 0
    sample_upgrades: list[tuple[str, str, str, float, str]] = []
    for jk, hit in resolved_results.items():
        if hit is None:
            continue
        job = unique_jobs[jk]
        for ev in job["items"]:
            old_lat = ev.get("latitude")
            old_lng = ev.get("longitude")
            moved_km = (
                haversine_km(old_lat, old_lng, hit["latitude"], hit["longitude"])
                if old_lat is not None and old_lng is not None
                else 0.0
            )
            ev["latitude"] = round(hit["latitude"], 6)
            ev["longitude"] = round(hit["longitude"], 6)
            ev["geo_precision"] = "venue"
            tomtom_upgraded += 1
            if len(sample_upgrades) < 30 and moved_km >= 0.5:
                sample_upgrades.append(
                    (ev["title"][:40], job["vq"][:40], hit["display_name"][:40], moved_km, ev.get("city") or "")
                )

    print(f"\nTomTom verified venue upgrades: {tomtom_upgraded} events")
    print("Sample significant corrections (moved >= 0.5 km):")
    for title, vq, matched, dist, city in sorted(sample_upgrades, key=lambda x: -x[3])[:20]:
        print(f"  {dist:5.1f} km | {title!r} | query={vq!r} -> {matched!r} ({city})")

    # 3. Export updated geocode cache & snapshot atomically
    cache_data = export_geocode_cache(db_conn)
    db_conn.close()
    if cache_data:
        GEOCACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        GEOCACHE_FILE.write_text(json.dumps(cache_data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Sanity-check Codathon & Sri Eshwar specifically
    print("\n--- POST-FIX VERIFICATION: CODATHON / SRI ESHWAR ---")
    for ev in events:
        if "eshwar" in json.dumps(ev).lower() or "codeathon" in ev.get("title", "").lower():
            print(
                f"  id={ev['id']} {ev['title']!r} | venue={ev.get('venue')!r} | "
                f"prec={ev.get('geo_precision')} | ({ev.get('latitude')}, {ev.get('longitude')})"
            )

    after_prec = Counter(e.get("geo_precision") for e in events if e.get("mode") != "online")
    print(f"\nAFTER in-person/hybrid precision: {dict(after_prec)}")

    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    payload["generated_at"] = now_iso
    EVENTS_FILE.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    if STATUS_FILE.exists():
        st = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        st["generated_at"] = now_iso
        st["geocoded_in_person_events"] = sum(
            1 for e in events if e.get("mode") != "online" and e.get("latitude") is not None
        )
        st["venue_precision_events"] = sum(
            1 for e in events if e.get("mode") != "online" and e.get("geo_precision") == "venue"
        )
        STATUS_FILE.write_text(json.dumps(st, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"Saved updated snapshot to {EVENTS_FILE} and cache ({len(cache_data)} entries) to {GEOCACHE_FILE}")


if __name__ == "__main__":
    main()
