"""Autonomous multi-source event collection engine for EventScout.

Collects live upcoming events from five public, structured sources:
1. Unstop Public API (hackathons, workshops, conferences, paper/poster presentations, ideathons)
2. Devfolio Public Search API (in-person & online hackathons, strong India coverage)
3. Devpost Public API (in-person, India, and global hackathons)
4. WikiCFP RSS + Detail pages (academic paper presentations & calls for papers)
5. Confs.tech Open Dataset (upcoming global & India technical conferences)
"""

from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import (
    finish_collector_run,
    get_connection,
    prune_expired_events,
    start_collector_run,
    upsert_event,
)
from .geo import normalize_place, resolve_event_coordinates
from .summarizer import build_highlights, build_summary, strip_html

logger = logging.getLogger("eventscout.collector")

USER_AGENT = "EventScout/1.0 (autonomous technical & academic event aggregator)"
_collect_lock = threading.Lock()
_is_collecting = False


def is_collecting() -> bool:
    return _is_collecting


def _http_get_text(url: str, timeout: float = 12.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _http_get_json(url: str, timeout: float = 12.0) -> Any:
    return json.loads(_http_get_text(url, timeout=timeout))


def _http_post_json(url: str, payload: dict[str, Any], timeout: float = 12.0) -> Any:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _make_fingerprint(title: str, city: str) -> str:
    t = re.sub(r"[^a-z0-9]+", "", (title or "").lower())
    c = re.sub(r"[^a-z0-9]+", "", (city or "online").lower())
    return f"{t[:72]}|{c[:30]}"


def _parse_iso_date(value: str | None) -> str | None:
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).date().isoformat()
    except Exception:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
        return m.group(1) if m else None


def _parse_human_date(text: str | None) -> str | None:
    if not text:
        return None
    clean = re.sub(r"\s+", " ", str(text)).strip()
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(clean, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _format_date_range(start_iso: str | None, end_iso: str | None) -> str:
    if not start_iso and not end_iso:
        return ""
    try:
        if start_iso and end_iso and start_iso != end_iso:
            s = datetime.strptime(start_iso[:10], "%Y-%m-%d")
            e = datetime.strptime(end_iso[:10], "%Y-%m-%d")
            if s.year == e.year and s.month == e.month:
                return f"{s.strftime('%b %d')}–{e.strftime('%d, %Y')}"
            if s.year == e.year:
                return f"{s.strftime('%b %d')} – {e.strftime('%b %d, %Y')}"
            return f"{s.strftime('%b %d, %Y')} – {e.strftime('%b %d, %Y')}"
        only = (start_iso or end_iso)[:10]
        return datetime.strptime(only, "%Y-%m-%d").strftime("%b %d, %Y")
    except Exception:
        return (start_iso or end_iso or "")[:10]


def _is_expired(start_date: str | None, end_date: str | None, deadline_date: str | None) -> bool:
    """Return True only if all known event dates are safely in the past."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    known = [d[:10] for d in (end_date, start_date, deadline_date) if d]
    if not known:
        return False
    return max(known) < cutoff


def classify_category(title: str, default: str = "competition", desc: str = "", raw_type: str = "") -> str:
    """Classify an event into one of our canonical discovery categories."""
    t = f"{title} {raw_type}".lower()
    d = (desc or "")[:500].lower()

    if any(k in t for k in ("paper presentation", "poster presentation", "call for papers", "cfp", "research paper", "5-minute presentation", "oral presentation", "manuscript", "technical paper")):
        return "paper_presentation"
    if any(k in t for k in ("ideathon", "idea-thon", "pitchathon", "pitch fest", "innovation pitch")):
        return "ideathon"
    if any(k in t for k in ("hackathon", "hackfest", "hackforge", "buildathon", "datathon", "codeathon", "makethon", "ctf", "hack-")):
        return "hackathon"
    if any(k in t for k in ("workshop", "webinar", "bootcamp", "seminar", "hands-on", "masterclass", "training")):
        return "workshop"
    if any(k in t for k in ("conference", "symposium", "summit", "conclave", "congress", "mun", "fair")):
        return "conference"
    # Secondary check on description
    if "paper presentation" in d or "call for papers" in d or "submit your paper" in d:
        return "paper_presentation"
    if "ideathon" in d:
        return "ideathon"
    if "hackathon" in d:
        return "hackathon"
    return default


def _format_inr_or_prize(prizes: Any) -> str:
    if not prizes:
        return ""
    if isinstance(prizes, str):
        clean = strip_html(prizes).strip()
        if clean in ("$0", "0", "₹0", "INR 0"):
            return ""
        return clean
    if isinstance(prizes, list):
        total_cash = 0.0
        currency = "₹"
        has_cert = False
        labels: list[str] = []
        for p in prizes:
            if not isinstance(p, dict):
                continue
            cash = p.get("cash") or p.get("amount") or p.get("value")
            curr = str(p.get("currency") or "").lower()
            if "usd" in curr or "$" in curr:
                currency = "$"
            elif "inr" in curr or "fa-rupee" in curr or "rupee" in curr or "₹" in curr:
                currency = "₹"
            try:
                val = float(str(cash).replace(",", "").strip())
                if val > 0:
                    total_cash += val
            except Exception:
                pass
            if p.get("certificate"):
                has_cert = True
            name = p.get("name") or p.get("others")
            if isinstance(name, str) and name.strip():
                labels.append(strip_html(name.strip()))
        if total_cash > 0:
            if total_cash >= 1000:
                return f"{currency}{int(total_cash):,}"
            return f"{currency}{int(total_cash)}"
        if labels:
            return labels[0][:40]
        if has_cert:
            return "Certificates & perks"
    return ""


def _safe_location_display(venue: str, city: str, state: str, country: str, mode: str) -> str:
    if mode == "online" and not city and not country:
        return "Online"
    parts: list[str] = []
    for p in (city, state, country):
        ps = (p or "").strip()
        if ps and ps.lower() not in [x.lower() for x in parts]:
            parts.append(ps)
    if parts:
        return ", ".join(parts)
    if venue:
        return venue[:60]
    return "Online" if mode == "online" else "Location TBA"


# ---------------------------------------------------------------------------
# 1. UNSTOP COLLECTOR
# ---------------------------------------------------------------------------
def collect_unstop(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    queries = [
        ("hackathons", None, "hackathon", 35),
        ("workshops", None, "workshop", 25),
        ("conferences", None, "conference", 20),
        ("all", "paper presentation", "paper_presentation", 20),
        ("all", "poster presentation", "paper_presentation", 15),
        ("all", "research paper", "paper_presentation", 15),
        ("all", "symposium", "paper_presentation", 15),
        ("all", "ideathon", "ideathon", 20),
        ("competitions", "coding", "competition", 18),
        ("competitions", "robotics", "competition", 12),
    ]
    seen_ids: set[int] = set()
    events: list[dict[str, Any]] = []

    for opp_type, search_term, default_cat, per_page in queries:
        params: dict[str, Any] = {
            "opportunity": opp_type,
            "per_page": per_page,
            "oppstatus": "open",
        }
        if search_term:
            params["searchTerm"] = search_term
        url = "https://unstop.com/api/public/opportunity/search-result?" + urllib.parse.urlencode(params)
        try:
            payload = _http_get_json(url, timeout=14.0)
            items = ((payload or {}).get("data") or {}).get("data") or []
        except Exception as exc:
            logger.warning("Unstop query %s/%s failed: %s", opp_type, search_term, exc)
            continue

        for item in items:
            oid = item.get("id")
            if not oid or oid in seen_ids:
                continue
            seen_ids.add(int(oid))

            title = strip_html(item.get("title") or "").strip()
            if not title:
                continue

            raw_details = item.get("details") or ""
            clean_desc = strip_html(raw_details)
            region = (item.get("region") or "online").lower()
            mode = region if region in ("offline", "hybrid", "online") else "online"

            addr = item.get("address_with_country_logo") or {}
            venue = strip_html(addr.get("address") or "").strip() if isinstance(addr, dict) else ""
            city = strip_html(addr.get("city") or "").strip() if isinstance(addr, dict) else ""
            state = strip_html(addr.get("state") or "").strip() if isinstance(addr, dict) else ""
            country_obj = addr.get("country") if isinstance(addr, dict) else None
            country = strip_html(country_obj.get("name") or "") if isinstance(country_obj, dict) else ""

            if not city and not venue and isinstance(item.get("locations"), list) and item["locations"]:
                first_loc = item["locations"][0]
                if isinstance(first_loc, str):
                    city = first_loc.strip()
                elif isinstance(first_loc, dict):
                    city = strip_html(first_loc.get("city") or first_loc.get("name") or "")

            # If offline/hybrid says India via country code but lacks city, keep country
            if mode == "online" and city:
                # Some online listings attach organizer city — treat mode as online without pin clutter
                pass

            org_obj = item.get("organisation") or {}
            organizer = strip_html(org_obj.get("name") or "") if isinstance(org_obj, dict) else ""

            regn = item.get("regnRequirements") or {}
            start_date = _parse_iso_date(item.get("start_date"))
            end_date = _parse_iso_date(item.get("end_date"))
            deadline_date = _parse_iso_date(regn.get("end_regn_dt") if isinstance(regn, dict) else None) or end_date
            if _is_expired(start_date, end_date, deadline_date):
                continue

            date_display = _format_date_range(start_date, end_date or deadline_date)

            team_size = ""
            if isinstance(regn, dict):
                mn = regn.get("min_team_size")
                mx = regn.get("max_team_size")
                if mn and mx:
                    team_size = "Individual" if (mn == 1 and mx == 1) else (f"{mn}" if mn == mx else f"{mn}–{mx} members")

            eligibility: list[str] = []
            themes: list[str] = []
            for f in (item.get("filters") or []):
                if not isinstance(f, dict):
                    continue
                fname = strip_html(f.get("name") or "").strip()
                ftype = (f.get("type") or "").lower()
                if not fname:
                    continue
                if ftype == "eligible":
                    eligibility.append(fname)
                elif ftype in ("domain", "category", "theme"):
                    themes.append(fname)
            if not themes:
                for t in (item.get("tags") or []):
                    if isinstance(t, str) and t.strip():
                        themes.append(t.strip())
                    elif isinstance(t, dict) and t.get("name"):
                        themes.append(strip_html(t["name"]))

            category = classify_category(
                title,
                default=default_cat,
                desc=clean_desc,
                raw_type=f"{item.get('type') or ''} {item.get('subtype') or ''}",
            )
            # Filter out unrelated commercial articles matching "paper" searches (e.g., "Custom Paper Bags")
            if default_cat == "paper_presentation":
                combined_low = f"{title} {clean_desc[:400]}".lower()
                if "paper bag" in combined_low or "packaging" in title.lower():
                    continue
                if not any(
                    kw in combined_low
                    for kw in (
                        "paper",
                        "poster",
                        "research",
                        "symposium",
                        "journal",
                        "manuscript",
                        "abstract",
                        "cfp",
                        "presentation",
                        "conference",
                        "seminar",
                        "ieee",
                    )
                ):
                    continue
            if default_cat == "competition" and category == "competition":
                comp_low = f"{title} {clean_desc[:350]}".lower()
                if not any(
                    kw in comp_low
                    for kw in (
                        "coding",
                        "programming",
                        "algorithm",
                        "robot",
                        "ai",
                        "machine learning",
                        "data science",
                        "cyber",
                        "software",
                        "web",
                        "hardware",
                        "iot",
                        "engineering",
                        "embedded",
                        "circuit",
                        "blockchain",
                    )
                ):
                    continue

            # Coordinates: prefer API-supplied lat/lng if present, else geocode
            lat: float | None = None
            lng: float | None = None
            prec = "none"
            if isinstance(addr, dict) and addr.get("lat") and addr.get("lng"):
                try:
                    lat = float(addr["lat"])
                    lng = float(addr["lng"])
                    prec = "venue"
                except (ValueError, TypeError):
                    lat, lng = None, None
            if lat is None and mode != "online":
                allow_remote = geocode_budget[0] > 0
                lat, lng, prec = resolve_event_coordinates(
                    venue=venue,
                    city=city,
                    state=state,
                    country=country or "India",
                    raw_location=f"{venue} {city} {state}",
                    mode=mode,
                    conn=conn,
                    allow_remote=allow_remote,
                    budget=geocode_budget,
                )
                if allow_remote and prec == "city" and city:
                    # Only decrement roughly for non-dictionary hits handled inside cache
                    pass

            location_display = _safe_location_display(venue, city, state, country, mode)
            prize_text = _format_inr_or_prize(item.get("prizes"))
            is_paid = None
            if item.get("isPaid") is not None:
                is_paid = bool(item.get("isPaid"))
            reg_count = item.get("registerCount")
            try:
                reg_count = int(reg_count) if reg_count is not None else None
            except (ValueError, TypeError):
                reg_count = None

            seo_url = item.get("seo_url") or ""
            if not seo_url and item.get("public_url"):
                seo_url = f"https://unstop.com/{str(item['public_url']).lstrip('/')}"
            if not seo_url:
                continue

            image_url = ""
            if isinstance(item.get("thumb"), str) and item["thumb"].startswith("http"):
                image_url = item["thumb"]
            elif isinstance(item.get("logoUrl2"), str) and item["logoUrl2"].startswith("http"):
                image_url = item["logoUrl2"]

            summary = build_summary(
                title=title,
                category=category,
                mode=mode,
                raw_text=clean_desc,
                organizer=organizer,
                location_display=location_display,
                date_display=date_display,
                deadline_date=deadline_date,
                prize_text=prize_text,
                team_size=team_size,
                themes=themes,
            )
            highlights = build_highlights(
                mode=mode,
                date_display=date_display,
                deadline_date=deadline_date,
                prize_text=prize_text,
                team_size=team_size,
                is_paid=is_paid,
                eligibility=eligibility,
                themes=themes,
                registrations_count=reg_count,
            )

            events.append(
                {
                    "external_key": f"unstop:{oid}",
                    "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                    "source": "unstop",
                    "title": title,
                    "category": category,
                    "mode": mode,
                    "summary": summary,
                    "raw_description": clean_desc[:2200],
                    "highlights": highlights,
                    "organizer": organizer,
                    "venue": venue[:160],
                    "city": city,
                    "state": state,
                    "country": country or ("India" if mode != "online" and (city or state) else ""),
                    "location_display": location_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": end_date,
                    "deadline_date": deadline_date,
                    "date_display": date_display,
                    "prize_text": prize_text,
                    "team_size": team_size,
                    "is_paid": is_paid,
                    "registrations_count": reg_count,
                    "themes": themes[:6],
                    "eligibility": eligibility[:6],
                    "url": seo_url,
                    "image_url": image_url,
                }
            )
    return events


# ---------------------------------------------------------------------------
# 2. DEVFOLIO COLLECTOR
# ---------------------------------------------------------------------------
def collect_devfolio(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    seen_uuids: set[str] = set()
    events: list[dict[str, Any]] = []

    for bucket in ("application_open", "upcoming"):
        try:
            payload = _http_post_json(
                "https://api.devfolio.co/api/search/hackathons",
                {"type": bucket, "from": 0, "size": 40},
                timeout=14.0,
            )
            hits = ((payload or {}).get("hits") or {}).get("hits") or []
        except Exception as exc:
            logger.warning("Devfolio bucket %s failed: %s", bucket, exc)
            continue

        for h in hits:
            s = h.get("_source") or {}
            uid = s.get("uuid") or s.get("slug")
            if not uid or uid in seen_uuids:
                continue
            seen_uuids.add(str(uid))

            title = strip_html(s.get("name") or "").strip()
            slug = (s.get("slug") or "").strip()
            if not title or not slug:
                continue

            is_online = bool(s.get("is_online"))
            city = strip_html(s.get("city") or "").strip()
            state = strip_html(s.get("state") or "").strip()
            country = strip_html(s.get("country") or "").strip()
            venue = strip_html(s.get("location") or "").strip()
            apply_mode = (s.get("apply_mode") or "").lower()

            if is_online and not city:
                mode = "online"
            elif apply_mode == "both" and city:
                mode = "hybrid"
            elif city or country:
                mode = "offline" if not is_online else "hybrid"
            else:
                mode = "online"

            start_date = _parse_iso_date(s.get("starts_at"))
            end_date = _parse_iso_date(s.get("ends_at"))
            if _is_expired(start_date, end_date, None):
                continue

            date_display = _format_date_range(start_date, end_date)
            tagline = strip_html(s.get("tagline") or "").strip()
            desc = strip_html(s.get("desc") or "").strip()
            raw_text = f"{tagline}. {desc}".strip(". ") if tagline else desc

            themes: list[str] = []
            for t in (s.get("themes") or []):
                if isinstance(t, str):
                    themes.append(t)
                elif isinstance(t, dict) and t.get("name"):
                    themes.append(strip_html(t["name"]))

            team_min = s.get("team_min")
            team_max = s.get("team_size")
            team_size = ""
            if team_min and team_max:
                team_size = "Individual" if (team_min == 1 and team_max == 1) else f"{team_min}–{team_max} members"
            elif team_max:
                team_size = f"Up to {team_max} members"

            prize_text = _format_inr_or_prize(s.get("prizes"))
            reg_count = s.get("participants_count")
            try:
                reg_count = int(reg_count) if reg_count is not None else None
            except (ValueError, TypeError):
                reg_count = None

            lat, lng, prec = (None, None, "online")
            if mode != "online":
                lat, lng, prec = resolve_event_coordinates(
                    venue=venue,
                    city=city,
                    state=state,
                    country=country,
                    raw_location=f"{venue} {city} {state} {country}",
                    mode=mode,
                    conn=conn,
                    allow_remote=geocode_budget[0] > 0,
                    budget=geocode_budget,
                )

            location_display = _safe_location_display(venue, city, state, country, mode)
            organizer = strip_html(s.get("hosted_by") or "").strip()
            if not organizer and isinstance(s.get("sponsor_tiers"), list):
                for tier in s["sponsor_tiers"]:
                    sponsors = (tier or {}).get("sponsors") or []
                    if sponsors and isinstance(sponsors[0], dict) and sponsors[0].get("name"):
                        organizer = f"Partner: {strip_html(sponsors[0]['name'])}"
                        break

            cover = s.get("cover_img") or ""
            if cover and not cover.startswith("http"):
                cover = ""

            category = classify_category(title, default="hackathon", desc=raw_text)
            summary = build_summary(
                title=title,
                category=category,
                mode=mode,
                raw_text=raw_text,
                organizer=organizer,
                location_display=location_display,
                date_display=date_display,
                prize_text=prize_text,
                team_size=team_size,
                themes=themes,
            )
            highlights = build_highlights(
                mode=mode,
                date_display=date_display,
                prize_text=prize_text,
                team_size=team_size,
                themes=themes,
                registrations_count=reg_count,
            )

            events.append(
                {
                    "external_key": f"devfolio:{uid}",
                    "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                    "source": "devfolio",
                    "title": title,
                    "category": category,
                    "mode": mode,
                    "summary": summary,
                    "raw_description": raw_text[:2200],
                    "highlights": highlights,
                    "organizer": organizer,
                    "venue": venue[:160],
                    "city": city,
                    "state": state,
                    "country": country,
                    "location_display": location_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": end_date,
                    "deadline_date": None,
                    "date_display": date_display,
                    "prize_text": prize_text,
                    "team_size": team_size,
                    "is_paid": False,
                    "registrations_count": reg_count,
                    "themes": themes[:6],
                    "url": f"https://{slug}.devfolio.co",
                    "image_url": cover,
                }
            )
    return events


# ---------------------------------------------------------------------------
# 3. DEVPOST COLLECTOR
# ---------------------------------------------------------------------------
def _parse_devpost_period(period: str) -> tuple[str | None, str | None]:
    """Parse strings like 'Dec 22 - 28, 2026' or 'Jan 10 - Feb 04, 2027'."""
    if not period:
        return None, None
    s = re.sub(r"\s+", " ", period.strip())
    m = re.match(r"^([A-Za-z]+)\s+(\d{1,2})\s*[-–]\s*(\d{1,2}),\s*(\d{4})$", s)
    if m:
        mon, d1, d2, yr = m.groups()
        return _parse_human_date(f"{mon} {d1}, {yr}"), _parse_human_date(f"{mon} {d2}, {yr}")
    m2 = re.match(r"^([A-Za-z]+)\s+(\d{1,2})\s*[-–]\s*([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})$", s)
    if m2:
        mon1, d1, mon2, d2, yr = m2.groups()
        return _parse_human_date(f"{mon1} {d1}, {yr}"), _parse_human_date(f"{mon2} {d2}, {yr}")
    m3 = re.match(r"^([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})\s*[-–]\s*([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})$", s)
    if m3:
        mon1, d1, yr1, mon2, d2, yr2 = m3.groups()
        return _parse_human_date(f"{mon1} {d1}, {yr1}"), _parse_human_date(f"{mon2} {d2}, {yr2}")
    # Single-day dates such as "Feb 06, 2027"
    single = _parse_human_date(s)
    if single:
        return single, single
    return None, None


def collect_devpost(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    urls = [
        "https://devpost.com/api/hackathons?search=India&open_state[]=open&per_page=25",
        "https://devpost.com/api/hackathons?challenge_type[]=in-person&open_state[]=open&per_page=25",
        "https://devpost.com/api/hackathons?open_state[]=open&order_by=recently-added&per_page=15",
    ]
    seen_ids: set[int] = set()
    events: list[dict[str, Any]] = []

    for url in urls:
        try:
            payload = _http_get_json(url, timeout=14.0)
            items = (payload or {}).get("hackathons") or []
        except Exception as exc:
            logger.warning("Devpost query failed (%s): %s", url, exc)
            continue

        for item in items:
            hid = item.get("id")
            if not hid or hid in seen_ids:
                continue
            seen_ids.add(int(hid))

            title = strip_html(item.get("title") or "").strip()
            link = (item.get("url") or "").strip()
            if not title or not link:
                continue

            disp_loc = strip_html(((item.get("displayed_location") or {}).get("location") or "")).strip()
            low_loc = disp_loc.lower()
            is_online = (not disp_loc) or any(tok in low_loc for tok in ("online", "virtual", "global", "worldwide"))
            mode = "online" if is_online and ("hybrid" not in low_loc) else ("hybrid" if "hybrid" in low_loc else "offline")

            period = strip_html(item.get("submission_period_dates") or "").strip()
            start_date, end_date = _parse_devpost_period(period)
            if _is_expired(start_date, end_date, None):
                continue

            date_display = period or _format_date_range(start_date, end_date)
            themes = [strip_html(t.get("name") or "") for t in (item.get("themes") or []) if isinstance(t, dict) and t.get("name")]

            prize_raw = strip_html(item.get("prize_amount") or "").replace(" ", "")
            prize_text = "" if prize_raw in ("", "$0", "0") else prize_raw
            time_left = strip_html(item.get("time_left_to_submission") or "").strip()
            organizer = strip_html(item.get("organization_name") or "").strip()

            reg_count = item.get("registrations_count")
            try:
                reg_count = int(reg_count) if reg_count is not None else None
            except (ValueError, TypeError):
                reg_count = None

            lat, lng, prec = (None, None, "online")
            city = ""
            country = ""
            if mode != "online":
                lat, lng, prec = resolve_event_coordinates(
                    raw_location=disp_loc,
                    mode=mode,
                    conn=conn,
                    allow_remote=geocode_budget[0] > 0,
                    budget=geocode_budget,
                )
                # Extract clean city-like label from displayed location
                city = disp_loc.split(",")[0].split("-")[0].strip()[:40]
                if "india" in low_loc:
                    country = "India"

            location_display = "Online · Global" if mode == "online" else disp_loc
            category = classify_category(title, default="hackathon", desc=" ".join(themes))

            extra_bits = [f"{title} is a {'virtual' if mode == 'online' else mode} hackathon hosted on Devpost"]
            if organizer:
                extra_bits[-1] += f" by {organizer}"
            extra_bits[-1] += "."
            if disp_loc and mode != "online":
                extra_bits.append(f"Location: {disp_loc}.")
            if themes:
                extra_bits.append(f"Featured themes include {', '.join(themes[:4])}.")
            if prize_text:
                extra_bits.append(f"Offers {prize_text} in prizes.")
            if time_left:
                extra_bits.append(f"Submission window: {time_left}.")

            clean_desc = " ".join(extra_bits)
            summary = build_summary(
                title=title,
                category=category,
                mode=mode,
                raw_text=clean_desc,
                organizer=organizer,
                location_display=location_display,
                date_display=date_display,
                prize_text=prize_text,
                themes=themes,
            )
            highlights = build_highlights(
                mode=mode,
                date_display=date_display,
                prize_text=prize_text,
                is_paid=False,
                themes=themes,
                registrations_count=reg_count,
            )
            if time_left:
                highlights.insert(0, time_left)

            thumb = item.get("thumbnail_url") or ""
            if thumb.startswith("//"):
                thumb = "https:" + thumb
            if "thumbnail-placeholder" in thumb:
                thumb = ""

            events.append(
                {
                    "external_key": f"devpost:{hid}",
                    "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                    "source": "devpost",
                    "title": title,
                    "category": category,
                    "mode": mode,
                    "summary": summary,
                    "raw_description": clean_desc,
                    "highlights": highlights[:8],
                    "organizer": organizer,
                    "venue": disp_loc[:160] if mode != "online" else "",
                    "city": city,
                    "state": "",
                    "country": country,
                    "location_display": location_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": end_date,
                    "deadline_date": end_date,
                    "date_display": date_display,
                    "prize_text": prize_text,
                    "team_size": "",
                    "is_paid": False,
                    "registrations_count": reg_count,
                    "themes": themes[:6],
                    "url": link,
                    "image_url": thumb,
                }
            )
    return events


# ---------------------------------------------------------------------------
# 4. WIKICFP COLLECTOR (Paper Presentations & Calls For Papers)
# ---------------------------------------------------------------------------
def _fetch_wikicfp_detail(url: str) -> dict[str, str]:
    """Extract submission deadline, official link, and CFP abstract text from a WikiCFP page."""
    result: dict[str, str] = {}
    try:
        raw_html = _http_get_text(url, timeout=9.0)
    except Exception:
        return result

    m_deadline = re.search(
        r"Submission\s+Deadline.*?<td[^>]*>(.*?)</td>",
        raw_html,
        re.IGNORECASE | re.DOTALL,
    )
    if m_deadline:
        dl_txt = strip_html(m_deadline.group(1)).strip()
        m_date = re.search(r"([A-Z][a-z]{2,8}\s+\d{1,2},\s*\d{4})", dl_txt)
        result["deadline"] = m_date.group(1) if m_date else dl_txt.split("\n")[0].strip()

    m_link = re.search(
        r"Link:\s*<a[^>]+href=[\"']([^\"']+)[\"']",
        raw_html,
        re.IGNORECASE,
    )
    if m_link:
        result["official_url"] = html.unescape(m_link.group(1)).strip()

    m_cfp = re.search(r'<div\s+class="cfp"[^>]*>(.*?)</div>\s*(?:<br|<table|</td>)', raw_html, re.IGNORECASE | re.DOTALL)
    if not m_cfp:
        m_cfp = re.search(r'<div\s+class="cfp"[^>]*>(.*?)</div>', raw_html, re.IGNORECASE | re.DOTALL)
    if m_cfp:
        result["cfp_text"] = strip_html(m_cfp.group(1))

    return result


def collect_wikicfp(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    categories = [
        "artificial intelligence",
        "machine learning",
        "computer science",
        "data mining",
        "robotics",
        "cybersecurity",
        "IoT",
        "engineering",
    ]
    seen_guids: set[str] = set()
    candidates: list[dict[str, Any]] = []

    for cat in categories:
        url = f"http://www.wikicfp.com/cfp/rss?cat={urllib.parse.quote(cat)}"
        try:
            xml_text = _http_get_text(url, timeout=12.0)
            root = ET.fromstring(xml_text)
        except Exception as exc:
            logger.warning("WikiCFP RSS %s failed: %s", cat, exc)
            continue

        for item in root.findall(".//item")[:8]:
            guid = (item.findtext("guid") or item.findtext("link") or "").strip()
            if not guid or guid in seen_guids:
                continue
            seen_guids.add(guid)

            title = strip_html(item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = strip_html(item.findtext("description") or "").strip()
            if not title or not link:
                continue

            # Parse WikiCFP description format: "Conference Name [City, Country] [Jul 23, 2027 - Jul 25, 2027]"
            brackets = re.findall(r"\[([^\]]+)\]", desc)
            loc_str = brackets[0].strip() if len(brackets) >= 1 else ""
            date_str = brackets[1].strip() if len(brackets) >= 2 else ""

            if loc_str.lower() in ("n/a", "tbd", "tba", ""):
                loc_str = ""
            # Detect online CFPs
            mode = "online" if any(k in loc_str.lower() for k in ("online", "virtual")) else ("offline" if loc_str else "hybrid")

            start_date, end_date = (None, None)
            if " - " in date_str:
                p1, p2 = date_str.split(" - ", 1)
                start_date = _parse_human_date(p1)
                end_date = _parse_human_date(p2)
            elif date_str:
                start_date = _parse_human_date(date_str)

            candidates.append(
                {
                    "guid": guid,
                    "title": title,
                    "link": link,
                    "desc": desc,
                    "loc_str": loc_str,
                    "date_str": date_str,
                    "start_date": start_date,
                    "end_date": end_date,
                    "mode": mode,
                    "topic": cat.title(),
                    "is_india": "india" in f"{title} {loc_str} {desc}".lower(),
                }
            )

    # Prioritize India CFPs first, then fetch detail pages concurrently (max 4 workers) for up to 32 CFPs
    candidates.sort(key=lambda c: (0 if c["is_india"] else 1))
    non_expired_cands = [c for c in candidates[:32] if not _is_expired(c["start_date"], c["end_date"], None)]
    details_by_guid: dict[str, dict[str, str]] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {pool.submit(_fetch_wikicfp_detail, c["link"]): c["guid"] for c in non_expired_cands}
        for fut in as_completed(future_map):
            guid = future_map[fut]
            try:
                details_by_guid[guid] = fut.result() or {}
            except Exception:
                details_by_guid[guid] = {}

    events: list[dict[str, Any]] = []
    for c in non_expired_cands:
        deadline_date = None
        cfp_text = ""
        target_url = c["link"]

        detail = details_by_guid.get(c["guid"]) or {}
        if detail.get("deadline"):
            deadline_date = _parse_human_date(detail["deadline"])
        if detail.get("cfp_text"):
            cfp_text = detail["cfp_text"]
        if detail.get("official_url") and detail["official_url"].startswith("http"):
            target_url = detail["official_url"]

        if _is_expired(c["start_date"], c["end_date"], deadline_date):
            continue

        loc_parts = [p.strip() for p in c["loc_str"].split(",") if p.strip()]
        city = loc_parts[0] if len(loc_parts) >= 2 else ""
        country = loc_parts[-1] if loc_parts else ""
        if c["mode"] == "online":
            city = ""

        lat, lng, prec = (None, None, "online")
        if c["mode"] != "online" and c["loc_str"]:
            lat, lng, prec = resolve_event_coordinates(
                city=city,
                country=country,
                raw_location=c["loc_str"],
                mode=c["mode"],
                conn=conn,
                allow_remote=geocode_budget[0] > 0,
                budget=geocode_budget,
            )

        location_display = c["loc_str"] or ("Online / Hybrid" if c["mode"] != "offline" else "Location TBA")
        date_display = _format_date_range(c["start_date"], c["end_date"]) or c["date_str"]

        # Remove duplicated "[City] [Dates]" brackets from RSS description for cleaner fallback text
        clean_rss = re.sub(r"\s*\[[^\]]+\]", "", c["desc"]).strip()
        raw_text = cfp_text if len(cfp_text) > 100 else (
            f"{clean_rss}. Call for papers in {c['topic']}."
            + (f" Held in {location_display}." if location_display else "")
            + (f" Conference dates: {date_display}." if date_display else "")
        )

        # Clean up WikiCFP title format "ACRONYM 2027 : Full Name"
        title = re.sub(r"\s+", " ", c["title"]).strip()
        if " : " in title and len(title) > 90:
            title = title.split(" : ", 1)[1].strip()

        summary = build_summary(
            title=title,
            category="paper_presentation",
            mode=c["mode"],
            raw_text=raw_text,
            organizer="WikiCFP Call for Papers",
            location_display=location_display,
            date_display=date_display,
            deadline_date=deadline_date,
            themes=[c["topic"]],
        )
        highlights = build_highlights(
            mode=c["mode"],
            date_display=date_display,
            deadline_date=deadline_date,
            themes=[c["topic"], "Call for Papers"],
        )

        events.append(
            {
                "external_key": f"wikicfp:{c['guid']}",
                "fingerprint": _make_fingerprint(title, city or country or "online"),
                "source": "wikicfp",
                "title": title,
                "category": "paper_presentation",
                "mode": c["mode"],
                "summary": summary,
                "raw_description": raw_text[:2200],
                "highlights": highlights,
                "organizer": "Academic CFP · WikiCFP",
                "venue": c["loc_str"][:160],
                "city": city,
                "state": "",
                "country": country,
                "location_display": location_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": c["start_date"],
                "end_date": c["end_date"],
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "Individual / Co-authors",
                "is_paid": None,
                "registrations_count": None,
                "themes": [c["topic"], "Research Paper"],
                "url": target_url,
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 5. CONFS.TECH COLLECTOR (Upcoming Tech Conferences)
# ---------------------------------------------------------------------------
def collect_confs_tech(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    topics = ["general", "data", "python", "javascript", "devops", "security", "android", "java", "networking", "ux"]
    seen_urls: set[str] = set()
    events: list[dict[str, Any]] = []

    for topic in topics:
        url = f"https://raw.githubusercontent.com/tech-conferences/conference-data/main/conferences/2027/{topic}.json"
        try:
            items = _http_get_json(url, timeout=10.0)
            if not isinstance(items, list):
                continue
        except Exception as exc:
            logger.warning("confs.tech/%s failed: %s", topic, exc)
            continue

        # Prefer India conferences + a curated sample of upcoming global conferences per topic
        india_items = [x for x in items if (x.get("country") or "").lower() == "india"]
        other_items = [x for x in items if (x.get("country") or "").lower() != "india"][:6]

        for item in india_items + other_items:
            name = strip_html(item.get("name") or "").strip()
            link = (item.get("url") or "").strip()
            if not name or not link or link in seen_urls:
                continue
            seen_urls.add(link)

            start_date = _parse_iso_date(item.get("startDate"))
            end_date = _parse_iso_date(item.get("endDate"))
            cfp_end = _parse_iso_date(item.get("cfpEndDate"))
            if _is_expired(start_date, end_date, cfp_end):
                continue

            city = strip_html(item.get("city") or "").strip()
            country = strip_html(item.get("country") or "").strip()
            is_online = bool(item.get("online"))
            mode = "hybrid" if (is_online and city) else ("online" if is_online else "offline")

            lat, lng, prec = (None, None, "online")
            if mode != "online":
                lat, lng, prec = resolve_event_coordinates(
                    city=city,
                    country=country,
                    raw_location=f"{city}, {country}",
                    mode=mode,
                    conn=conn,
                    allow_remote=geocode_budget[0] > 0,
                    budget=geocode_budget,
                )

            location_display = _safe_location_display("", city, "", country, mode)
            date_display = _format_date_range(start_date, end_date)
            topic_label = topic.upper() if topic in ("ux",) else topic.title()

            mode_phrase = {"offline": "an in-person", "hybrid": "a hybrid", "online": "an online"}.get(mode, "an upcoming")
            desc_parts = [f"{name} is {mode_phrase} {topic_label} technology conference"]
            if location_display and mode != "online":
                desc_parts[0] += f" taking place in {location_display}"
            desc_parts[0] += "."
            if date_display:
                desc_parts.append(f"Scheduled for {date_display}.")
            if cfp_end:
                desc_parts.append(f"Call for papers / proposals deadline: {cfp_end}.")
            if item.get("twitter"):
                desc_parts.append(f"Community updates via {item['twitter']}.")

            raw_text = " ".join(desc_parts)
            cat = "conference"
            themes = [topic_label]
            if cfp_end and not _is_expired(None, None, cfp_end):
                themes.append("CFP Open")

            summary = build_summary(
                title=name,
                category=cat,
                mode=mode,
                raw_text=raw_text,
                location_display=location_display,
                date_display=date_display,
                deadline_date=cfp_end,
                themes=themes,
            )
            highlights = build_highlights(
                mode=mode,
                date_display=date_display,
                deadline_date=cfp_end,
                themes=themes,
            )

            events.append(
                {
                    "external_key": f"confs_tech:{normalize_place(name)}:{start_date or ''}",
                    "fingerprint": _make_fingerprint(name, city if mode != "online" else "online"),
                    "source": "confs_tech",
                    "title": name,
                    "category": cat,
                    "mode": mode,
                    "summary": summary,
                    "raw_description": raw_text,
                    "highlights": highlights,
                    "organizer": f"{topic_label} Conference Community",
                    "venue": "",
                    "city": city,
                    "state": "",
                    "country": country,
                    "location_display": location_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": end_date,
                    "deadline_date": cfp_end,
                    "date_display": date_display,
                    "prize_text": "",
                    "team_size": "",
                    "is_paid": None,
                    "registrations_count": None,
                    "themes": themes,
                    "url": link,
                    "image_url": "",
                }
            )
    return events


# ---------------------------------------------------------------------------
# ORCHESTRATOR
# ---------------------------------------------------------------------------
def run_collection(trigger: str = "manual") -> dict[str, Any]:
    """Run all five autonomous collectors, persist results, and record run telemetry."""
    global _is_collecting
    if not _collect_lock.acquire(blocking=False):
        return {"status": "already_running", "message": "A collection run is already in progress."}

    _is_collecting = True
    t0 = time.monotonic()
    conn = get_connection()
    run_id = start_collector_run(conn, trigger=trigger)
    sources_report: dict[str, Any] = {}
    total_added = 0
    total_updated = 0
    errors: list[str] = []

    collectors = [
        ("unstop", collect_unstop),
        ("devfolio", collect_devfolio),
        ("devpost", collect_devpost),
        ("wikicfp", collect_wikicfp),
        ("confs_tech", collect_confs_tech),
    ]

    try:
        # Budget of remote Nominatim geocoding requests per run (cache makes repeat runs instant)
        geocode_budget = [12]
        for source_name, fn in collectors:
            st = time.monotonic()
            added = 0
            updated = 0
            fetched = 0
            status = "ok"
            err_msg = None
            try:
                items = fn(conn, geocode_budget)
                fetched = len(items)
                for ev in items:
                    res = upsert_event(conn, ev)
                    if res == "added":
                        added += 1
                    else:
                        updated += 1
                conn.commit()
            except Exception as exc:
                status = "error"
                err_msg = str(exc)[:220]
                errors.append(f"{source_name}: {err_msg}")
                logger.exception("Collector %s crashed", source_name)

            total_added += added
            total_updated += updated
            sources_report[source_name] = {
                "status": status if fetched > 0 or status == "error" else "empty",
                "fetched": fetched,
                "added": added,
                "updated": updated,
                "duration_ms": int((time.monotonic() - st) * 1000),
                "error": err_msg,
            }

        # Prune events whose latest known date is safely in the past
        cutoff = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
        pruned_count = prune_expired_events(conn, cutoff)
        if pruned_count:
            logger.info("Pruned %d expired events (cutoff=%s)", pruned_count, cutoff)

        duration_ms = int((time.monotonic() - t0) * 1000)
        ok_sources = sum(1 for v in sources_report.values() if v["status"] == "ok")
        overall_status = "ok" if ok_sources == len(collectors) else ("partial" if ok_sources > 0 else "error")
        finish_collector_run(
            conn,
            run_id=run_id,
            status=overall_status,
            sources=sources_report,
            added=total_added,
            updated=total_updated,
            duration_ms=duration_ms,
            error_message="; ".join(errors) if errors else None,
        )
        total_active = conn.execute("SELECT COUNT(*) FROM events WHERE is_active = 1").fetchone()[0]
        return {
            "run_id": run_id,
            "status": overall_status,
            "trigger": trigger,
            "added": total_added,
            "updated": total_updated,
            "total_active": int(total_active),
            "duration_ms": duration_ms,
            "sources": sources_report,
        }
    finally:
        conn.close()
        _is_collecting = False
        _collect_lock.release()
