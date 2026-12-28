"""FastAPI application and autonomous background scheduler for EventScout."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .collector import is_collecting, run_collection
from .db import get_connection, init_db, row_to_event_dict
from .geo import PRESET_CITIES, haversine_km, resolve_user_query

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("eventscout.api")

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
COLLECT_INTERVAL_MINUTES = max(15, int(os.environ.get("COLLECT_INTERVAL_MINUTES", "60")))

_scheduler_task: asyncio.Task | None = None
_next_run_at: datetime | None = None


def _spawn_collection_thread(trigger: str) -> bool:
    if is_collecting():
        return False
    t = threading.Thread(target=run_collection, kwargs={"trigger": trigger}, daemon=True)
    t.start()
    return True


async def _autonomous_scheduler() -> None:
    """Periodically trigger autonomous event collection without blocking requests."""
    global _next_run_at
    interval = COLLECT_INTERVAL_MINUTES * 60

    # On startup, check if DB is empty or last run was > interval ago
    try:
        conn = get_connection()
        try:
            count = conn.execute("SELECT COUNT(*) FROM events WHERE is_active = 1").fetchone()[0]
            last_row = conn.execute(
                "SELECT finished_at FROM collector_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()

        should_run_now = count == 0
        if not should_run_now and last_row and last_row["finished_at"]:
            try:
                last_dt = datetime.fromisoformat(last_row["finished_at"].replace("Z", "+00:00"))
                if (datetime.now(timezone.utc) - last_dt).total_seconds() >= interval:
                    should_run_now = True
            except Exception:
                pass
        if should_run_now:
            logger.info("Starting initial autonomous event collection...")
            _spawn_collection_thread("startup")
    except Exception as exc:
        logger.exception("Scheduler startup check failed: %s", exc)

    while True:
        _next_run_at = datetime.now(timezone.utc) + timedelta(seconds=interval)
        try:
            await asyncio.sleep(interval)
            logger.info("Running scheduled autonomous event collection...")
            _spawn_collection_thread("scheduled")
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.exception("Scheduled collection error: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _scheduler_task
    init_db()
    if os.environ.get("EVENTSCOUT_DISABLE_SCHEDULER") != "1":
        _scheduler_task = asyncio.create_task(_autonomous_scheduler())
    yield
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="EventScout API",
    description="Autonomous event discovery engine for hackathons, paper presentations, conferences, workshops, and ideathons.",
    version="1.0.0",
    lifespan=lifespan,
)


def _attach_distance(ev: dict[str, Any], lat: float | None, lng: float | None) -> dict[str, Any]:
    out = dict(ev)
    if (
        lat is not None
        and lng is not None
        and ev.get("latitude") is not None
        and ev.get("longitude") is not None
        and ev.get("mode") != "online"
    ):
        dist = haversine_km(lat, lng, float(ev["latitude"]), float(ev["longitude"]))
        out["distance_km"] = round(dist, 1)
    else:
        out["distance_km"] = None
    return out


def _matches_query(ev: dict[str, Any], q_low: str) -> bool:
    if not q_low:
        return True
    hay = " ".join(
        [
            ev.get("title") or "",
            ev.get("summary") or "",
            ev.get("organizer") or "",
            ev.get("city") or "",
            ev.get("state") or "",
            ev.get("country") or "",
            ev.get("venue") or "",
            ev.get("category") or "",
            " ".join(ev.get("themes") or []),
        ]
    ).lower()
    return all(tok in hay for tok in q_low.split())


def _soonest_key(ev: dict[str, Any]) -> tuple[int, str]:
    d = ev.get("deadline_date") or ev.get("start_date") or ev.get("end_date")
    if d:
        return (0, d[:10])
    return (1, "9999-99-99")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "collecting": is_collecting()}


@app.get("/api/cities")
def list_preset_cities() -> dict[str, Any]:
    return {"cities": PRESET_CITIES}


@app.get("/api/geocode")
def geocode(q: str = Query(..., min_length=2, max_length=120)) -> dict[str, Any]:
    conn = get_connection()
    try:
        res = resolve_user_query(q, conn=conn)
    finally:
        conn.close()
    if res is None:
        raise HTTPException(status_code=404, detail=f"Could not locate '{q}'. Try a city or town name.")
    return res


@app.get("/api/detect-location")
def detect_ip_location() -> dict[str, Any]:
    """Optional approximate IP geolocation endpoint."""
    try:
        req = urllib.request.Request(
            "https://ipwho.is/",
            headers={"User-Agent": "EventScout/1.0"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if data.get("success") and data.get("latitude") is not None:
            city = data.get("city") or data.get("region") or data.get("country") or "Unknown"
            country = data.get("country") or ""
            label = f"{city}, {country}" if country and country != city else city
            return {
                "display_name": label,
                "city": city,
                "country": country,
                "latitude": float(data["latitude"]),
                "longitude": float(data["longitude"]),
                "approximate": True,
            }
    except Exception as exc:
        logger.warning("IP location detection failed: %s", exc)
    raise HTTPException(status_code=503, detail="Automatic IP location unavailable. Use GPS or pick a city.")


def _is_event_expired(ev: dict[str, Any], today_iso: str) -> bool:
    known = [str(d)[:10] for d in (ev.get("end_date"), ev.get("start_date"), ev.get("deadline_date")) if d]
    if not known:
        return False
    return max(known) < today_iso


def _is_solo_event(ev: dict[str, Any]) -> bool:
    ts = (ev.get("team_size") or "").lower()
    return "individual" in ts or ts.strip() == "1" or ts.startswith("1–") or ts.startswith("1-")


def _is_closing_soon(ev: dict[str, Any], today_dt) -> bool:
    d = ev.get("deadline_date") or ev.get("start_date") or ev.get("end_date")
    if not d:
        return False
    try:
        target = datetime.strptime(str(d)[:10], "%Y-%m-%d").date()
        delta = (target - today_dt).days
        return 0 <= delta <= 7
    except ValueError:
        return False


def _matches_date_window(ev: dict[str, Any], date_window: str, date_from: str, date_to: str, today_dt) -> bool:
    if (not date_window or date_window == "all") and not date_from and not date_to:
        return True
    d = ev.get("deadline_date") or ev.get("start_date") or ev.get("end_date")
    if not d:
        return False
    d_iso = str(d)[:10]
    if date_from and d_iso < date_from:
        return False
    if date_to and d_iso > date_to:
        return False
    if date_from or date_to or date_window == "custom":
        return True
    try:
        target = datetime.strptime(d_iso, "%Y-%m-%d").date()
        delta = (target - today_dt).days
    except ValueError:
        return False
    if delta < 0:
        return False
    if date_window == "today":
        return delta == 0
    if date_window == "week":
        return delta <= 7
    if date_window == "month":
        return delta <= 30
    if date_window == "quarter":
        return delta <= 90
    return True


def _matches_bounds(ev: dict[str, Any], bounds_tuple: tuple[float, float, float, float] | None) -> bool:
    if bounds_tuple is None:
        return True
    lat = ev.get("latitude")
    lng = ev.get("longitude")
    if lat is None or lng is None or ev.get("mode") == "online":
        return False
    south, west, north, east = bounds_tuple
    if float(lat) < south or float(lat) > north:
        return False
    if west <= east:
        return west <= float(lng) <= east
    return float(lng) >= west or float(lng) <= east


@app.get("/api/events")
def list_events(
    lat: float | None = Query(None, ge=-90.0, le=90.0),
    lng: float | None = Query(None, ge=-180.0, le=180.0),
    category: str = Query("all"),
    mode: str = Query("all"),
    source: str = Query("all"),
    country: str = Query("all"),
    fee: str = Query("all"),
    team: str = Query("all"),
    date_window: str = Query("all"),
    date_from: str = Query(""),
    date_to: str = Query(""),
    bounds: str = Query(""),
    closing_soon: bool = Query(False),
    has_prize: bool = Query(False),
    q: str = Query(""),
    sort: str = Query("nearest"),
    max_distance_km: float | None = Query(None, gt=0),
    include_online: bool = Query(True),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM events WHERE is_active = 1").fetchall()
    finally:
        conn.close()

    today_dt = datetime.now(timezone.utc).date()
    today_iso = today_dt.isoformat()
    all_events = [
        _attach_distance(row_to_event_dict(r), lat, lng)
        for r in rows
    ]
    all_events = [ev for ev in all_events if not _is_event_expired(ev, today_iso)]

    raw_bounds = bounds if isinstance(bounds, str) else ""
    bounds_tuple: tuple[float, float, float, float] | None = None
    if raw_bounds.strip():
        try:
            parts = [float(p) for p in raw_bounds.split(",")]
            if len(parts) == 4 and -90 <= parts[0] < parts[2] <= 90:
                bounds_tuple = (parts[0], parts[1], parts[2], parts[3])
        except ValueError:
            bounds_tuple = None

    # Global counts for clean filter pills
    counts_by_category: dict[str, int] = {"all": len(all_events)}
    counts_by_mode: dict[str, int] = {"all": len(all_events)}
    counts_by_source: dict[str, int] = {"all": len(all_events)}
    counts_by_country: dict[str, int] = {}
    for ev in all_events:
        counts_by_category[ev["category"]] = counts_by_category.get(ev["category"], 0) + 1
        counts_by_mode[ev["mode"]] = counts_by_mode.get(ev["mode"], 0) + 1
        counts_by_source[ev["source"]] = counts_by_source.get(ev["source"], 0) + 1
        if ev.get("country"):
            counts_by_country[ev["country"]] = counts_by_country.get(ev["country"], 0) + 1

    # Always determine the single nearest physical/hybrid event (for the spotlight hero)
    geo_candidates = [
        ev for ev in all_events
        if ev.get("distance_km") is not None
        and ev.get("mode") in ("offline", "hybrid")
        and ev.get("geo_precision") in ("venue", "city")
    ]
    if not geo_candidates:
        geo_candidates = [ev for ev in all_events if ev.get("distance_km") is not None]
    geo_candidates.sort(key=lambda e: (e["distance_km"], _soonest_key(e)))
    nearest_overall = geo_candidates[0] if geo_candidates else None

    # Apply filters (coerce optional Query objects when invoked directly in unit tests)
    q_low = (q if isinstance(q, str) else "").strip().lower()
    cat_filter = (category if isinstance(category, str) else "all").strip().lower()
    mode_filter = (mode if isinstance(mode, str) else "all").strip().lower()
    src_filter = (source if isinstance(source, str) else "all").strip().lower()
    country_filter = (country if isinstance(country, str) else "all").strip()
    fee_filter = (fee if isinstance(fee, str) else "all").strip().lower()
    team_filter = (team if isinstance(team, str) else "all").strip().lower()
    dw_filter = (date_window if isinstance(date_window, str) else "all").strip().lower()
    df_filter = (date_from if isinstance(date_from, str) else "").strip()[:10]
    dt_filter = (date_to if isinstance(date_to, str) else "").strip()[:10]
    has_prize_flag = has_prize is True
    closing_soon_flag = closing_soon is True

    filtered: list[dict[str, Any]] = []
    for ev in all_events:
        if cat_filter and cat_filter != "all" and ev["category"] != cat_filter:
            continue
        if mode_filter and mode_filter != "all" and ev["mode"] != mode_filter:
            continue
        if src_filter and src_filter != "all":
            also_match = any(a.get("source") == src_filter for a in (ev.get("also_listed_on") or []))
            if ev["source"] != src_filter and not also_match:
                continue
        if country_filter and country_filter.lower() != "all" and (ev.get("country") or "") != country_filter:
            continue
        if fee_filter == "free" and ev.get("is_paid") is not False:
            continue
        if fee_filter == "paid" and ev.get("is_paid") is not True:
            continue
        if team_filter == "solo" and not _is_solo_event(ev):
            continue
        if team_filter == "team" and (not ev.get("team_size") or _is_solo_event(ev)):
            continue
        if closing_soon_flag and not _is_closing_soon(ev, today_dt):
            continue
        if has_prize_flag and not (ev.get("prize_text") or "").strip():
            continue
        if not _matches_date_window(ev, dw_filter, df_filter, dt_filter, today_dt):
            continue
        if not _matches_bounds(ev, bounds_tuple):
            continue
        if not include_online and ev["mode"] == "online":
            continue
        if max_distance_km is not None:
            if ev["mode"] == "online":
                if not include_online:
                    continue
            else:
                if ev["distance_km"] is None or ev["distance_km"] > max_distance_km:
                    continue
        if q_low and not _matches_query(ev, q_low):
            continue
        filtered.append(ev)

    # Also compute nearest event matching the current category/search filter
    filtered_geo = [
        ev for ev in filtered
        if ev.get("distance_km") is not None
        and ev.get("mode") in ("offline", "hybrid")
        and ev.get("geo_precision") in ("venue", "city")
    ]
    if not filtered_geo:
        filtered_geo = [ev for ev in filtered if ev.get("distance_km") is not None]
    filtered_geo.sort(key=lambda e: (e["distance_km"], _soonest_key(e)))
    nearest_in_filter = filtered_geo[0] if filtered_geo else None

    # Sort
    sort_mode = sort.strip().lower()
    if sort_mode == "nearest":
        def _nearest_sort_key(e: dict[str, Any]) -> tuple[int, float, int, str]:
            d = e.get("distance_km")
            if d is not None and e.get("mode") != "online":
                prec_rank = 0 if e.get("geo_precision") in ("venue", "city") else 1
                return (prec_rank, float(d), *_soonest_key(e))
            if e.get("mode") == "online":
                return (2, 999999.0, *_soonest_key(e))
            return (3, 999999.0, *_soonest_key(e))
        filtered.sort(key=_nearest_sort_key)
    elif sort_mode == "soonest":
        filtered.sort(key=lambda e: (*_soonest_key(e), e["distance_km"] if e["distance_km"] is not None else 999999.0))
    elif sort_mode == "popular":
        filtered.sort(key=lambda e: (-(e.get("registrations_count") or 0), e["distance_km"] if e["distance_km"] is not None else 999999.0))
    elif sort_mode == "newest":
        filtered.sort(key=lambda e: (e.get("collected_at") or "", e["id"]), reverse=True)

    page = filtered[offset : offset + limit]
    return {
        "nearest_event": nearest_in_filter or nearest_overall,
        "nearest_overall": nearest_overall,
        "nearest_is_filtered": nearest_in_filter is not None and (category != "all" or bool(q_low) or country_filter.lower() != "all" or has_prize_flag),
        "events": page,
        "total": len(filtered),
        "offset": offset,
        "limit": limit,
        "counts_by_category": counts_by_category,
        "counts_by_mode": counts_by_mode,
        "counts_by_source": counts_by_source,
        "counts_by_country": counts_by_country,
        "location": {"lat": lat, "lng": lng} if lat is not None and lng is not None else None,
        "collecting": is_collecting(),
    }


@app.get("/api/events/{event_id}")
def get_event_detail(
    event_id: int,
    lat: float | None = Query(None, ge=-90.0, le=90.0),
    lng: float | None = Query(None, ge=-180.0, le=180.0),
) -> dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM events WHERE id = ? AND is_active = 1",
            (event_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return _attach_distance(row_to_event_dict(row), lat, lng)


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    conn = get_connection()
    try:
        total_active = conn.execute("SELECT COUNT(*) FROM events WHERE is_active = 1").fetchone()[0]
        geocoded_count = conn.execute(
            "SELECT COUNT(*) FROM events WHERE is_active = 1 AND latitude IS NOT NULL AND mode != 'online'"
        ).fetchone()[0]
        runs_rows = conn.execute(
            "SELECT * FROM collector_runs ORDER BY id DESC LIMIT 6"
        ).fetchall()
        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM events WHERE is_active = 1 GROUP BY category"
        ).fetchall()
        src_rows = conn.execute(
            "SELECT source, COUNT(*) AS cnt FROM events WHERE is_active = 1 GROUP BY source"
        ).fetchall()
    finally:
        conn.close()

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

    last_run = recent_runs[0] if recent_runs else None
    return {
        "collecting": is_collecting(),
        "interval_minutes": COLLECT_INTERVAL_MINUTES,
        "next_run_at": _next_run_at.replace(microsecond=0).isoformat() if _next_run_at else None,
        "total_events": int(total_active),
        "geocoded_in_person_events": int(geocoded_count),
        "counts_by_category": {r["category"]: int(r["cnt"]) for r in cat_rows},
        "counts_by_source": {r["source"]: int(r["cnt"]) for r in src_rows},
        "last_run": last_run,
        "recent_runs": recent_runs,
    }


@app.post("/api/collect")
def trigger_collection() -> JSONResponse:
    started = _spawn_collection_thread("manual")
    if not started:
        return JSONResponse(
            status_code=200,
            content={"started": False, "collecting": True, "message": "Collection is already running."},
        )
    return JSONResponse(
        status_code=202,
        content={"started": True, "collecting": True, "message": "Autonomous collection started."},
    )


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.middleware("http")
async def add_cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif path == "/sw.js":
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif path.startswith("/assets/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path in ("/", "/index.html") or path.startswith("/static/data/"):
        response.headers["Cache-Control"] = "public, max-age=0, must-revalidate"
    return response


# Serve static snapshot data & legacy assets
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Serve Vite content-hashed React assets when frontend/dist is built
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/sw.js", include_in_schema=False)
def serve_sw():
    for candidate in (FRONTEND_DIST / "sw.js", STATIC_DIR / "sw.js"):
        if candidate.exists():
            return FileResponse(str(candidate), media_type="application/javascript")
    raise HTTPException(status_code=404, detail="Service worker not found.")


@app.get("/manifest.json", include_in_schema=False)
def serve_manifest():
    for candidate in (FRONTEND_DIST / "manifest.json", STATIC_DIR / "manifest.json"):
        if candidate.exists():
            return FileResponse(str(candidate), media_type="application/manifest+json")
    raise HTTPException(status_code=404, detail="Manifest not found.")


@app.get("/")
def serve_index():
    for candidate in (FRONTEND_DIST / "index.html", STATIC_DIR / "index.html"):
        if candidate.exists():
            return FileResponse(str(candidate))
    raise HTTPException(status_code=404, detail="Frontend not built yet.")
