"""Clean text extraction and grounded extractive summarizer for events."""

from __future__ import annotations

import html
import re
from typing import Any

_HTML_TAG_RE = re.compile(r"<(?:br|p|div|li|tr|h[1-6])[^>]*>", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_BULLET_PREFIX_RE = re.compile(r"^[\-\*•·\d]+[\.\)]\s*")
_BOILERPLATE_RE = re.compile(
    r"^(about the (event|competition|hackathon|workshop|conference)|overview|introduction|description|rules|guidelines|note|eligibility|register now|disclaimer)\s*[:\-–—]?\s*$",
    re.IGNORECASE,
)

# Domain terms that signal high-information sentences for technical/academic events
_SIGNAL_TERMS = {
    "hackathon": 2.2,
    "ctf": 2.4,
    "capture the flag": 2.6,
    "security": 1.4,
    "meetup": 1.8,
    "demo day": 1.8,
    "networking": 1.4,
    "case study": 2.2,
    "strategy": 1.5,
    "product": 1.4,
    "fellowship": 2.4,
    "scholarship": 2.4,
    "grant": 2.0,
    "stipend": 2.0,
    "paper": 2.4,
    "presentation": 2.0,
    "research": 2.2,
    "poster": 1.8,
    "prototype": 2.0,
    "build": 1.6,
    "challenge": 1.5,
    "solve": 1.4,
    "innovation": 1.4,
    "innovate": 1.4,
    "conference": 1.6,
    "symposium": 2.0,
    "workshop": 1.8,
    "ideathon": 2.0,
    "submit": 1.6,
    "submission": 1.6,
    "deadline": 1.6,
    "ieee": 2.0,
    "scopus": 2.2,
    "springer": 2.0,
    "proceedings": 2.0,
    "topics": 1.6,
    "tracks": 1.6,
    "themes": 1.6,
    "prize": 1.8,
    "prizes": 1.8,
    "cash": 1.4,
    "hours": 1.5,
    "students": 1.4,
    "developers": 1.4,
    "researchers": 1.6,
    "hands-on": 1.7,
    "keynote": 1.6,
    "ai": 1.3,
    "machine learning": 1.6,
    "cybersecurity": 1.6,
    "robotics": 1.5,
    "web": 1.1,
    "mobile": 1.1,
    "blockchain": 1.3,
    "iot": 1.3,
    "team": 1.3,
    "national": 1.2,
    "international": 1.2,
    "in-person": 1.3,
    "hybrid": 1.2,
}

CATEGORY_LABELS = {
    "hackathon": "hackathon",
    "paper_presentation": "paper presentation and call for papers",
    "conference": "technical conference",
    "workshop": "workshop",
    "ideathon": "ideathon",
    "competition": "technical competition",
    "meetup": "tech meetup and community session",
    "ctf": "cybersecurity Capture The Flag (CTF) competition",
    "case_challenge": "case study and strategy challenge",
    "fellowship": "fellowship, scholarship, or grant program",
}


def strip_html(raw: str) -> str:
    """Convert HTML and Markdown markup into clean readable plain text."""
    if not raw:
        return ""
    text = html.unescape(str(raw))
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    text = _HTML_TAG_RE.sub("\n", text)
    text = _ANY_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    # Strip common Markdown syntax (Devfolio descriptions use Markdown)
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"\s*#{2,6}\s*", " ", text)
    text = re.sub(r"(?m)^\s*[\-\*_]{3,}\s*$", "\n", text)
    text = re.sub(r"(?m)^\s*>\s?", "", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"(?<!\w)\*([^\*\n]+)\*(?!\w)", r"\1", text)
    text = text.replace("\xa0", " ").replace("\u200b", "").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _split_sentences(text: str) -> list[str]:
    """Split cleaned text into sensible standalone sentences."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    sentences: list[str] = []
    for line in lines:
        line = _BULLET_PREFIX_RE.sub("", line).strip()
        line = _URL_RE.sub("", line).strip()
        line = _WS_RE.sub(" ", line)
        # Fix missing space after stripped HTML tags (e.g. "2026Join", "word—an")
        line = re.sub(r"([a-z0-9])([A-Z][a-z]{2,})", r"\1 \2", line)
        line = re.sub(r"([A-Za-z0-9])\s*—\s*([A-Za-z0-9])", r"\1 — \2", line)
        if not line or _BOILERPLATE_RE.match(line):
            continue
        # Skip lines that are pure headings or separators
        if len(line) < 25 and not line.endswith("."):
            continue
        # Break paragraphs into sentences without splitting on common abbreviations (e.g. "Div. 3", "Dr. Smith")
        parts = re.split(
            r"(?<=[.!?])(?<!\bDiv\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bProf\.)(?<!\bSt\.)(?<!\bNo\.)(?<!\bVol\.)(?<!\bvs\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bFig\.)\s+(?=[A-Z0-9\"'(\[])",
            line,
        )
        for p in parts:
            p = p.strip(" -–—:;,|▪•★☆✦▸►◆●")
            if len(p) >= 28:
                sentences.append(p)
    return sentences


def _score_sentence(sentence: str, idx: int, title_tokens: set[str]) -> float:
    low = sentence.lower()
    score = 0.0

    # Slight lead bonus for introductory sentences (usually describe what the event is)
    if idx == 0:
        score += 2.2
    elif idx == 1:
        score += 1.6
    elif idx == 2:
        score += 1.1

    # Prefer crisp medium-length sentences
    length = len(sentence)
    if 60 <= length <= 250:
        score += 1.5
    elif 40 <= length < 60 or 250 < length <= 310:
        score += 0.6
    elif length > 340:
        score -= 1.0

    # Penalize emoji/separator-heavy track lists (e.g. "🏛️ GovTech · 🤖 Robotics · 🧠 AI")
    if sentence.count("·") >= 3 or len(re.findall(r"[\U0001F300-\U0001FAFF]", sentence)) >= 2:
        score -= 6.0

    for term, weight in _SIGNAL_TERMS.items():
        if term in low:
            score += weight

    # Penalize boilerplate legal/contact/social/rule-warning sentences
    if any(
        bad in low
        for bad in (
            "terms and conditions",
            "rights reserved",
            "whatsapp",
            "telegram",
            "instagram",
            "click here",
            "follow us",
            "for queries contact",
            "email us at",
            "phone:",
            "accommodation will",
            "prohibited actions",
            "pre-existing projects",
            "disqualification",
            "disqualified",
            "plagiarism",
            "code of conduct",
            "violation of",
            "strictly prohibited",
            "including, but not limited to.",
            "not limited to:",
            "hi, i'm ",
            "about the organizer",
            "must be submitted before",
            "final deliverables",
            "presentation slides must",
            "submitted before the deadline",
            "submission deadline",
            "before the submission deadline",
            "participants are required to submit",
            "teams must submit their",
            "teams are required to submit",
            "judging criteria",
            "evaluation criteria",
            "all simulation files",
            "late submissions will not",
            "failure to submit",
            "certificate of participation will",
            "decision of the judges",
            "organizers reserve the right",
        )
    ):
        score -= 10.0

    # Avoid repeating the exact title verbatim as the entire sentence
    tokens = set(re.findall(r"[a-z0-9]+", low))
    if tokens and title_tokens:
        overlap = len(tokens & title_tokens) / max(1, len(tokens))
        if overlap > 0.78:
            score -= 2.5

    return score


def _ensure_period(text: str) -> str:
    t = text.strip()
    if not t:
        return ""
    if t[-1] not in ".!?":
        return t + "."
    return t


def _trim_sentence(sentence: str, max_len: int = 300) -> str:
    s = _WS_RE.sub(" ", sentence).strip()
    if len(s) <= max_len:
        return _ensure_period(s)
    # Prefer cutting cleanly at a natural clause boundary before falling back to word boundary
    window = s[:max_len]
    clause_cut = max(window.rfind("; "), window.rfind(": "), window.rfind(" — "))
    if clause_cut >= int(max_len * 0.55):
        return _ensure_period(window[:clause_cut].rstrip(",;:-–— "))
    cut = window.rsplit(" ", 1)[0].rstrip(",;:-–— ")
    return cut + "…"


def _format_deadline_label(iso_date: str | None) -> str:
    if not iso_date:
        return ""
    raw = str(iso_date)[:10]
    try:
        from datetime import datetime as _dt
        return _dt.strptime(raw, "%Y-%m-%d").strftime("%b %d, %Y")
    except Exception:
        return raw


def build_summary(
    *,
    title: str,
    category: str,
    mode: str,
    raw_text: str,
    organizer: str = "",
    location_display: str = "",
    date_display: str = "",
    deadline_date: str | None = None,
    prize_text: str = "",
    team_size: str = "",
    themes: list[str] | None = None,
    max_chars: int = 380,
) -> str:
    """Produce a clear, grounded 2-3 sentence summary for every event."""
    clean = strip_html(raw_text)
    title_tokens = set(re.findall(r"[a-z0-9]+", (title or "").lower()))
    sentences = _split_sentences(clean)

    chosen: list[str] = []
    if sentences:
        scored = [(_score_sentence(s, i, title_tokens), i, s) for i, s in enumerate(sentences)]
        scored.sort(key=lambda x: (-x[0], x[1]))
        selected: list[tuple[int, str]] = []
        seen_norm: set[str] = set()
        total_len = 0
        for score, idx, sent in scored:
            if score < 0.0 and selected:
                continue
            norm = re.sub(r"[^a-z0-9]+", "", sent.lower())[:60]
            if norm in seen_norm:
                continue
            seen_norm.add(norm)
            trimmed = _trim_sentence(sent, max_len=290)
            if total_len + len(trimmed) > max_chars and selected:
                break
            selected.append((idx, trimmed))
            total_len += len(trimmed) + 1
            if len(selected) >= 2:
                break
        selected.sort(key=lambda x: x[0])
        chosen = [s for _, s in selected]

    summary = " ".join(chosen).strip()

    # If source description is sparse/missing (common on RSS feeds or short hackathon listings),
    # compose a crisp factual sentence from the verified metadata fields.
    if len(summary) < 75:
        cat_label = CATEGORY_LABELS.get(category, "event")
        mode_phrase = {
            "offline": "an in-person",
            "hybrid": "a hybrid",
            "online": "an online",
        }.get(mode, "an upcoming")
        parts = [f"{title} is {mode_phrase} {cat_label}"]
        if organizer and organizer.lower() not in title.lower():
            parts.append(f"hosted by {organizer}")
        if location_display and mode != "online":
            parts.append(f"in {location_display}")
        lead = " ".join(parts) + "."
        extras: list[str] = []
        if themes:
            clean_themes = [t for t in themes if t][:4]
            if clean_themes:
                extras.append(f"Focus areas include {', '.join(clean_themes)}.")
        if date_display:
            extras.append(f"Scheduled for {date_display}.")
        elif deadline_date:
            extras.append(f"Submission deadline is {_format_deadline_label(deadline_date)}.")
        if prize_text:
            extras.append(f"Prize pool: {prize_text}.")
        if team_size:
            extras.append(f"Team size: {team_size}.")

        if summary:
            summary = f"{lead} {summary}"
        else:
            summary = " ".join([lead] + extras[:2])

    final = _WS_RE.sub(" ", summary).strip()
    # Fix stray space before punctuation without collapsing ". .NET" into "..NET"
    final = re.sub(r"\s+([,;:!?])", r"\1", final)
    final = re.sub(r"(?<!\.)\s+\.(?!\w)", ".", final)
    final = re.sub(r"\(\s*\)", "", final)
    final = re.sub(r"\(\s+", "(", final)
    final = re.sub(r"\s+\)", ")", final)
    final = final.replace(" ,", ",")
    final = re.sub(r"\s*\(\s*$", "", final).strip()
    return _WS_RE.sub(" ", final).strip()


def build_highlights(
    *,
    mode: str,
    date_display: str = "",
    deadline_date: str | None = None,
    prize_text: str = "",
    team_size: str = "",
    is_paid: bool | None = None,
    fee_note: str = "",
    eligibility: list[str] | None = None,
    themes: list[str] | None = None,
    registrations_count: int | None = None,
) -> list[str]:
    """Build concise verified fact pills for the detail view."""
    facts: list[str] = []
    if mode == "offline":
        facts.append("In-person attendance")
    elif mode == "hybrid":
        facts.append("Hybrid (in-person + online)")
    elif mode == "online":
        facts.append("Online participation")

    if prize_text:
        facts.append(f"Prize: {prize_text}")
    if team_size:
        facts.append(f"Team size: {team_size}")
    if is_paid is False:
        facts.append("Free registration")
    elif is_paid is True:
        facts.append(f"Fee: {fee_note}" if fee_note else "Paid registration")
    if deadline_date:
        facts.append(f"Deadline: {_format_deadline_label(deadline_date)}")
    elif date_display:
        facts.append(f"Dates: {date_display}")
    if registrations_count and registrations_count > 0:
        facts.append(f"{registrations_count:,} registered")
    if eligibility:
        facts.append(f"Eligible: {', '.join(eligibility[:3])}")
    if themes:
        facts.append(f"Tracks: {', '.join(themes[:4])}")
    return facts[:8]
