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
import os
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
    from .geo import canonicalize_city

    t = re.sub(r"[^a-z0-9]+", "", (title or "").lower())
    c_norm = canonicalize_city(city or "online") if city else "online"
    c = re.sub(r"[^a-z0-9]+", "", c_norm.lower())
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
        # Preserve the event's own local calendar date when an explicit timezone offset
        # (e.g. +05:30 IST) is supplied, instead of shifting midnight events back 1 day in UTC.
        return dt.date().isoformat()
    except Exception:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
        return m.group(1) if m else None


def _sanitize_dates(
    start_date: str | None,
    end_date: str | None,
    deadline_date: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Ensure date ordering is internally consistent (never start > end or deadline > end)."""
    s = start_date[:10] if start_date else None
    e = end_date[:10] if end_date else None
    d = deadline_date[:10] if deadline_date else None
    if s and e and s > e:
        s, e = e, s
    if d and e and d > e:
        d = e
    return s, e, d


_PAID_FEE_AMOUNT_RE = re.compile(
    r"(?:registration|entry|participation|ticket|event)?\s*fees?\s*(?:is|of|:|-|–|\n|\r)+\s*"
    r"(?:[^\n₹$]{0,55}?)?"
    r"((?:₹|rs\.?|inr|\$|usd|eur|€|£)\s*[\d,]+(?:\.\d+)?(?:\s*/-|\s*per\s+(?:team|head|person|member|student|participant))?)",
    re.I,
)
_PAID_MUST_PAY_RE = re.compile(
    r"\b(?:must\s+pay\s+(?:the\s+)?(?:applicable\s+)?registration\s+fee|"
    r"registration\s+fee\s+is\s+applicable|"
    r"paid\s+(?:registration|entry|event|ticket)|"
    r"non[- ]refundable\s+(?:registration\s+)?fee)\b",
    re.I,
)
_EXPLICIT_FREE_RE = re.compile(
    r"\b(?:no\s+registration\s+fee|zero\s+registration\s+fee|zero\s+registration\s+fees|"
    r"free\s+registration|registration\s+(?:is\s+)?free|"
    r"(?:registration|entry|participation)\s+fee\s*[:\-–]\s*(?:free|nil|none|0\b|₹\s*0\b|rs\.?\s*0\b|inr\s*0\b)|"
    r"free\s+of\s+cost|no\s+entry\s+fee|free\s+entry|cost\s*[:\-–]\s*free)\b",
    re.I,
)


def _reconcile_fee_and_text(raw_text: str | None, api_is_paid: bool | None) -> tuple[bool | None, str]:
    """Cross-check API fee metadata against the event description to catch misleading 'Free' flags.

    Returns (is_paid, fee_note) where fee_note is a short verified string (e.g. '₹149–₹199',
    '₹200 per team', or '') used for display when is_paid is True.
    """
    text = raw_text or ""
    if not text:
        return api_is_paid, ""

    # Detect explicit paid fee amounts inside a registration/entry/ticket fee section
    amounts: list[str] = []
    for m in _PAID_FEE_AMOUNT_RE.finditer(text):
        snippet = m.group(0)
        amt = re.sub(r"\s+", " ", m.group(1)).strip()
        # Reject zero amounts and prize/stipend/internship contexts
        if re.search(r"^(?:₹|rs\.?|inr|\$|usd|eur|€|£)\s*0(?:\.0+)?(?:\b|/-)", amt, re.I):
            continue
        ctx_start = max(0, m.start() - 20)
        ctx_end = min(len(text), m.end() + 40)
        ctx = text[ctx_start:ctx_end]
        if re.search(r"\b(?:prize\s*pool|cash\s+prize|stipend|grant|refund(?:ed|able)?|waived|free\s+internship)\b", snippet, re.I):
            # Still allow if there is a separate "registration fee" header right before the amount
            if not re.search(r"registration\s+fee|entry\s+fee|ticket\s+price", snippet, re.I):
                continue
        if re.search(r"\b(?:free|nil|none|waived)\b", snippet[:45], re.I) and not re.search(r"(?:registration|entry|ticket)\s+fee", snippet, re.I):
            continue
        if re.search(r"\b(?:prize|award)\b", ctx, re.I) and not re.search(r"(?:fee|entry|ticket|per\s+team|per\s+head|per\s+person|student)", snippet, re.I):
            continue
        # Normalize ₹ spacing cleanly
        amt = re.sub(r"^(?:Rs\.?|INR)\s*", "₹", amt, flags=re.I)
        amt = re.sub(r"₹\s+", "₹", amt)
        if amt not in amounts:
            amounts.append(amt)

    # Also catch tiered student/other-college lines directly beneath "Registration fee" heading
    tier_block = re.search(r"(?:registration|entry|participation)\s+fee[s]?\s*[:\-–]?\s*\n(.{0,220})", text, re.I | re.S)
    if tier_block:
        seg = tier_block.group(1)
        # Stop at next unrelated heading like "Prize", "Register", "Contact"
        seg = re.split(r"\n\s*(?:prize|register|contact|rules|schedule|about|note\s*:)\b", seg, flags=re.I)[0]
        for am in re.finditer(r"(?:₹|rs\.?|inr|\$)\s*[1-9][\d,]*(?:\.\d+)?(?:\s*per\s+(?:team|head|person|member|student|participant))?", seg, re.I):
            val = re.sub(r"^(?:Rs\.?|INR)\s*", "₹", am.group(0), flags=re.I)
            val = re.sub(r"₹\s+", "₹", re.sub(r"\s+", " ", val)).strip()
            if val not in amounts:
                amounts.append(val)

    # Also catch standalone "Fee: ₹2,500 per team"
    for m in re.finditer(r"\bfee\s*[:\-–]\s*((?:₹|rs\.?|inr|\$)\s*[1-9][\d,]*(?:\s*per\s+(?:team|head|person|member|student|participant))?)", text, re.I):
        val = re.sub(r"^(?:Rs\.?|INR)\s*", "₹", m.group(1), flags=re.I)
        val = re.sub(r"₹\s+", "₹", re.sub(r"\s+", " ", val)).strip()
        if val not in amounts:
            amounts.append(val)

    if amounts:
        if len(amounts) == 1:
            return True, amounts[0]
        # Clean concise range for tiered fees (e.g. "₹149–₹199")
        return True, f"{amounts[0]}–{amounts[1]}"

    if _PAID_MUST_PAY_RE.search(text):
        return True, "See official page"

    if _EXPLICIT_FREE_RE.search(text):
        return False, ""

    return api_is_paid, ""


_TEXT_PRIZE_RE = re.compile(
    r"(?:prize[ \t]*(?:pool|money|worth)|cash[ \t]+prizes?|total[ \t]+prize[ \t]+pool)[ \t]*"
    r"(?:of|is|:|-|–|worth|up[ \t]+to)?[ \t]*"
    r"((?:₹|rs\.?|inr|\$|usd|eur|€|£)[ \t]*[\d,]+(?:\.\d+)?(?:[ \t]*(?:k|l|lakh|lakhs|cr|crore|m|million)\b)?)",
    re.I,
)


def _extract_prize_from_text(raw_text: str | None) -> str:
    """Fallback prize pool extractor when an event API omits structured prize metadata."""
    if not raw_text:
        return ""
    m = _TEXT_PRIZE_RE.search(raw_text)
    if not m:
        return ""
    val = re.sub(r"\s+", " ", m.group(1)).strip()
    val = re.sub(r"^(?:Rs\.?|INR)\s*", "₹", val, flags=re.I)
    val = re.sub(r"₹\s+", "₹", val)
    val = re.sub(r"\s+L$", " L", val)
    return val


def _reconcile_mode(mode: str, raw_text: str | None) -> str:
    """Fix obvious API mode contradictions against explicit Mode/Venue statements in the description."""
    text = raw_text or ""
    if not text:
        return mode

    has_offline_final = bool(
        re.search(r"\b(?:offline\s+final|in[- ]person\s+final|on[- ]?campus\s+final|final\s+round.*(?:offline|in[- ]person))\b", text, re.I)
    )
    if mode == "online":
        if has_offline_final:
            return "hybrid"
        if re.search(r"\bmode\s*[:\-–]\s*offline\b", text, re.I) and not re.search(r"\bmode\s*[:\-–]\s*online\b", text, re.I):
            return "offline"
        if re.search(r"\bmode\s*[:\-–]\s*hybrid\b", text, re.I):
            return "hybrid"
        if re.search(r"\bvenue\s*[:\-–]\s*[A-Za-z0-9][^\n]{5,}", text, re.I) and not re.search(
            r"\b(?:mode\s*[:\-–]\s*(?:online|virtual)|venue\s*[:\-–]\s*(?:online|virtual|zoom|google\s+meet|discord|unstop))",
            text,
            re.I,
        ):
            # Physical venue stated on an "online" listing -> hybrid if it mentions online round, else offline
            if re.search(r"\b(?:online\s+round|online\s+submission|online\s+prelim|online\s+quiz|virtual\s+round)\b", text, re.I):
                return "hybrid"
            return "offline"
    elif mode == "offline":
        if re.search(r"\bmode\s*[:\-–]\s*online\b", text, re.I) and not has_offline_final and not re.search(r"\bmode\s*[:\-–]\s*offline\b", text, re.I):
            return "online"
    return mode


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


_CAT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "paper_presentation",
        re.compile(
            r"\b(?:paper\s+presentation|poster\s+presentation|call\s+for\s+papers?|cfp|"
            r"research\s+paper|5[- ]minute\s+presentation|oral\s+presentation|manuscript|"
            r"technical\s+paper|symposium)\b",
            re.I,
        ),
    ),
    (
        "ctf",
        re.compile(
            r"\b(?:ctf|capture\s+the\s+flag|jeopardy[- ]style|attack[- ]defense|"
            r"cyber(?:security)?\s+challenge|hack\s*the\s*box)\b",
            re.I,
        ),
    ),
    (
        "fellowship",
        re.compile(
            r"\b(?:fellowship|scholarship|bursary|research\s+internship|"
            r"stipend\s+program|grants?\s+program|grants?\b)\b",
            re.I,
        ),
    ),
    (
        "ideathon",
        re.compile(
            r"\b(?:ideathon|idea[- ]thon|pitchathon|pitch\s+fest|innovation\s+pitch|"
            r"b[- ]plan|business\s+plan)\b",
            re.I,
        ),
    ),
    (
        "case_challenge",
        re.compile(
            r"\b(?:case\s+(?:study|challenge|competition|comp)|product\s+(?:management\s+)?challenge|"
            r"strategy\s+challenge|consulting\s+challenge|marketing\s+challenge|"
            r"fin[- ]?tech\s+challenge|business\s+case)\b",
            re.I,
        ),
    ),
    (
        "hackathon",
        re.compile(
            r"\b(?:hackathon|hackfest|hackforge|buildathon|datathon|codeathon|"
            r"makethon|game\s+jam|hack[- ][a-z0-9]+)\b",
            re.I,
        ),
    ),
    (
        "meetup",
        re.compile(
            r"\b(?:meetup|meet[- ]up|community\s+night|demo\s+day|fireside(?:\s+chat)?|"
            r"mixer|networking\s+(?:night|event|session|social)|founder\s+social|"
            r"lightning\s+talks?|dev\s+hangout|office\s+hours|coffee\s+chat|"
            r"builders?\s+(?:club|night|session|gathering))\b",
            re.I,
        ),
    ),
    (
        "workshop",
        re.compile(
            r"\b(?:workshop|webinar|bootcamp|seminar|hands[- ]on|masterclass|"
            r"training|codelab|study\s+jam)\b",
            re.I,
        ),
    ),
    (
        "conference",
        re.compile(
            r"\b(?:conference|summit|conclave|congress|devfest|kubecon|pycon|"
            r"jsconf|droidcon|tech\s+fair)\b",
            re.I,
        ),
    ),
]

_CAT_DESC_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("paper_presentation", re.compile(r"\b(?:paper\s+presentation|call\s+for\s+papers?|submit\s+your\s+paper)\b", re.I)),
    ("ctf", re.compile(r"\b(?:capture\s+the\s+flag|\bctf\b)\b", re.I)),
    ("fellowship", re.compile(r"\b(?:fellowship|scholarship)\b", re.I)),
    ("ideathon", re.compile(r"\bideathon\b", re.I)),
    ("case_challenge", re.compile(r"\bcase\s+study\s+(?:competition|challenge)\b", re.I)),
    ("hackathon", re.compile(r"\bhackathon\b", re.I)),
]


def classify_category(title: str, default: str = "competition", desc: str = "", raw_type: str = "") -> str:
    """Classify an event into one of our 10 canonical discovery categories."""
    t = f"{title} {raw_type}"
    d = (desc or "")[:500]

    for cat, pat in _CAT_PATTERNS:
        if pat.search(t):
            return cat

    for cat, pat in _CAT_DESC_PATTERNS:
        if pat.search(d):
            return cat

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
                cleaned_lbl = strip_html(name.strip())
                if cleaned_lbl.lower() not in ("winner", "winners", "1st", "first", "tba", "tbd", "none", "n/a", "nil"):
                    labels.append(cleaned_lbl)
        if total_cash > 0:
            if total_cash >= 1000:
                return f"{currency}{int(total_cash):,}"
            return f"{currency}{int(total_cash)}"
        if labels:
            # If the label itself contains a clear currency amount, show it concisely
            amt_m = re.search(r"(?:₹|rs\.?|inr|\$)\s*[\d,]+(?:\.\d+)?(?:[ \t]*(?:k|l|lakh|lakhs|cr|crore|m|million)\b)?", labels[0], re.I)
            if amt_m:
                return re.sub(r"^(?:Rs\.?|INR)\s*", "₹", amt_m.group(0), flags=re.I).replace("₹ ", "₹")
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
        ("hackathons", None, "hackathon", 50, 8),
        ("workshops", None, "workshop", 50, 6),
        ("conferences", None, "conference", 50, 4),
        ("all", "paper presentation", "paper_presentation", 30, 3),
        ("all", "poster presentation", "paper_presentation", 30, 2),
        ("all", "research paper", "paper_presentation", 30, 3),
        ("all", "symposium", "paper_presentation", 30, 3),
        ("all", "ideathon", "ideathon", 30, 4),
        ("competitions", "coding", "competition", 50, 4),
        ("competitions", "robotics", "competition", 30, 3),
        ("scholarships", None, "fellowship", 40, 3),
        ("all", "fellowship", "fellowship", 30, 2),
        ("all", "grant", "fellowship", 30, 1),
        ("all", "ctf", "ctf", 30, 2),
        ("all", "capture the flag", "ctf", 30, 1),
        ("all", "cybersecurity", "ctf", 30, 2),
        ("competitions", "case study", "case_challenge", 40, 3),
        ("competitions", "product management", "case_challenge", 30, 2),
        ("competitions", "data science", "competition", 30, 2),
        ("competitions", "ai", "competition", 30, 2),
        ("competitions", "design", "competition", 30, 2),
        ("all", "meetup", "meetup", 30, 1),
    ]
    seen_ids: set[int] = set()
    events: list[dict[str, Any]] = []

    for opp_type, search_term, default_cat, per_page, max_pages in queries:
        items: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            params: dict[str, Any] = {
                "opportunity": opp_type,
                "per_page": per_page,
                "page": page,
                "oppstatus": "open",
            }
            if search_term:
                params["searchTerm"] = search_term
            url = "https://unstop.com/api/public/opportunity/search-result?" + urllib.parse.urlencode(params)
            try:
                payload = _http_get_json(url, timeout=14.0)
                data_obj = (payload or {}).get("data") or {}
                page_items = data_obj.get("data") or []
            except Exception as exc:
                logger.warning("Unstop query %s/%s page %d failed: %s", opp_type, search_term, page, exc)
                break
            if not page_items:
                break
            items.extend(page_items)
            last_page = data_obj.get("last_page")
            if last_page and page >= int(last_page):
                break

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
            mode = _reconcile_mode(mode, clean_desc)

            # Filter out obvious non-technical listings (study-abroad fairs, cultural shows, etc.)
            title_low = title.lower()
            if re.search(
                r"\b(?:master'?s\s+fair|study\s+abroad|fashion\s+show|dance\s+competition|"
                r"singing\s+competition|poetry|mun|model\s+united\s+nations)\b",
                title_low,
            ):
                continue
            if default_cat not in ("case_challenge", "fellowship") and re.search(
                r"\b(?:the\s+best\s+manager|equity\s+research|research\s+quiz)\b",
                title_low,
            ):
                continue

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

            org_obj = item.get("organisation") or {}
            organizer = strip_html(org_obj.get("name") or "") if isinstance(org_obj, dict) else ""

            regn = item.get("regnRequirements") or {}
            start_date = _parse_iso_date(item.get("start_date"))
            end_date = _parse_iso_date(item.get("end_date"))
            deadline_date = _parse_iso_date(regn.get("end_regn_dt") if isinstance(regn, dict) else None) or end_date
            start_date, end_date, deadline_date = _sanitize_dates(start_date, end_date, deadline_date)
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
                        "design",
                        "ui/ux",
                        "ux",
                        "case",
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
                    organizer=organizer,
                )
                if not city and not venue and prec == "city":
                    prec = "country"
                if allow_remote and prec == "city" and city:
                    # Only decrement roughly for non-dictionary hits handled inside cache
                    pass

            location_display = _safe_location_display(venue, city, state, country, mode)
            prize_text = _format_inr_or_prize(item.get("prizes")) or _extract_prize_from_text(clean_desc)
            api_is_paid = None
            if item.get("isPaid") is not None:
                api_is_paid = bool(item.get("isPaid"))
            is_paid, fee_note = _reconcile_fee_and_text(clean_desc, api_is_paid)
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
                fee_note=fee_note,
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
        for page in range(5):
            try:
                payload = _http_post_json(
                    "https://api.devfolio.co/api/search/hackathons",
                    {"type": bucket, "from": page * 40, "size": 40},
                    timeout=14.0,
                )
                hits = ((payload or {}).get("hits") or {}).get("hits") or []
            except Exception as exc:
                logger.warning("Devfolio bucket %s page %d failed: %s", bucket, page, exc)
                break
            if not hits:
                break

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

                prize_text = _format_inr_or_prize(s.get("prizes")) or _extract_prize_from_text(raw_text)
                mode = _reconcile_mode(mode, raw_text)
                is_paid, fee_note = _reconcile_fee_and_text(raw_text, None)
                start_date, end_date, _ = _sanitize_dates(start_date, end_date, None)
                reg_count = s.get("participants_count")
                try:
                    reg_count = int(reg_count) if reg_count is not None else None
                except (ValueError, TypeError):
                    reg_count = None

                organizer = strip_html(s.get("hosted_by") or "").strip()
                if not organizer and isinstance(s.get("sponsor_tiers"), list):
                    for tier in s["sponsor_tiers"]:
                        sponsors = (tier or {}).get("sponsors") or []
                        if sponsors and isinstance(sponsors[0], dict) and sponsors[0].get("name"):
                            organizer = f"Partner: {strip_html(sponsors[0]['name'])}"
                            break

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
                        organizer=organizer,
                    )

                location_display = _safe_location_display(venue, city, state, country, mode)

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
                    is_paid=is_paid,
                    fee_note=fee_note,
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
                        "is_paid": is_paid,
                        "registrations_count": reg_count,
                        "themes": themes[:6],
                        "url": f"https://{slug}.devfolio.co",
                        "image_url": cover,
                    }
                )
            if len(hits) < 40:
                break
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
    query_specs = [
        ("https://devpost.com/api/hackathons?search=India&open_state[]=open&per_page=40", 3),
        ("https://devpost.com/api/hackathons?challenge_type[]=in-person&open_state[]=open&per_page=40", 8),
        ("https://devpost.com/api/hackathons?challenge_type[]=online&open_state[]=open&order_by=recently-added&per_page=40", 8),
        ("https://devpost.com/api/hackathons?themes[]=Machine+Learning%2FAI&open_state[]=open&per_page=40", 3),
        ("https://devpost.com/api/hackathons?themes[]=Cybersecurity&open_state[]=open&per_page=40", 3),
        ("https://devpost.com/api/hackathons?themes[]=Beginner+Friendly&open_state[]=open&per_page=40", 3),
        ("https://devpost.com/api/hackathons?themes[]=Blockchain&open_state[]=open&per_page=40", 2),
        ("https://devpost.com/api/hackathons?themes[]=Health&open_state[]=open&per_page=40", 2),
        ("https://devpost.com/api/hackathons?themes[]=Education&open_state[]=open&per_page=40", 2),
        ("https://devpost.com/api/hackathons?themes[]=IoT&open_state[]=open&per_page=40", 2),
        ("https://devpost.com/api/hackathons?themes[]=Design&open_state[]=open&per_page=40", 2),
    ]
    seen_ids: set[int] = set()
    events: list[dict[str, Any]] = []

    for base_url, max_pages in query_specs:
        items: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            url = f"{base_url}&page={page}"
            try:
                payload = _http_get_json(url, timeout=14.0)
                page_items = (payload or {}).get("hackathons") or []
            except Exception as exc:
                logger.warning("Devpost query failed (%s): %s", url, exc)
                break
            if not page_items:
                break
            items.extend(page_items)
            open_cnt = sum(1 for it in page_items if str(it.get("open_state") or "open").lower() == "open")
            if open_cnt * 2 < len(page_items):
                break

        for item in items:
            if str(item.get("open_state") or "open").lower() not in ("open", "upcoming"):
                continue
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
                    venue=disp_loc,
                    raw_location=disp_loc,
                    mode=mode,
                    conn=conn,
                    allow_remote=geocode_budget[0] > 0,
                    budget=geocode_budget,
                    organizer=organizer,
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
        "software engineering",
        "natural language processing",
        "computer vision",
        "cloud computing",
        "blockchain",
        "human computer interaction",
        "bioinformatics",
        "networking",
        "distributed systems",
        "information security",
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

        for item in root.findall(".//item")[:30]:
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

    # Prioritize India CFPs first, then fetch detail pages concurrently (max 8 workers) for up to 140 CFPs
    candidates.sort(key=lambda c: (0 if c["is_india"] else 1))
    non_expired_cands = [c for c in candidates[:140] if not _is_expired(c["start_date"], c["end_date"], None)]
    details_by_guid: dict[str, dict[str, str]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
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

        c_start, c_end, deadline_date = _sanitize_dates(c["start_date"], c["end_date"], deadline_date)
        c["start_date"] = c_start
        c["end_date"] = c_end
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
    years = ["2026", "2027", "2028"]
    topics = [
        "general", "data", "python", "javascript", "typescript", "devops",
        "security", "android", "ios", "java", "kotlin", "rust", "golang",
        "ruby", "php", "elixir", "cpp", "graphql", "networking", "ux",
        "leadership", "tech-comm", "accessibility", "api", "dotnet", "iot",
        "opensource", "product", "sre", "testing",
    ]
    seen_urls: set[str] = set()
    events: list[dict[str, Any]] = []

    for year in years:
        for topic in topics:
            url = f"https://raw.githubusercontent.com/tech-conferences/conference-data/main/conferences/{year}/{topic}.json"
            try:
                items = _http_get_json(url, timeout=10.0)
                if not isinstance(items, list):
                    continue
            except Exception as exc:
                # 404 is expected for topics/years not yet populated
                logger.debug("confs.tech/%s/%s skipped: %s", year, topic, exc)
                continue

            # Collect India conferences first, then all remaining upcoming global conferences
            india_items = [x for x in items if (x.get("country") or "").lower() == "india"]
            other_items = [x for x in items if (x.get("country") or "").lower() != "india"]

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
                topic_label = topic.upper() if topic in ("ux", "ios", "php", "cpp") else topic.title()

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
# 6. MAJOR LEAGUE HACKING (MLH 2027)
# ---------------------------------------------------------------------------
def collect_mlh(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    urls = [
        "https://mlh.io/seasons/2027/events",
        "https://mlh.io/seasons/2026/events",
    ]
    items: list[dict[str, Any]] = []
    for url in urls:
        try:
            raw_html = _http_get_text(url, timeout=14.0)
        except Exception as exc:
            logger.warning("MLH %s failed: %s", url, exc)
            continue
        m = re.search(r'<script[^>]*data-page="app"[^>]*>(.*?)</script>', raw_html, re.DOTALL)
        if not m:
            continue
        try:
            dp = json.loads(m.group(1))
        except Exception:
            continue
        items.extend((dp.get("props") or {}).get("upcomingEvents") or [])

    events: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in items:
        eid = str(item.get("id") or item.get("slug") or "")
        if not eid or eid in seen:
            continue
        seen.add(eid)

        title = strip_html(item.get("name") or "").strip()
        if not title:
            continue
        start_date = _parse_iso_date(item.get("startsAt"))
        end_date = _parse_iso_date(item.get("endsAt"))
        if _is_expired(start_date, end_date, None):
            continue

        fmt = (item.get("formatType") or item.get("formatLabel") or "").lower()
        if "digital" in fmt or "online" in fmt or "virtual" in fmt:
            mode = "online"
        elif "hybrid" in fmt:
            mode = "hybrid"
        else:
            mode = "offline"

        loc_raw = strip_html(item.get("location") or "").strip()
        raw_venue = item.get("venueAddress")
        parts = [p.strip() for p in loc_raw.split(",") if p.strip()]
        city = parts[0] if parts else ""
        state = parts[1] if len(parts) >= 2 else ""
        country = parts[-1] if len(parts) >= 3 else ""
        if isinstance(raw_venue, dict):
            v_city = strip_html(str(raw_venue.get("city") or "")).strip()
            v_state = strip_html(str(raw_venue.get("state") or "")).strip()
            v_country = strip_html(str(raw_venue.get("country") or "")).strip()
            city = city or v_city
            state = state or v_state
            country = country or v_country
            venue_bits = [b for b in (v_city, v_state, v_country) if b]
            venue = ", ".join(venue_bits)
        else:
            venue = strip_html(raw_venue or "").strip()

        lat, lng, prec = (None, None, "online")
        if mode != "online" and (loc_raw or venue):
            lat, lng, prec = resolve_event_coordinates(
                venue=venue,
                city=city,
                state=state,
                country=country,
                raw_location=f"{venue} {loc_raw}",
                mode=mode,
                conn=conn,
                allow_remote=geocode_budget[0] > 0,
                budget=geocode_budget,
            )

        location_display = "Online · Global" if mode == "online" else (loc_raw or venue or "Location TBA")
        date_display = _format_date_range(start_date, end_date) or strip_html(item.get("dateRange") or "")
        organizer = strip_html(item.get("organizationName") or "Major League Hacking").strip()
        link = (item.get("websiteUrl") or "").strip()
        if not link.startswith("http"):
            rel = (item.get("url") or "").strip()
            link = f"https://mlh.io{rel}" if rel.startswith("/") else "https://mlh.io/seasons/2027/events"

        desc = (
            f"{title} is an official Major League Hacking (MLH) 2027 season hackathon"
            + (f" hosted by {organizer}" if organizer and organizer != "Major League Hacking" else "")
            + (f" in {location_display}" if mode != "online" and location_display else " held online")
            + f". Scheduled for {date_display}."
        )
        summary = build_summary(
            title=title,
            category="hackathon",
            mode=mode,
            raw_text=desc,
            organizer=organizer,
            location_display=location_display,
            date_display=date_display,
            themes=["MLH 2027", "Student Hackathon"],
        )
        highlights = build_highlights(
            mode=mode,
            date_display=date_display,
            is_paid=False,
            themes=["MLH 2027", "Student Hackathon"],
        )
        events.append(
            {
                "external_key": f"mlh:{eid}",
                "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                "source": "mlh",
                "title": title,
                "category": "hackathon",
                "mode": mode,
                "summary": summary,
                "raw_description": desc,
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
                "deadline_date": start_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "1–4 members",
                "is_paid": False,
                "registrations_count": None,
                "themes": ["MLH 2027", "Hackathon"],
                "eligibility": ["Students"],
                "url": link,
                "image_url": item.get("backgroundUrl") or item.get("logoUrl") or "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 7. LUMA (India Tech & Builder Hubs via __NEXT_DATA__)
# ---------------------------------------------------------------------------
_LUMA_TECH_RE = re.compile(
    r"\b(?:hack(?:athon|ers?)?|buildathon|ai|agi|ml|llm|agent(?:s|ic)?|mcp|rag|evals?|"
    r"build(?:ers?|ing)?|cod(?:e|ing)|dev(?:eloper|s|ops)?|software|cloud|kubernetes|saas|"
    r"data|python|rust|web3?|crypto|blockchain|startup|founder|product|tech|robot(?:ics)?|"
    r"hardware|cyber|security|ctf|design|ux|workshop|meetup|meet[- ]up|jam|demo\s*day|"
    r"summit|conference|pitch|research|paper|fellowship|grant|biotech|climate\s*tech|"
    r"open\s*source|oss|openai|claude|anthropic|gemini|cursor|copilot|langgraph|langchain|"
    r"huggingface|vibecod\w*)\b",
    re.I,
)

_LUMA_INDIA_HUBS: list[tuple[str, float, float, int]] = [
    ("Bengaluru", 12.9716, 77.5946, 3),
    ("Mumbai", 19.0760, 72.8777, 3),
    ("Delhi", 28.6139, 77.2090, 3),
    ("Pune", 18.5204, 73.8567, 2),
    ("Chennai", 13.0827, 80.2707, 2),
    ("Hyderabad", 17.3850, 78.4867, 2),
    ("Ahmedabad", 23.0225, 72.5714, 2),
    ("Kolkata", 22.5726, 88.3639, 2),
    ("Kochi", 9.9312, 76.2673, 2),
    ("Coimbatore", 11.0168, 76.9558, 2),
    ("Noida", 28.5355, 77.3910, 2),
    ("Gurugram", 28.4595, 77.0266, 2),
    ("Jaipur", 26.9124, 75.7873, 2),
    ("Chandigarh", 30.7333, 76.7794, 2),
    ("Indore", 22.7196, 75.8577, 2),
    ("Thiruvananthapuram", 8.5241, 76.9366, 2),
    ("Bhubaneswar", 20.2961, 85.8245, 2),
    ("Nagpur", 21.1458, 79.0882, 2),
    ("Visakhapatnam", 17.6868, 83.2185, 2),
]

_LUMA_DISCOVER_SLUGS: list[tuple[str, int, bool]] = [
    # (slug, max_pages, is_global_topic)
    ("new-delhi", 2, False),
    ("bengaluru", 2, False),
    ("mumbai", 2, False),
    ("ai", 3, True),
    ("tech", 3, True),
    ("crypto", 2, True),
    ("climate", 1, True),
]


def _fetch_luma_paginated(base_params: dict[str, Any], max_pages: int = 1) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(max_pages):
        params = dict(base_params)
        if cursor:
            params["pagination_cursor"] = cursor
        url = "https://api2.luma.com/discover/get-paginated-events?" + urllib.parse.urlencode(params)
        payload = _http_get_json(url, timeout=12.0)
        page_entries = (payload or {}).get("entries") or []
        if not isinstance(page_entries, list) or not page_entries:
            break
        entries.extend(page_entries)
        if not payload.get("has_more") or not payload.get("next_cursor"):
            break
        cursor = str(payload["next_cursor"])
    return entries


def _fetch_luma_ssr_entries(slug: str) -> list[dict[str, Any]]:
    raw_html = _http_get_text(f"https://luma.com/{slug}", timeout=12.0)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw_html, re.DOTALL)
    if not m:
        return []
    data = json.loads(m.group(1))
    return (
        data.get("props", {})
        .get("pageProps", {})
        .get("initialData", {})
        .get("data", {})
        .get("events", [])
    ) or []


def collect_luma(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    batches: list[tuple[str, list[dict[str, Any]], bool, bool]] = []
    # (fallback_city, entries, is_global_topic, is_custom_calendar)

    # 1. India geo hubs via api2 paginated discover
    for hub_name, lat, lng, pages in _LUMA_INDIA_HUBS:
        try:
            entries = _fetch_luma_paginated(
                {"latitude": lat, "longitude": lng, "pagination_limit": 50},
                max_pages=pages,
            )
            batches.append((hub_name, entries, False, False))
        except Exception as exc:
            logger.warning("Luma geo/%s failed: %s", hub_name, exc)
            if hub_name in ("Bengaluru", "Mumbai"):
                try:
                    fb_slug = "bangalore" if hub_name == "Bengaluru" else "mumbai"
                    batches.append((hub_name, _fetch_luma_ssr_entries(fb_slug), False, False))
                except Exception:
                    pass

    # 2. Topic & city slug feeds via api2 paginated discover
    for slug, pages, is_global in _LUMA_DISCOVER_SLUGS:
        try:
            entries = _fetch_luma_paginated({"slug": slug, "pagination_limit": 50}, max_pages=pages)
            fallback = "" if is_global else slug.replace("-", " ").title()
            batches.append((fallback, entries, is_global, False))
        except Exception as exc:
            logger.warning("Luma slug/%s failed: %s", slug, exc)

    # 3. Optional user-supplied standalone community calendars (comma-separated slugs)
    extra_raw = os.environ.get("EVENTSCOUT_LUMA_CALENDARS", "").strip()
    if extra_raw:
        for raw_slug in extra_raw.split(","):
            cslug = raw_slug.strip().strip("/").removeprefix("https://luma.com/").removeprefix("http://luma.com/")
            if not cslug:
                continue
            try:
                batches.append(("", _fetch_luma_ssr_entries(cslug), False, True))
            except Exception as exc:
                logger.warning("Luma custom/%s failed: %s", cslug, exc)

    seen_ids: set[str] = set()
    seen_recurrences: set[str] = set()
    events: list[dict[str, Any]] = []
    global_inperson_kept = 0

    # Collect candidates first and sort soonest-first so recurrence dedup keeps the next upcoming occurrence
    flat: list[tuple[str, str, dict[str, Any], bool, bool]] = []
    for fallback_city, entries, is_global, is_custom in batches:
        for entry in entries:
            ev = entry.get("event") or {}
            start_raw = str(ev.get("start_at") or entry.get("start_at") or "9999")
            flat.append((start_raw, fallback_city, entry, is_global, is_custom))
    flat.sort(key=lambda x: x[0])

    for _, fallback_city, entry, is_global, is_custom in flat:
        ev = entry.get("event") or {}
        eid = str(entry.get("api_id") or ev.get("api_id") or "")
        if not eid or eid in seen_ids:
            continue
        seen_ids.add(eid)

        title = strip_html(ev.get("name") or "").strip()
        if not title:
            continue
        hosts = entry.get("hosts") or []
        organizer = strip_html((hosts[0] or {}).get("name") or "") if hosts and isinstance(hosts[0], dict) else ""
        if not organizer:
            cal = entry.get("calendar") or {}
            organizer = strip_html(cal.get("name") or "Luma Community") if isinstance(cal, dict) else "Luma Community"
        host_bio = strip_html((hosts[0] or {}).get("bio_short") or "") if hosts and isinstance(hosts[0], dict) else ""

        # Filter out non-tech lifestyle mixers and retail trading classes from city calendars
        if not is_custom and re.search(r"\b(?:option\s+selling|trading\s+breakouts|intraday|nifty|stock\s+market)\b", title, re.I):
            continue
        filter_hay = f"{title} {host_bio}"
        if not is_custom and not _LUMA_TECH_RE.search(filter_hay):
            continue

        start_date = _parse_iso_date(ev.get("start_at") or entry.get("start_at"))
        end_date = _parse_iso_date(ev.get("end_at"))
        start_date, end_date, _ = _sanitize_dates(start_date, end_date, None)
        if _is_expired(start_date, end_date, None):
            continue

        rec_id = str(ev.get("recurrence_id") or "").strip()
        if rec_id:
            if rec_id in seen_recurrences:
                continue
            seen_recurrences.add(rec_id)

        loc_type = (ev.get("location_type") or "offline").lower()
        mode = "online" if loc_type == "online" else "offline"
        addr = ev.get("geo_address_info") or {}
        city = strip_html(addr.get("city") or fallback_city).strip() if isinstance(addr, dict) else fallback_city
        state = strip_html(addr.get("region") or "").strip() if isinstance(addr, dict) else ""
        country = strip_html(addr.get("country") or ("" if is_global else "India")).strip() if isinstance(addr, dict) else ("" if is_global else "India")
        venue = strip_html(addr.get("address") or "").strip() if isinstance(addr, dict) else ""

        # For global topic feeds, keep all online events, all India events, and up to 100
        # high-signal global in-person hackathons/conferences/meetups
        if is_global and mode != "online" and "india" not in country.lower():
            low_t = title.lower()
            is_flagship = any(k in low_t for k in ("hackathon", "buildathon", "conference", "summit", "agent", "meetup", "ai", "ctf", "demo day"))
            if not is_flagship or global_inperson_kept >= 100:
                continue
            global_inperson_kept += 1

        coord = ev.get("coordinate") or {}
        lat: float | None = None
        lng: float | None = None
        prec = "online" if mode == "online" else "none"
        if isinstance(coord, dict) and coord.get("latitude") is not None and coord.get("longitude") is not None:
            try:
                lat = float(coord["latitude"])
                lng = float(coord["longitude"])
                prec = "venue"
            except (ValueError, TypeError):
                lat, lng = None, None
        if lat is None and mode != "online":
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

        location_display = "Online · Global" if mode == "online" else _safe_location_display(venue, city, state, country, mode)
        date_display = _format_date_range(start_date, end_date)
        ev_slug = (ev.get("url") or "").strip()
        event_url = ev_slug if ev_slug.startswith("http") else (f"https://luma.com/{ev_slug}" if ev_slug else "https://luma.com/discover")

        tinfo = entry.get("ticket_info") or {}
        api_is_paid = None
        if isinstance(tinfo, dict) and tinfo.get("is_free") is not None:
            api_is_paid = not bool(tinfo["is_free"])
        guest_count = entry.get("guest_count")
        try:
            guest_count = int(guest_count) if guest_count is not None else None
        except (ValueError, TypeError):
            guest_count = None

        category = classify_category(title, default="meetup", desc=host_bio)
        raw_desc = f"{title} hosted by {organizer} in {location_display}."
        if host_bio:
            raw_desc += f" {host_bio}"

        is_paid, fee_note = _reconcile_fee_and_text(raw_desc, api_is_paid)
        summary = build_summary(
            title=title,
            category=category,
            mode=mode,
            raw_text=raw_desc,
            organizer=organizer,
            location_display=location_display,
            date_display=date_display,
        )
        themes = ["Tech Community"] + ([city] if city and mode != "online" else ["AI & Tech"])
        highlights = build_highlights(
            mode=mode,
            date_display=date_display,
            is_paid=is_paid,
            fee_note=fee_note,
            registrations_count=guest_count,
            themes=["Luma"] + ([city] if city and mode != "online" else ["Global"]),
        )
        events.append(
            {
                "external_key": f"luma:{eid}",
                "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                "source": "luma",
                "title": title,
                "category": category,
                "mode": mode,
                "summary": summary,
                "raw_description": raw_desc[:1200],
                "highlights": highlights,
                "organizer": organizer,
                "venue": venue[:160],
                "city": "" if mode == "online" else city,
                "state": "" if mode == "online" else state,
                "country": "" if mode == "online" else country,
                "location_display": location_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": start_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "",
                "is_paid": is_paid,
                "registrations_count": guest_count,
                "themes": themes,
                "eligibility": [],
                "url": event_url,
                "image_url": ev.get("cover_url") or "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 8. DEV.EVENTS INDIA (schema.org EducationEvent JSON-LD)
# ---------------------------------------------------------------------------
def collect_dev_events(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    urls = [
        ("https://dev.events/AS/IN", "India"),
        ("https://dev.events/AS", ""),
        ("https://dev.events/EU", ""),
        ("https://dev.events/NA", ""),
        ("https://dev.events/OL", ""),
    ]
    seen: set[str] = set()
    events: list[dict[str, Any]] = []

    for feed_url, default_country in urls:
        try:
            raw_html = _http_get_text(feed_url, timeout=12.0)
        except Exception as exc:
            logger.warning("Dev.events %s failed: %s", feed_url, exc)
            continue
        blocks = re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', raw_html, re.DOTALL)

        for block in blocks:
            try:
                d = json.loads(block)
            except Exception:
                continue
            if not isinstance(d, dict) or d.get("@type") not in ("Event", "EducationEvent", "BusinessEvent"):
                continue

            title = strip_html(d.get("name") or "").strip()
            link = (d.get("url") or "").strip()
            if not title or not link:
                continue
            key = f"dev_events:{normalize_place(title)}:{(d.get('startDate') or '')[:10]}"
            if key in seen:
                continue
            seen.add(key)

            start_date = _parse_iso_date(d.get("startDate"))
            end_date = _parse_iso_date(d.get("endDate")) or start_date
            if _is_expired(start_date, end_date, None):
                continue

            att = str(d.get("eventAttendanceMode") or "").lower()
            mode = "online" if "online" in att and "mixed" not in att else ("hybrid" if "mixed" in att else "offline")

            loc_obj = d.get("location") or {}
            city = ""
            country = default_country if mode != "online" else ""
            venue = ""
            if isinstance(loc_obj, dict):
                venue = strip_html(loc_obj.get("name") or "").strip()
                addr = loc_obj.get("address") or {}
                if isinstance(addr, dict):
                    city = strip_html(addr.get("addressLocality") or "").strip()
                    c_raw = addr.get("addressCountry")
                    if isinstance(c_raw, str) and c_raw.strip():
                        country = c_raw.strip()
                    elif isinstance(c_raw, dict) and c_raw.get("name"):
                        country = strip_html(c_raw.get("name") or default_country)
            desc = strip_html(d.get("description") or "").strip()
            if not city and mode != "online":
                m_city = re.search(r"\bin\s+([A-Z][a-zA-Z\s]+?)(?:\.|,| on )", desc)
                if m_city:
                    city = m_city.group(1).strip()[:40]

            lat, lng, prec = (None, None, "online")
            if mode != "online":
                lat, lng, prec = resolve_event_coordinates(
                    venue=venue,
                    city=city,
                    country=country,
                    raw_location=f"{venue} {city} {country} {desc[:120]}",
                    mode=mode,
                    conn=conn,
                    allow_remote=geocode_budget[0] > 0,
                    budget=geocode_budget,
                )

            location_display = _safe_location_display(venue, city, "", country, mode)
            date_display = _format_date_range(start_date, end_date)
            category = classify_category(title, default="conference", desc=desc)
            summary = build_summary(
                title=title,
                category=category,
                mode=mode,
                raw_text=desc,
                location_display=location_display,
                date_display=date_display,
            )
            highlights = build_highlights(mode=mode, date_display=date_display, themes=["Developer Conference"])
            events.append(
                {
                    "external_key": key,
                    "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                    "source": "dev_events",
                    "title": title,
                    "category": category,
                    "mode": mode,
                    "summary": summary,
                    "raw_description": desc[:1500],
                    "highlights": highlights,
                    "organizer": "Dev.events",
                    "venue": venue[:160],
                    "city": city,
                    "state": "",
                    "country": country,
                    "location_display": location_display,
                    "latitude": lat,
                    "longitude": lng,
                    "geo_precision": prec,
                    "start_date": start_date,
                    "end_date": end_date,
                    "deadline_date": start_date,
                    "date_display": date_display,
                    "prize_text": "",
                    "team_size": "",
                    "is_paid": None,
                    "registrations_count": None,
                    "themes": ["Developer Events"],
                    "eligibility": [],
                    "url": link,
                    "image_url": d.get("image") if isinstance(d.get("image"), str) else "",
                }
            )
    return events


# ---------------------------------------------------------------------------
# 9. HACKEREARTH (Public Challenge Feed)
# ---------------------------------------------------------------------------
def collect_hackerearth(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    payload = _http_get_json("https://www.hackerearth.com/chrome-extension/events/", timeout=12.0)
    items = (payload or {}).get("response") or []
    events: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in items:
        status = (item.get("status") or "").upper()
        if status not in ("ONGOING", "UPCOMING"):
            continue
        title = strip_html(item.get("title") or "").strip()
        link = (item.get("url") or "").strip()
        if not title or not link or link in seen:
            continue
        seen.add(link)

        start_date = _parse_iso_date(str(item.get("start_utc_tz") or "").replace(" ", "T"))
        end_date = _parse_iso_date(str(item.get("end_utc_tz") or "").replace(" ", "T"))
        if _is_expired(start_date, end_date, None):
            continue

        ctype = strip_html(item.get("challenge_type") or "").strip()
        clean_desc = strip_html(item.get("description") or "").strip()
        category = classify_category(f"{title} {ctype}", default="hackathon", desc=clean_desc)
        date_display = _format_date_range(start_date, end_date)
        summary = build_summary(
            title=title,
            category=category,
            mode="online",
            raw_text=clean_desc,
            organizer="HackerEarth",
            date_display=date_display,
            deadline_date=end_date,
            themes=[ctype] if ctype else None,
        )
        highlights = build_highlights(
            mode="online",
            date_display=date_display,
            deadline_date=end_date,
            is_paid=False,
            themes=[ctype] if ctype else ["Coding"],
        )
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50]
        events.append(
            {
                "external_key": f"hackerearth:{slug}",
                "fingerprint": _make_fingerprint(title, "online"),
                "source": "hackerearth",
                "title": title,
                "category": category,
                "mode": "online",
                "summary": summary,
                "raw_description": clean_desc[:2000],
                "highlights": highlights,
                "organizer": "HackerEarth",
                "venue": "",
                "city": "",
                "state": "",
                "country": "",
                "location_display": "Online · Global",
                "latitude": None,
                "longitude": None,
                "geo_precision": "online",
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": end_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "",
                "is_paid": False,
                "registrations_count": None,
                "themes": [ctype] if ctype else ["Hackathon"],
                "eligibility": [],
                "url": link,
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# 10 & 11. BEVY COMMUNITY COLLECTOR (GDG & CNCF)
# ---------------------------------------------------------------------------
def _collect_bevy_source(
    source_name: str,
    api_url: str,
    default_org: str,
    default_cat: str,
    conn,
    geocode_budget: list[int],
    max_items: int = 30,
    max_pages: int = 3,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        try:
            payload = _http_get_json(
                f"{api_url}?page_size=200&page={page}&order_by=-start_date&status=Published",
                timeout=14.0,
            )
            page_results = (payload or {}).get("results") or []
        except Exception as exc:
            logger.warning("Bevy %s page %d failed: %s", source_name, page, exc)
            break
        if not page_results:
            break
        results.extend(page_results)
        if not (payload or {}).get("links", {}).get("next") and not (payload or {}).get("next"):
            if len(page_results) < 200:
                break
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    seen_series: set[str] = set()

    # Prefer India events first, then soonest upcoming date
    def _is_india(ev: dict[str, Any]) -> bool:
        ch = ev.get("chapter") or {}
        return "india" in f"{ch.get('country_name') or ''} {ch.get('city') or ''} {ev.get('title') or ''}".lower()

    results.sort(key=lambda e: (0 if _is_india(e) else 1, str(e.get("start_date") or "9999")))

    _month_pat = re.compile(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|202\d|edition)\b",
        re.I,
    )

    for item in results:
        if len(events) >= max_items:
            break
        eid = str(item.get("id") or item.get("url") or "")
        if not eid or eid in seen:
            continue
        seen.add(eid)

        title = strip_html(item.get("title") or "").strip()
        link = (item.get("url") or "").strip()
        if not title or not link:
            continue

        start_date = _parse_iso_date(item.get("start_date"))
        end_date = _parse_iso_date(item.get("end_date")) or start_date
        if _is_expired(start_date, end_date, None):
            continue

        ch = item.get("chapter") or {}
        city = strip_html(ch.get("city") or "").strip()
        country = strip_html(ch.get("country_name") or "").strip()
        org = strip_html(ch.get("title") or default_org).strip()

        # Collapse recurring monthly series from the same chapter to their soonest upcoming occurrence
        series_stem = re.sub(r"[^a-z0-9]+", " ", _month_pat.sub("", title.lower())).strip()
        series_key = f"{org.lower()}|{series_stem[:48]}"
        if series_stem and series_key in seen_series:
            continue
        seen_series.add(series_key)

        is_virtual = bool(item.get("is_virtual")) or city.lower() in ("online", "virtual") or "online" in org.lower()
        mode = "online" if is_virtual else "offline"

        lat, lng, prec = (None, None, "online")
        if mode != "online" and (city or country):
            lat, lng, prec = resolve_event_coordinates(
                city=city,
                country=country,
                raw_location=f"{city}, {country}",
                mode=mode,
                conn=conn,
                allow_remote=geocode_budget[0] > 0,
                budget=geocode_budget,
                organizer=org,
            )

        location_display = "Online · Global" if mode == "online" else _safe_location_display("", city, "", country, mode)
        date_display = _format_date_range(start_date, end_date)
        raw_desc = strip_html(item.get("description_short") or item.get("description") or "").strip()
        category = classify_category(title, default=default_cat, desc=raw_desc)
        summary = build_summary(
            title=title,
            category=category,
            mode=mode,
            raw_text=raw_desc,
            organizer=org,
            location_display=location_display,
            date_display=date_display,
            themes=[default_org],
        )
        is_paid, fee_note = _reconcile_fee_and_text(raw_desc, None)
        highlights = build_highlights(
            mode=mode,
            date_display=date_display,
            is_paid=is_paid,
            fee_note=fee_note,
            themes=[default_org],
        )
        events.append(
            {
                "external_key": f"{source_name}:{eid}",
                "fingerprint": _make_fingerprint(title, city if mode != "online" else "online"),
                "source": source_name,
                "title": title,
                "category": category,
                "mode": mode,
                "summary": summary,
                "raw_description": raw_desc[:1500],
                "highlights": highlights,
                "organizer": org,
                "venue": "",
                "city": "" if mode == "online" else city,
                "state": "",
                "country": country,
                "location_display": location_display,
                "latitude": lat,
                "longitude": lng,
                "geo_precision": prec,
                "start_date": start_date,
                "end_date": end_date,
                "deadline_date": start_date,
                "date_display": date_display,
                "prize_text": "",
                "team_size": "",
                "is_paid": is_paid,
                "registrations_count": None,
                "themes": [default_org],
                "eligibility": [],
                "url": link,
                "image_url": "",
            }
        )
    return events


def collect_gdg(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    return _collect_bevy_source(
        source_name="gdg",
        api_url="https://gdg.community.dev/api/event/",
        default_org="Google Developer Groups",
        default_cat="meetup",
        conn=conn,
        geocode_budget=geocode_budget,
        max_items=180,
        max_pages=3,
    )


def collect_cncf(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    return _collect_bevy_source(
        source_name="cncf",
        api_url="https://community.cncf.io/api/event/",
        default_org="CNCF Cloud Native",
        default_cat="meetup",
        conn=conn,
        geocode_budget=geocode_budget,
        max_items=80,
        max_pages=3,
    )


# ---------------------------------------------------------------------------
# 12. CODEFORCES (Upcoming Competitive Programming Contests)
# ---------------------------------------------------------------------------
def collect_codeforces(conn, geocode_budget: list[int]) -> list[dict[str, Any]]:
    payload = _http_get_json("https://codeforces.com/api/contest.list?gym=false", timeout=12.0)
    results = (payload or {}).get("result") or []
    events: list[dict[str, Any]] = []

    upcoming = [c for c in results if (c.get("phase") or "") == "BEFORE"]
    upcoming.sort(key=lambda c: c.get("startTimeSeconds") or 0)

    for c in upcoming:
        cid = c.get("id")
        title = strip_html(c.get("name") or "").strip()
        if not cid or not title:
            continue
        ts = c.get("startTimeSeconds")
        dur_sec = int(c.get("durationSeconds") or 0)
        start_date = None
        if ts:
            start_date = datetime.fromtimestamp(int(ts), tz=timezone.utc).date().isoformat()
        date_display = _format_date_range(start_date, start_date)
        dur_hours = f"{dur_sec / 3600:.1f}".rstrip("0").rstrip(".") + " hours" if dur_sec else ""
        ctype = str(c.get("type") or "CF")

        desc = (
            f"{title} is an upcoming online competitive programming contest on Codeforces"
            + (f" ({dur_hours}, {ctype} rules)" if dur_hours else f" ({ctype} rules)")
            + (f", starting {date_display}." if date_display else ".")
        )
        summary = build_summary(
            title=title,
            category="competition",
            mode="online",
            raw_text=desc,
            organizer="Codeforces",
            date_display=date_display,
            themes=["Competitive Programming", "Algorithms"],
        )
        highlights = build_highlights(
            mode="online",
            date_display=date_display,
            deadline_date=start_date,
            team_size="Individual",
            is_paid=False,
            themes=["Competitive Programming", ctype],
        )
        events.append(
            {
                "external_key": f"codeforces:{cid}",
                "fingerprint": _make_fingerprint(title, "online"),
                "source": "codeforces",
                "title": title,
                "category": "competition",
                "mode": "online",
                "summary": summary,
                "raw_description": desc,
                "highlights": highlights,
                "organizer": "Codeforces",
                "venue": "",
                "city": "",
                "state": "",
                "country": "",
                "location_display": "Online · Global",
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
                "url": f"https://codeforces.com/contests/{cid}",
                "image_url": "",
            }
        )
    return events


# ---------------------------------------------------------------------------
# ORCHESTRATOR
# ---------------------------------------------------------------------------
def run_collection(trigger: str = "manual") -> dict[str, Any]:
    """Run all 22 autonomous collectors concurrently, persist results, and record telemetry."""
    global _is_collecting
    if not _collect_lock.acquire(blocking=False):
        return {"status": "already_running", "message": "A collection run is already in progress."}

    from .collectors_extra import EXTRA_COLLECTORS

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
        ("mlh", collect_mlh),
        ("luma", collect_luma),
        ("dev_events", collect_dev_events),
        ("hackerearth", collect_hackerearth),
        ("gdg", collect_gdg),
        ("cncf", collect_cncf),
        ("codeforces", collect_codeforces),
        *EXTRA_COLLECTORS,
    ]

    has_tomtom = bool(os.environ.get("TOMTOM_API_KEY", "").strip())
    budget_lock = threading.Lock()
    geocode_budget = [350 if has_tomtom else 60]
    per_worker_cap = 45 if has_tomtom else 6

    def _run_one(source_name: str, fn) -> tuple[str, list[dict[str, Any]], int, str | None]:
        st = time.monotonic()
        worker_conn = get_connection()
        # Lightweight per-worker geocode slice bounded by global budget
        with budget_lock:
            slice_amt = min(per_worker_cap, geocode_budget[0])
            geocode_budget[0] -= slice_amt
        local_budget = [slice_amt]
        try:
            items = fn(worker_conn, local_budget)
            return source_name, items, int((time.monotonic() - st) * 1000), None
        except Exception as exc:
            logger.exception("Collector %s crashed", source_name)
            return source_name, [], int((time.monotonic() - st) * 1000), str(exc)[:220]
        finally:
            if local_budget[0] > 0:
                with budget_lock:
                    geocode_budget[0] += local_budget[0]
            worker_conn.close()

    try:
        # Execute collectors concurrently; commit all SQLite upserts cleanly on the main thread
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(_run_one, name, fn) for name, fn in collectors]
            for fut in as_completed(futs):
                source_name, items, dur_ms, err_msg = fut.result()
                added = 0
                updated = 0
                fetched = len(items)
                status = "error" if err_msg else "ok"
                if err_msg:
                    errors.append(f"{source_name}: {err_msg}")
                else:
                    try:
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
                        logger.exception("Persisting %s failed", source_name)

                total_added += added
                total_updated += updated
                sources_report[source_name] = {
                    "status": status if fetched > 0 or status == "error" else "empty",
                    "fetched": fetched,
                    "added": added,
                    "updated": updated,
                    "duration_ms": dur_ms,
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
