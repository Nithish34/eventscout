"""Additional verified autonomous collectors for EventScout (v3 coverage upgrade).

Adds 10 zero-key, no-browser public sources:
- KnowAFest (India college fests, paper presentations, symposiums, CTFs via RSS)
- EasyChair Smart CFP (global & India academic CFPs via structured HTML table)
- CCF-Deadlines (top CS/AI/Security/Systems conferences & deadlines via GitHub YAML)
- CTFtime (upcoming cybersecurity CTFs via public JSON API)
- FOSS United (IndiaFOSS, city meetups, grants & hackathons via Atom feed)
- Hack Club (student hackathons with exact coordinates via JSON API)
- CodeChef (upcoming rated DSA/CP contests via JSON API)
- LeetCode (upcoming Weekly & Biweekly contests via public GraphQL)
- AtCoder (upcoming rated contests via HTML table)
- Meetup (Indian tech hubs via schema.org/Event JSON-LD)
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

from .geo import canonicalize_city, canonicalize_country, resolve_event_coordinates
from .summarizer import build_highlights, build_summary, strip_html

logger = logging.getLogger("eventscout.collector.extra")

# Reusable meetup search hubs (India's top tech cities)
_MEETUP_HUBS = [
    ("in--bangalore", "Bengaluru", "Karnataka"),
    ("in--chennai", "Chennai", "Tamil Nadu"),
    ("in--hyderabad", "Hyderabad", "Telangana"),
    ("in--mumbai", "Mumbai", "Maharashtra"),
    ("in--pune", "Pune", "Maharashtra"),
    ("in--delhi", "New Delhi", "Delhi"),
]

_CCFDDL_SUB_LABELS = {
    "AI": "Artificial Intelligence",
    "CG": "Computer Graphics",
    "CT": "Theory",
    "DB": "Databases",
    "DS": "Distributed Systems",
    "HI": "HCI",
    "MX": "Interdisciplinary",
    "NW": "Networking",
    "SC": "Security & Privacy",
    "SE": "Software Engineering",
}

_KNOWAFEST_TECH_RE = re.compile(
    r"\b(?:hack|hackathon|ctf|cyber|ai\b|ml\b|data|cloud|web|app|code|coding|tech|robot|"
    r"iot|electronics|ece|eee|cse|it\b|computer|software|python|java|rust|symposium|paper|"
    r"poster|conference|workshop|fdp|ideathon|pitch|startup|entrepreneur|engineering|drone|"
    r"aerospace|chip|vlsi|blockchain|quantum|agent|llm)\b",
    re.I,
)

_NON_TECH_NOISE_RE = re.compile(
    r"\b(?:dance|singing|fashion show|cricket|football|badminton|chess tournament|"
    r"rangoli|mehendi|photography contest|short film|treasure hunt|battle of bands|"
    r"stand[- ]?up comedy|nye\b|new year party|concert|dj night|yoga|marathon)\b",
    re.I,
)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_rss_or_atom(xml_text: str) -> list[dict[str, str]]:
    """Parse RSS 2.0 (<item>) or Atom (<entry>) XML into normalized dictionaries."""
    items: list[dict[str, str]] = []
    if not xml_text:
        return items
    try:
        root = ET.fromstring(xml_text.encode("utf-8", errors="replace"))
    except ET.ParseError:
        return items

    for node in root.iter():
        tag = _strip_ns(node.tag).lower()
        if tag not in ("item", "entry"):
            continue
        entry: dict[str, str] = {}
        cats: list[str] = []
        for child in node:
            ctag = _strip_ns(child.tag).lower()
            text = (child.text or "").strip()
            if ctag == "title":
                entry["title"] = text
            elif ctag == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").lower()
                if href and (rel == "alternate" or "link" not in entry):
                    entry["link"] = href
                elif text and "link" not in entry:
                    entry["link"] = text
            elif ctag in ("description", "content", "summary"):
                if len(text) > len(entry.get("description", "")):
                    entry["description"] = text
            elif ctag == "category":
                val = (child.attrib.get("term") or text).strip()
                if val:
                    cats.append(val)
            elif ctag in ("pubdate", "published", "updated"):
                if "date" not in entry or ctag in ("pubdate", "published"):
                    entry["date"] = text
            elif ctag == "author":
                name_el = next((c for c in child if _strip_ns(c.tag).lower() == "name"), None)
                if name_el is not None and (name_el.text or "").strip():
                    entry["author"] = name_el.text.strip()
        entry["categories"] = ", ".join(cats)
        if entry.get("title") and entry.get("link"):
            items.append(entry)
    return items


def parse_jsonld_events(html_text: str) -> list[dict[str, Any]]:
    """Extract all schema.org Event objects from HTML <script type='application/ld+json'> tags."""
    out: list[dict[str, Any]] = []
    if not html_text:
        return out
    blocks = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        re.S | re.I,
    )

    def _visit(obj: Any) -> None:
        if isinstance(obj, list):
            for item in obj:
                _visit(item)
        elif isinstance(obj, dict):
            typ = obj.get("@type")
            types = typ if isinstance(typ, list) else [typ]
            if any(isinstance(t, str) and "event" in t.lower() for t in types):
                out.append(obj)
            if "@graph" in obj:
                _visit(obj["@graph"])

    for block in blocks:
        raw = block.strip()
        if not raw:
            continue
        try:
            _visit(json.loads(raw))
        except Exception:
            continue
    return out


def parse_ccfddl_yaml(yaml_text: str) -> list[dict[str, Any]]:
    """Zero-dependency parser for ccfddl.github.io/conference/allconf.yml."""
    confs: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    cur_ed: dict[str, Any] | None = None
    in_rank = False
    in_confs = False
    in_timeline = False

    def _clean_val(v: str) -> str:
        return v.strip().strip("'\"")

    for raw_line in (yaml_text or "").splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        line = raw_line.strip()

        if indent == 0 and line.startswith("- title:"):
            if cur is not None:
                confs.append(cur)
            cur = {
                "title": _clean_val(line.split(":", 1)[1]),
                "description": "",
                "sub": "",
                "ccf": "",
                "confs": [],
            }
            cur_ed = None
            in_rank = in_confs = in_timeline = False
            continue

        if cur is None:
            continue

        if indent == 2 and not (in_confs and line.startswith("- year:")):
            in_rank = in_confs = in_timeline = False
            cur_ed = None
            if line.startswith("description:"):
                cur["description"] = _clean_val(line.split(":", 1)[1])
            elif line.startswith("sub:"):
                cur["sub"] = _clean_val(line.split(":", 1)[1])
            elif line.startswith("rank:"):
                in_rank = True
            elif line.startswith("confs:"):
                in_confs = True
        elif indent == 4 and in_rank:
            if line.startswith("ccf:"):
                cur["ccf"] = _clean_val(line.split(":", 1)[1])
        elif in_confs:
            if indent in (2, 4) and line.startswith("- year:"):
                yr_raw = _clean_val(line.split(":", 1)[1])
                cur_ed = {"year": yr_raw, "id": "", "link": "", "date": "", "place": "", "deadlines": []}
                cur["confs"].append(cur_ed)
                in_timeline = False
            elif cur_ed is not None:
                if line.startswith("timeline:"):
                    in_timeline = True
                elif in_timeline and "deadline:" in line and not line.startswith("abstract_deadline"):
                    val = _clean_val(line.split("deadline:", 1)[1])
                    if val and val.upper() != "TBD":
                        cur_ed["deadlines"].append(val)
                elif not in_timeline and indent >= 4:
                    if line.startswith("id:"):
                        cur_ed["id"] = _clean_val(line.split(":", 1)[1])
                    elif line.startswith("link:"):
                        cur_ed["link"] = _clean_val(line.split(":", 1)[1])
                    elif line.startswith("date:"):
                        cur_ed["date"] = _clean_val(line.split(":", 1)[1])
                    elif line.startswith("place:"):
                        cur_ed["place"] = _clean_val(line.split(":", 1)[1])
                elif in_timeline and re.match(r"^(timezone|date|place|link|id):", line):
                    in_timeline = False
                    k, v = line.split(":", 1)
                    cur_ed[k.strip()] = _clean_val(v)

    if cur is not None:
        confs.append(cur)
    return confs


def _parse_knowafest_detail(html_text: str) -> dict[str, str]:
    """Extract location/date/description hints from a KnowAFest event page."""
    out: dict[str, str] = {}
    if not html_text:
        return out
    evs = parse_jsonld_events(html_text)
    if evs:
        ev = evs[0]
        if ev.get("startDate"):
            out["start_date"] = str(ev["startDate"])
        if ev.get("endDate"):
            out["end_date"] = str(ev["endDate"])
        if ev.get("description"):
            out["description"] = strip_html(str(ev["description"]))
        loc = ev.get("location")
        if isinstance(loc, dict):
            addr = loc.get("address") or {}
            if isinstance(addr, dict):
                out["city"] = str(addr.get("addressLocality") or "")
                out["state"] = str(addr.get("addressRegion") or "")
                out["venue"] = str(loc.get("name") or "")
    return out


# ---------------------------------------------------------------------------
# 13. KnowAFest (India College Fests, Paper Presentations & Symposiums RSS)
# ---------------------------------------------------------------------------
def collect_knowafest(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    xml_text = c._http_get_text("https://www.knowafest.com/feed.xml", timeout=12.0)
    entries = parse_rss_or_atom(xml_text)
    filtered_entries = []
    for item in entries:
        blob = f"{item.get('title', '')} {item.get('categories', '')} {item.get('description', '')}"
        if _NON_TECH_NOISE_RE.search(blob) and not _KNOWAFEST_TECH_RE.search(item.get("title", "")):
            continue
        if not _KNOWAFEST_TECH_RE.search(blob):
            continue
        filtered_entries.append(item)

    # Enrich top 18 entries with JSON-LD from detail pages concurrently for exact dates/venue
    details: dict[str, dict[str, str]] = {}
    targets = [it["link"] for it in filtered_entries[:18] if it.get("link")]
    if targets:
        with ThreadPoolExecutor(max_workers=5) as pool:
            futs = {pool.submit(c._http_get_text, u, 8.0): u for u in targets}
            for fut in as_completed(futs):
                u = futs[fut]
                try:
                    details[u] = _parse_knowafest_detail(fut.result())
                except Exception:
                    continue

    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in filtered_entries:
        title = html.unescape(item["title"]).strip()
        url = item["link"].strip()
        if not title or not url or url in seen:
            continue
        seen.add(url)

        det = details.get(url, {})
        raw_desc = det.get("description") or strip_html(item.get("description", ""))
        cats_text = item.get("categories", "")

        start_date = c._parse_iso_date(det.get("start_date"))
        end_date = c._parse_iso_date(det.get("end_date")) or start_date
        start_date, end_date, deadline_date = c._sanitize_dates(start_date, end_date, None)
        if c._is_expired(start_date, end_date, deadline_date):
            continue

        # Parse organizer / city hints from KnowAFest description text when JSON-LD omits them
        venue = (det.get("venue") or "").strip()
        city = (det.get("city") or "").strip()
        state = (det.get("state") or "").strip()
        organizer = ""

        org_m = re.search(r"organi[sz]ed\s+by\s+([^.,\n]{4,90})", raw_desc, re.I)
        if org_m:
            organizer = org_m.group(1).strip()
        if not city:
            in_m = re.search(
                r"\bin\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?),\s*([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)",
                raw_desc,
            )
            if in_m:
                city = in_m.group(1).strip()
                state = in_m.group(2).strip()

        city = canonicalize_city(city)
        country = canonicalize_country("India", state=state, city=city)
        mode = "online" if re.search(r"\bonline\b|\bvirtual\b", f"{title} {cats_text}", re.I) and not city else "offline"
        mode = c._reconcile_mode(mode, raw_desc)

        category = c.classify_category(title, default="conference", desc=f"{cats_text} {raw_desc[:300]}")
        is_paid, fee_note = c._reconcile_fee_and_text(raw_desc, None)
        prize_text = c._extract_prize_from_text(raw_desc)
        date_display = c._format_date_range(start_date, end_date)
        loc_display = c._safe_location_display(venue, city, state, country, mode)

        lat, lng, prec = resolve_event_coordinates(
            venue=venue,
            city=city,
            state=state,
            country=country,
            raw_location=f"{venue}, {city}, {state}, India" if city else organizer,
            mode=mode,
            conn=conn,
            allow_remote=geocode_budget[0] > 0,
            budget=geocode_budget,
            organizer=organizer,
        )

        slug = urllib.parse.urlsplit(url).path.rstrip("/").split("/")[-1][:80]
        summary = build_summary(
            title=title,
            category=category,
            mode=mode,
            raw_text=raw_desc,
            organizer=organizer,
            location_display=loc_display,
            date_display=date_display,
            prize_text=prize_text,
        )
        highlights = build_highlights(
            mode=mode,
            deadline_date=deadline_date,
            prize_text=prize_text,
            is_paid=is_paid,
            fee_note=fee_note,
        )
        events.append(
            {
                "external_key": f"knowafest:{slug}",
                "fingerprint": c._make_fingerprint(title, city or "india"),
                "source": "knowafest",
                "title": title,
                "category": category,
                "mode": mode,
                "summary": summary,
                "raw_description": raw_desc[:4000],
                "highlights": highlights,
                "organizer": organizer,
                "venue": venue,
                "city": city,
                "state": state,
                "country": country,
                "location_display": loc_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": prize_text,
                "team_size": "",
                "is_paid": is_paid,
                "registrations_count": None,
                "themes": [t.strip() for t in cats_text.split(",") if t.strip()][:4],
                "eligibility": ["Students", "College Teams"] if category in ("hackathon", "paper_presentation") else [],
                "url": url,
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 14. EasyChair Smart CFP (Structured HTML Table)
# ---------------------------------------------------------------------------
def collect_easychair(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    html_text = c._http_get_text("https://easychair.org/cfp/", timeout=14.0)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html_text, re.S | re.I)

    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    # Prioritize India + high-signal tech/CS CFPs while keeping total bounded
    parsed_rows: list[tuple[bool, dict[str, str]]] = []
    for row_html in rows:
        link_m = re.search(r'href="(/cfp/[A-Za-z0-9_.\-]{2,})"', row_html)
        if not link_m:
            continue
        rel_link = link_m.group(1)
        if rel_link in seen or rel_link.lower() in ("/cfp/", "/cfp/random"):
            continue
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S | re.I)
        if len(tds) < 5:
            continue
        acronym = strip_html(tds[0]).strip()
        full_name = strip_html(tds[1]).strip()
        loc_raw = strip_html(tds[2]).strip()
        sub_dl_raw = strip_html(tds[3]).strip()
        start_raw = strip_html(tds[4]).strip()
        topics_raw = strip_html(tds[5]).strip() if len(tds) >= 6 else ""
        if not acronym and not full_name:
            continue
        seen.add(rel_link)
        is_india = "india" in loc_raw.lower()
        parsed_rows.append(
            (
                is_india,
                {
                    "rel_link": rel_link,
                    "acronym": acronym,
                    "full_name": full_name,
                    "loc_raw": loc_raw,
                    "sub_dl_raw": sub_dl_raw,
                    "start_raw": start_raw,
                    "topics_raw": topics_raw,
                },
            )
        )

    # All India rows first, then top 80 global upcoming CFPs
    parsed_rows.sort(key=lambda x: (0 if x[0] else 1))
    india_cap_and_global = [r for is_in, r in parsed_rows if is_in] + [
        r for is_in, r in parsed_rows if not is_in
    ][:80]

    for r in india_cap_and_global:
        acronym = r["acronym"]
        full_name = r["full_name"]
        title = f"{acronym}: {full_name}" if acronym and full_name and acronym.lower() not in full_name.lower() else (full_name or acronym)
        loc_raw = r["loc_raw"]
        deadline_date = c._parse_human_date(r["sub_dl_raw"])
        start_date = c._parse_human_date(r["start_raw"])
        start_date, end_date, deadline_date = c._sanitize_dates(start_date, start_date, deadline_date)
        if c._is_expired(start_date, end_date, deadline_date):
            continue

        is_online = bool(re.search(r"\b(?:online|virtual|remote)\b", loc_raw, re.I))
        mode = "online" if is_online else "offline"
        parts = [p.strip() for p in loc_raw.split(",") if p.strip()]
        city = canonicalize_city(parts[0]) if parts and not is_online else ""
        country = canonicalize_country(parts[-1] if len(parts) >= 2 else "", city=city, raw_location=loc_raw) if not is_online else ""
        state = parts[1] if len(parts) >= 3 and not is_online else ""
        loc_display = c._safe_location_display("", city, state, country, mode)
        date_display = c._format_date_range(start_date, end_date)
        url = f"https://easychair.org{r['rel_link']}"

        themes = [t.strip() for t in re.split(r"[,;\n]+|\s{2,}", r["topics_raw"]) if t.strip()][:5]
        category = "workshop" if "workshop" in title.lower() else "paper_presentation"
        desc = f"Call for papers hosted on EasyChair Smart CFP for {title}."
        if themes:
            desc += f" Topics include {', '.join(themes)}."
        if loc_display and mode != "online":
            desc += f" Scheduled in {loc_display}."

        lat, lng, prec = resolve_event_coordinates(
            city=city,
            state=state,
            country=country,
            raw_location=loc_raw,
            mode=mode,
            conn=conn,
            allow_remote=False,
            budget=geocode_budget,
        )
        slug = r["rel_link"].removeprefix("/cfp/").strip("/")
        events.append(
            {
                "external_key": f"easychair:{slug}",
                "fingerprint": c._make_fingerprint(title, city or "online"),
                "source": "easychair",
                "title": title[:160],
                "category": category,
                "mode": mode,
                "summary": build_summary(
                    title=title,
                    category=category,
                    mode=mode,
                    raw_text=desc,
                    location_display=loc_display,
                    date_display=date_display,
                ),
                "raw_description": desc,
                "highlights": build_highlights(mode=mode, deadline_date=deadline_date),
                "organizer": acronym or "EasyChair CFP",
                "venue": "",
                "city": city,
                "state": state,
                "country": country,
                "location_display": loc_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "",
                "is_paid": None,
                "registrations_count": None,
                "themes": themes,
                "eligibility": ["Researchers", "Authors", "Students"],
                "url": url,
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 15. CCF-Deadlines (Top CS/AI/Security/Systems Conferences via YAML)
# ---------------------------------------------------------------------------
def collect_ccfddl(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    yaml_text = c._http_get_text("https://ccfddl.github.io/conference/allconf.yml", timeout=16.0)
    confs = parse_ccfddl_yaml(yaml_text)
    today_iso = datetime.now(timezone.utc).date().isoformat()
    events: list[dict[str, Any]] = []

    for conf in confs:
        acronym = conf.get("title") or ""
        full_desc = conf.get("description") or ""
        sub_label = _CCFDDL_SUB_LABELS.get(conf.get("sub", ""), conf.get("sub", "Computer Science"))
        ccf_rank = conf.get("ccf") or ""

        for ed in conf.get("confs") or []:
            year = str(ed.get("year") or "")
            if year not in ("2026", "2027", "2028"):
                continue
            link = (ed.get("link") or "").strip()
            if not link:
                continue

            # Pick earliest future deadline if available
            future_dls = []
            for dl in ed.get("deadlines") or []:
                iso = c._parse_iso_date(dl.replace(" ", "T") if " " in dl and "T" not in dl else dl)
                if iso and iso >= today_iso:
                    future_dls.append(iso)
            deadline_date = min(future_dls) if future_dls else None
            if not deadline_date:
                # Skip editions whose CFP deadline has passed
                continue

            place = (ed.get("place") or "").strip()
            is_online = bool(re.search(r"\b(?:virtual|online|remote)\b", place, re.I)) or not place
            mode = "online" if is_online else "offline"
            parts = [p.strip() for p in place.split(",") if p.strip()]
            city = canonicalize_city(parts[0]) if parts and not is_online else ""
            country = canonicalize_country(parts[-1] if len(parts) >= 2 else "", city=city, raw_location=place) if not is_online else ""
            loc_display = c._safe_location_display("", city, "", country, mode)

            date_display = (ed.get("date") or "").strip()
            # Try parsing start date from "Month D-D, YYYY"
            start_date = None
            m_dt = re.match(r"^([A-Za-z]+\s+\d{1,2})(?:\s*[-–]\s*(?:[A-Za-z]+\s+)?\d{1,2})?,?\s*(\d{4})", date_display)
            if m_dt:
                start_date = c._parse_human_date(f"{m_dt.group(1)}, {m_dt.group(2)}")

            title = f"{acronym} {year}" if acronym else full_desc
            rank_tag = f"CCF-{ccf_rank}" if ccf_rank in ("A", "B", "C") else ""
            summary_src = (
                f"{full_desc} ({title}) is a {rank_tag + ' ' if rank_tag else ''}{sub_label} "
                f"research conference accepting paper submissions until {deadline_date}."
            )
            if loc_display and mode != "online":
                summary_src += f" Venue: {loc_display}."

            lat, lng, prec = resolve_event_coordinates(
                city=city,
                country=country,
                raw_location=place,
                mode=mode,
                conn=conn,
                allow_remote=False,
                budget=geocode_budget,
            )
            ed_id = ed.get("id") or f"{acronym.lower()}{year}"
            themes = [sub_label] + ([f"CCF {ccf_rank}"] if rank_tag else [])
            events.append(
                {
                    "external_key": f"ccfddl:{ed_id}",
                    "fingerprint": c._make_fingerprint(title, city or "online"),
                    "source": "ccfddl",
                    "title": title,
                    "category": "paper_presentation",
                    "mode": mode,
                    "summary": build_summary(
                        title=title,
                        category="paper_presentation",
                        mode=mode,
                        raw_text=summary_src,
                        location_display=loc_display,
                        date_display=date_display,
                    ),
                    "raw_description": summary_src,
                    "highlights": build_highlights(mode=mode, deadline_date=deadline_date),
                    "organizer": acronym,
                    "venue": "",
                    "city": city,
                    "state": "",
                    "country": country,
                    "location_display": loc_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": None,
                    "deadline_date": deadline_date,
                    "date_display": date_display or f"CFP Due {deadline_date}",
                    "prize_text": "",
                    "team_size": "",
                    "is_paid": None,
                    "registrations_count": None,
                    "themes": themes,
                    "eligibility": ["Researchers", "PhD / Grad Students", "Academics"],
                    "url": link,
                    "image_url": "",
                }
            )
    return events


# ---------------------------------------------------------------------------
# 16. CTFtime (Upcoming Cybersecurity CTFs JSON API)
# ---------------------------------------------------------------------------
def collect_ctftime(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    now_ts = int(time.time())
    url = f"https://ctftime.org/api/v1/events/?limit=60&start={now_ts}"
    items = c._http_get_json(url, timeout=12.0)
    if not isinstance(items, list):
        return []

    events: list[dict[str, Any]] = []
    for it in items:
        title = (it.get("title") or "").strip()
        cid = it.get("id")
        if not title or cid is None:
            continue
        start_date = c._parse_iso_date(it.get("start"))
        end_date = c._parse_iso_date(it.get("finish")) or start_date
        start_date, end_date, deadline_date = c._sanitize_dates(start_date, end_date, start_date)
        if c._is_expired(start_date, end_date, deadline_date):
            continue

        onsite = bool(it.get("onsite"))
        loc_raw = (it.get("location") or "").strip()
        mode = "offline" if onsite and loc_raw else "online"
        city = ""
        country = ""
        if mode == "offline" and loc_raw:
            parts = [p.strip() for p in loc_raw.split(",") if p.strip()]
            city = canonicalize_city(parts[0])
            country = canonicalize_country(parts[-1] if len(parts) >= 2 else "", city=city, raw_location=loc_raw)
        loc_display = c._safe_location_display("", city, "", country, mode)

        lat, lng, prec = resolve_event_coordinates(
            city=city,
            country=country,
            raw_location=loc_raw,
            mode=mode,
            conn=conn,
            allow_remote=False,
            budget=geocode_budget,
        )
        raw_desc = strip_html(it.get("description") or "")
        orgs = [o.get("name", "") for o in (it.get("organizers") or []) if isinstance(o, dict) and o.get("name")]
        organizer = ", ".join(orgs[:2])
        fmt = (it.get("format") or "Jeopardy").strip()
        prizes_raw = strip_html(it.get("prizes") or "")
        prize_text = c._extract_prize_from_text(prizes_raw) or (prizes_raw[:40] if prizes_raw and len(prizes_raw) <= 40 else "")
        date_display = c._format_date_range(start_date, end_date)
        event_url = (it.get("url") or it.get("ctftime_url") or f"https://ctftime.org/event/{cid}").strip()
        if not raw_desc:
            raw_desc = f"{title} is a {fmt} cybersecurity Capture The Flag (CTF) competition."

        restrictions = (it.get("restrictions") or "").strip()
        eligibility = [restrictions] if restrictions else ["Open to all"]
        events.append(
            {
                "external_key": f"ctftime:{cid}",
                "fingerprint": c._make_fingerprint(title, city or "online"),
                "source": "ctftime",
                "title": title,
                "category": "ctf",
                "mode": mode,
                "summary": build_summary(
                    title=title,
                    category="ctf",
                    mode=mode,
                    raw_text=raw_desc,
                    organizer=organizer,
                    location_display=loc_display,
                    date_display=date_display,
                    prize_text=prize_text,
                ),
                "raw_description": raw_desc[:4000],
                "highlights": build_highlights(
                    mode=mode,
                    deadline_date=deadline_date,
                    prize_text=prize_text,
                    is_paid=False,
                ),
                "organizer": organizer or "CTFtime",
                "venue": "",
                "city": city,
                "state": "",
                "country": country,
                "location_display": loc_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": prize_text,
                "team_size": "Team",
                "is_paid": False,
                "registrations_count": int(it.get("participants") or 0) or None,
                "themes": ["Cybersecurity", "CTF", fmt],
                "eligibility": eligibility,
                "url": event_url,
                "image_url": (it.get("logo") or "").strip(),
            }
        )
    return events


# ---------------------------------------------------------------------------
# 17. FOSS United (IndiaFOSS, City Meetups & Grants Atom Feed)
# ---------------------------------------------------------------------------
def collect_fossunited(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    xml_text = c._http_get_text("https://fossunited.org/events/timeline/rss.xml", timeout=12.0)
    entries = parse_rss_or_atom(xml_text)
    events: list[dict[str, Any]] = []
    for item in entries:
        raw_title = html.unescape(item["title"]).strip()
        url = item["link"].strip()
        title_parts = [p.strip() for p in raw_title.split("|")]
        title = title_parts[0]
        raw_html = item.get("description", "")
        plain = strip_html(raw_html)

        loc_m = re.search(r"Location:\s*([^\n]+)", plain)
        start_m = re.search(r"Start:\s*([^\n]+)", plain)
        end_m = re.search(r"End:\s*([^\n]+)", plain)
        chap_m = re.search(r"Chapter:\s*([^\n]+)", plain)

        loc_raw = (loc_m.group(1).strip() if loc_m else (title_parts[1] if len(title_parts) > 1 else "")).strip()
        start_date = c._parse_human_date(start_m.group(1) if start_m else "") or c._parse_iso_date(item.get("date"))
        end_date = c._parse_human_date(end_m.group(1) if end_m else "") or start_date
        start_date, end_date, deadline_date = c._sanitize_dates(start_date, end_date, None)
        if c._is_expired(start_date, end_date, deadline_date):
            continue

        is_online = not loc_raw or bool(re.search(r"\bonline\b|\bvirtual\b", loc_raw, re.I))
        mode = "online" if is_online else "offline"
        city = ""
        state = ""
        if not is_online:
            parts = [p.strip() for p in loc_raw.split(",") if p.strip()]
            city = canonicalize_city(parts[-2] if len(parts) >= 2 else parts[0])
            state = parts[-1] if len(parts) >= 2 else ""
        country = "India" if not is_online else ""
        loc_display = c._safe_location_display(loc_raw if not is_online else "", city, state, country, mode)
        date_display = c._format_date_range(start_date, end_date)
        organizer = chap_m.group(1).strip() if chap_m else (item.get("author") or "FOSS United")

        lat, lng, prec = resolve_event_coordinates(
            city=city,
            state=state,
            country=country,
            raw_location=loc_raw,
            mode=mode,
            conn=conn,
            allow_remote=False,
            budget=geocode_budget,
        )
        # Strip metadata header lines for cleaner summary text
        body_clean = re.sub(r"^(?:Type|Chapter|Location|Start|End|Must Attend):.*$", "", plain, flags=re.M).strip()
        category = c.classify_category(title, default="meetup", desc=body_clean[:400])
        slug = re.sub(r"[^a-z0-9]+", "-", f"{title}-{start_date or ''}".lower()).strip("-")[:80]
        events.append(
            {
                "external_key": f"fossunited:{slug}",
                "fingerprint": c._make_fingerprint(title, city or "online"),
                "source": "fossunited",
                "title": title,
                "category": category,
                "mode": mode,
                "summary": build_summary(
                    title=title,
                    category=category,
                    mode=mode,
                    raw_text=body_clean or plain,
                    organizer=organizer,
                    location_display=loc_display,
                    date_display=date_display,
                ),
                "raw_description": (body_clean or plain)[:4000],
                "highlights": build_highlights(mode=mode, deadline_date=deadline_date, is_paid=False),
                "organizer": organizer,
                "venue": loc_raw if not is_online else "",
                "city": city,
                "state": state,
                "country": country,
                "location_display": loc_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "",
                "is_paid": False,
                "registrations_count": None,
                "themes": ["Open Source", "FOSS", "Community"],
                "eligibility": ["Open to all"],
                "url": url,
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 18. Hack Club Hackathons (JSON API w/ Exact Coordinates)
# ---------------------------------------------------------------------------
def collect_hackclub(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    items = c._http_get_json("https://hackathons.hackclub.com/api/events/upcoming", timeout=12.0)
    if not isinstance(items, list):
        return []

    events: list[dict[str, Any]] = []
    for it in items:
        title = (it.get("name") or "").strip()
        url = (it.get("website") or "").strip()
        if not title or not url:
            continue
        start_date = c._parse_iso_date(it.get("start"))
        end_date = c._parse_iso_date(it.get("end")) or start_date
        start_date, end_date, deadline_date = c._sanitize_dates(start_date, end_date, start_date)
        if c._is_expired(start_date, end_date, deadline_date):
            continue

        if it.get("hybrid"):
            mode = "hybrid"
        elif it.get("virtual"):
            mode = "online"
        else:
            mode = "offline"

        city = canonicalize_city(it.get("city") or "")
        state = (it.get("state") or "").strip()
        country = canonicalize_country(it.get("country") or it.get("countryCode") or "", state=state, city=city)
        loc_display = c._safe_location_display("", city, state, country, mode)
        date_display = c._format_date_range(start_date, end_date)

        lat = it.get("latitude")
        lng = it.get("longitude")
        if mode != "online" and lat is not None and lng is not None:
            lat, lng, prec = float(lat), float(lng), "venue"
        else:
            lat, lng, prec = resolve_event_coordinates(
                city=city, state=state, country=country, mode=mode, conn=conn, budget=geocode_budget
            )

        desc = (
            f"{title} is a student-led {'online' if mode == 'online' else 'in-person'} hackathon "
            f"listed on Hack Club{f' in {loc_display}' if loc_display and mode != 'online' else ''}. "
            f"Free and welcoming for student builders."
        )
        events.append(
            {
                "external_key": f"hackclub:{it.get('id') or c._make_fingerprint(title, city)}",
                "fingerprint": c._make_fingerprint(title, city or "online"),
                "source": "hackclub",
                "title": title,
                "category": "hackathon",
                "mode": mode,
                "summary": build_summary(
                    title=title,
                    category="hackathon",
                    mode=mode,
                    raw_text=desc,
                    location_display=loc_display,
                    date_display=date_display,
                ),
                "raw_description": desc,
                "highlights": build_highlights(mode=mode, deadline_date=deadline_date, is_paid=False),
                "organizer": "Hack Club",
                "venue": "",
                "city": city,
                "state": state,
                "country": country,
                "location_display": loc_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "",
                "is_paid": False,
                "registrations_count": None,
                "themes": ["Student Hackathon", "Open Source"] + (["MLH"] if it.get("mlhAssociated") else []),
                "eligibility": ["Students", "High School / College"],
                "url": url,
                "image_url": (it.get("banner") or it.get("logo") or "").strip(),
            }
        )
    return events


# ---------------------------------------------------------------------------
# 19. CodeChef (Upcoming Rated Contests JSON API)
# ---------------------------------------------------------------------------
def collect_codechef(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    url = "https://www.codechef.com/api/list/contests/all?sort_by=START&sorting_order=asc&offset=0&mode=all"
    data = c._http_get_json(url, timeout=12.0)
    raw_list = list(data.get("present_contests") or []) + list(data.get("future_contests") or [])
    events: list[dict[str, Any]] = []
    for it in raw_list:
        code = (it.get("contest_code") or "").strip()
        title = (it.get("contest_name") or code).strip()
        if not code or not title:
            continue
        start_date = c._parse_iso_date(it.get("contest_start_date_iso"))
        end_date = c._parse_iso_date(it.get("contest_end_date_iso")) or start_date
        start_date, end_date, deadline_date = c._sanitize_dates(start_date, end_date, start_date)
        if c._is_expired(start_date, end_date, deadline_date):
            continue
        dur_min = int(it.get("contest_duration") or 0)
        date_display = c._format_date_range(start_date, end_date)
        desc = f"{title} ({code}) is an online competitive programming contest on CodeChef" + (
            f" lasting {dur_min} minutes." if dur_min > 0 else "."
        )
        events.append(
            {
                "external_key": f"codechef:{code}",
                "fingerprint": c._make_fingerprint(title, "online"),
                "source": "codechef",
                "title": title,
                "category": "competition",
                "mode": "online",
                "summary": desc,
                "raw_description": desc,
                "highlights": build_highlights(mode="online", deadline_date=deadline_date, is_paid=False),
                "organizer": "CodeChef",
                "venue": "",
                "city": "",
                "state": "",
                "country": "",
                "location_display": "Online",
                "latitude": None,
                "longitude": None,
                "geo_precision": "online",
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": deadline_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "Individual",
                "is_paid": False,
                "registrations_count": int(it.get("distinct_users") or 0) or None,
                "themes": ["Competitive Programming", "DSA", "Algorithms"],
                "eligibility": ["Open to all"],
                "url": f"https://www.codechef.com/{code}",
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 20. LeetCode (Upcoming Weekly & Biweekly Contests GraphQL)
# ---------------------------------------------------------------------------
def collect_leetcode(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    url = "https://leetcode.com/graphql?query={allContests{title,titleSlug,startTime,duration}}"
    data = c._http_get_json(url, timeout=12.0)
    all_c = (data.get("data") or {}).get("allContests") or []
    now_ts = time.time()
    events: list[dict[str, Any]] = []
    for it in all_c:
        start_ts = it.get("startTime") or 0
        if start_ts <= now_ts:
            continue
        title = (it.get("title") or "").strip()
        slug = (it.get("titleSlug") or "").strip()
        if not title or not slug:
            continue
        start_dt = datetime.fromtimestamp(start_ts, tz=timezone.utc)
        start_date = start_dt.date().isoformat()
        dur_min = int((it.get("duration") or 0) // 60)
        date_display = c._format_date_range(start_date, start_date)
        desc = f"{title} is a {dur_min}-minute global online algorithmic coding contest hosted by LeetCode."
        events.append(
            {
                "external_key": f"leetcode:{slug}",
                "fingerprint": c._make_fingerprint(title, "online"),
                "source": "leetcode",
                "title": title,
                "category": "competition",
                "mode": "online",
                "summary": desc,
                "raw_description": desc,
                "highlights": build_highlights(mode="online", deadline_date=start_date, is_paid=False),
                "organizer": "LeetCode",
                "venue": "",
                "city": "",
                "state": "",
                "country": "",
                "location_display": "Online",
                "latitude": None,
                "longitude": None,
                "geo_precision": "online",
                "start_date": start_date,
                "end_date": start_date,
                "deadline_date": start_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "Individual",
                "is_paid": False,
                "registrations_count": None,
                "themes": ["Competitive Programming", "DSA", "Algorithms"],
                "eligibility": ["Open to all"],
                "url": f"https://leetcode.com/contest/{slug}/",
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 21. AtCoder (Upcoming Contests HTML Table)
# ---------------------------------------------------------------------------
def collect_atcoder(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    html_text = c._http_get_text("https://atcoder.jp/contests/", timeout=12.0)
    m = re.search(r'id="contest-table-upcoming".*?<tbody>(.*?)</tbody>', html_text, re.S)
    if not m:
        return []
    rows = re.findall(r"<tr>(.*?)</tr>", m.group(1), re.S)
    events: list[dict[str, Any]] = []
    for row in rows:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(tds) < 3:
            continue
        link_m = re.search(r'href="(/contests/[^"]+)"[^>]*>(.*?)</a>', tds[1], re.S)
        if not link_m:
            continue
        rel_url, raw_title = link_m.group(1), strip_html(link_m.group(2))
        time_m = re.search(r"(\d{4}-\d{2}-\d{2})", tds[0])
        start_date = time_m.group(1) if time_m else None
        if c._is_expired(start_date, start_date, start_date):
            continue
        duration = strip_html(tds[2]).strip()
        date_display = c._format_date_range(start_date, start_date)
        slug = rel_url.rstrip("/").split("/")[-1]
        desc = f"{raw_title} is an upcoming online competitive programming contest on AtCoder" + (
            f" ({duration} duration)." if duration else "."
        )
        events.append(
            {
                "external_key": f"atcoder:{slug}",
                "fingerprint": c._make_fingerprint(raw_title, "online"),
                "source": "atcoder",
                "title": raw_title,
                "category": "competition",
                "mode": "online",
                "summary": desc,
                "raw_description": desc,
                "highlights": build_highlights(mode="online", deadline_date=start_date, is_paid=False),
                "organizer": "AtCoder",
                "venue": "",
                "city": "",
                "state": "",
                "country": "",
                "location_display": "Online",
                "latitude": None,
                "longitude": None,
                "geo_precision": "online",
                "start_date": start_date,
                "end_date": start_date,
                "deadline_date": start_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "Individual",
                "is_paid": False,
                "registrations_count": None,
                "themes": ["Competitive Programming", "Algorithms"],
                "eligibility": ["Open to all"],
                "url": f"https://atcoder.jp{rel_url}",
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 22. Meetup (India Tech Hubs via schema.org/Event JSON-LD)
# ---------------------------------------------------------------------------
def _fetch_meetup_hub(hub: tuple[str, str, str]) -> tuple[str, str, list[dict[str, Any]]]:
    from . import collector as c

    loc_slug, city_name, state_name = hub
    url = f"https://www.meetup.com/find/?location={loc_slug}&source=EVENTS&categoryId=546"
    try:
        html_text = c._http_get_text(url, timeout=12.0)
        return city_name, state_name, parse_jsonld_events(html_text)
    except Exception:
        return city_name, state_name, []


def collect_meetup(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    from . import collector as c

    events: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_fetch_meetup_hub, _MEETUP_HUBS))

    for city_name, state_name, ev_list in results:
        for ev in ev_list:
            title = (ev.get("name") or "").strip()
            url = (ev.get("url") or "").strip()
            if not title or not url or url in seen_urls:
                continue
            seen_urls.add(url)

            start_date = c._parse_iso_date(ev.get("startDate"))
            end_date = c._parse_iso_date(ev.get("endDate")) or start_date
            start_date, end_date, deadline_date = c._sanitize_dates(start_date, end_date, start_date)
            if c._is_expired(start_date, end_date, deadline_date):
                continue

            att_mode = str(ev.get("eventAttendanceMode") or "").lower()
            loc = ev.get("location") if isinstance(ev.get("location"), dict) else {}
            venue = ""
            city = city_name
            state = state_name
            if "online" in att_mode and "mixed" not in att_mode:
                mode = "online"
            elif "mixed" in att_mode:
                mode = "hybrid"
            else:
                mode = "offline"

            if mode != "online" and loc:
                venue = str(loc.get("name") or "").strip()
                addr = loc.get("address") if isinstance(loc.get("address"), dict) else {}
                if addr.get("addressLocality"):
                    city = canonicalize_city(str(addr["addressLocality"]))
                if addr.get("addressRegion"):
                    state = str(addr["addressRegion"]).strip()

            country = "India" if mode != "online" else ""
            loc_display = c._safe_location_display(venue, city, state, country, mode)
            date_display = c._format_date_range(start_date, end_date)
            raw_desc = strip_html(str(ev.get("description") or ""))
            org = ev.get("organizer")
            organizer = str(org.get("name") or "").strip() if isinstance(org, dict) else "Meetup"

            lat, lng, prec = resolve_event_coordinates(
                venue=venue,
                city=city,
                state=state,
                country=country,
                raw_location=f"{venue}, {city}, {state}, India" if venue else f"{city}, India",
                mode=mode,
                conn=conn,
                allow_remote=geocode_budget[0] > 0,
                budget=geocode_budget,
                organizer=organizer,
            )
            category = c.classify_category(title, default="meetup", desc=raw_desc[:350])
            is_paid, fee_note = c._reconcile_fee_and_text(raw_desc, None)
            slug = re.sub(r"[^a-z0-9]+", "-", urllib.parse.urlsplit(url).path.lower()).strip("-")[:80]
            events.append(
                {
                    "external_key": f"meetup:{slug}",
                    "fingerprint": c._make_fingerprint(title, city if mode != "online" else "online"),
                    "source": "meetup",
                    "title": title,
                    "category": category,
                    "mode": mode,
                    "summary": build_summary(
                        title=title,
                        category=category,
                        mode=mode,
                        raw_text=raw_desc,
                        organizer=organizer,
                        location_display=loc_display,
                        date_display=date_display,
                    ),
                    "raw_description": raw_desc[:4000],
                    "highlights": build_highlights(
                        mode=mode,
                        deadline_date=deadline_date,
                        is_paid=is_paid,
                        fee_note=fee_note,
                    ),
                    "organizer": organizer,
                    "venue": venue,
                    "city": city if mode != "online" else "",
                    "state": state if mode != "online" else "",
                    "country": country,
                    "location_display": loc_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": end_date,
                    "deadline_date": deadline_date,
                    "date_display": date_display,
                    "prize_text": "",
                    "team_size": "",
                    "is_paid": is_paid,
                    "registrations_count": None,
                    "themes": ["Tech Meetup", "Community"],
                    "eligibility": ["Open to all"],
                    "url": url,
                    "image_url": str(ev.get("image") or "").strip(),
                }
            )
    return events


EXTRA_COLLECTORS = [
    ("knowafest", collect_knowafest),
    ("easychair", collect_easychair),
    ("ccfddl", collect_ccfddl),
    ("ctftime", collect_ctftime),
    ("fossunited", collect_fossunited),
    ("hackclub", collect_hackclub),
    ("codechef", collect_codechef),
    ("leetcode", collect_leetcode),
    ("atcoder", collect_atcoder),
    ("meetup", collect_meetup),
]
