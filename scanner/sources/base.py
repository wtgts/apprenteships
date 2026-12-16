"""Shared helpers for sources."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from ..http import Fetcher
from ..models import Opportunity, WatchAlert

log = logging.getLogger(__name__)

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9


@dataclass
class SourceResult:
    name: str
    status: str = "ok"            # ok | skipped | error
    message: str = ""
    opportunities: List[Opportunity] = field(default_factory=list)
    alerts: List[WatchAlert] = field(default_factory=list)


class Context:
    """Everything a source needs: config, secrets, the fetcher and the store."""

    def __init__(self, config: Dict[str, Any], fetcher: Fetcher, store=None):
        self.config = config
        self.fetcher = fetcher
        self.store = store

    @property
    def secrets(self) -> Dict[str, str]:
        return self.config.get("_secrets", {})

    def src(self, name: str) -> Dict[str, Any]:
        return (self.config.get("sources") or {}).get(name) or {}

    def is_new(self, uid: str) -> bool:
        """True if this advert's details haven't been read and saved yet."""
        return self.store is None or self.store.needs_fetch(uid)


def parse_date(value: Any) -> Optional[str]:
    """Return an ISO date (YYYY-MM-DD) from many formats, or None."""
    if not value:
        return None
    s = str(value).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    return parse_text_date(s)


def parse_text_date(s: str, today: Optional[date] = None) -> Optional[str]:
    """'Friday 6 January 2027', '6th Jan 2027', 'Closes in 12 days', 'Closes today'."""
    today = today or date.today()
    low = s.lower()
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\.?,?\s+(\d{4})", low)
    if m and m.group(2) in MONTHS:
        try:
            return date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))).isoformat()
        except ValueError:
            pass
    m = re.search(r"([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", low)
    if m and m.group(1) in MONTHS:
        try:
            return date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2))).isoformat()
        except ValueError:
            pass
    m = re.search(r"in\s+(\d{1,3})\s+days?", low)
    if m:
        return (today + timedelta(days=int(m.group(1)))).isoformat()
    if "closes today" in low:
        return today.isoformat()
    if "closes tomorrow" in low:
        return (today + timedelta(days=1)).isoformat()
    return None


CLOSING_RE = re.compile(
    r"(?:closing date|closes?(?: on)?|closed on|application deadline|deadline(?: for applications)?|apply by"
    r"|applications close|open for applications (?:from [^.\n]{3,40}? )?(?:to|until)|(?:is|are) open until)"
    r"\s*[:\-–]?\s*(?=((?:[^\n]|\n(?!\s*\n)){3,80}))",   # look ahead so a second "closing date" right after is still read
    re.I,
)
START_RE = re.compile(r"(?:start date|starts? on|possible start date|expected start)\s*[:\-–]?\s*([^\n]{3,50})", re.I)


def find_closing_date(text: str) -> Optional[str]:
    for m in CLOSING_RE.finditer(text or ""):
        d = parse_text_date(m.group(1))
        if d:
            return d
    return None


def find_closing_dates(text: str) -> list:
    """Every closing date mentioned, in page order. Information pages often list past rounds
    ("applications closed on 14 February 2023") as well as the current one."""
    out = []
    for m in CLOSING_RE.finditer(text or ""):
        d = parse_text_date(m.group(1))
        if d and d not in out:
            out.append(d)
    return out


def find_start_date(text: str) -> Optional[str]:
    for m in START_RE.finditer(text or ""):
        d = parse_text_date(m.group(1))
        if d:
            return d
    return None


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "form", "iframe"]):
        tag.decompose()
    for tag in soup.select('[id*="cookie" i], [class*="cookie" i], [aria-label*="cookie" i]'):
        tag.decompose()
    text = soup.get_text("\n")
    lines = [re.sub(r"[ \t ]+", " ", l).strip() for l in text.splitlines()]
    out, blank = [], False
    for l in lines:
        if not l:
            if not blank:
                out.append("")
            blank = True
            continue
        out.append(l)
        blank = False
    return "\n".join(out).strip()


# acronyms kept in capitals when a company name is written all in capitals
KEEP_UPPER = {"NHS", "UK", "LLP", "PLC", "LTD", "BBC", "BT", "EDF", "SSE", "HSBC", "KPMG", "PWC", "EY", "BDO",
              "RSM", "GCHQ", "MOD", "HMRC", "DWP", "ONS", "CGI", "AWE", "BAE", "GKN", "IBM", "DE&S", "UKHO", "CIC"}


def tidy_company(name: str) -> str:
    """'LAING O'ROURKE SERVICES LIMITED' -> 'Laing O'Rourke Services Limited' (names in normal case are kept)."""
    if not name or not name.isupper() or len(name) <= 5:
        return name
    name = re.sub(r"\bP\.?\s?L\.?\s?C\b\.?", "PLC", name)
    out = []
    for w in name.split():
        core = w.strip("(),.")
        if core in KEEP_UPPER or (len(core) <= 3 and not re.search(r"[AEIOUY]", core)):
            out.append(w)
        else:
            out.append(re.sub(r"[A-Z]+", lambda m: m.group(0).capitalize(), w))
    return " ".join(out)


def clean(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def strip_html(s: Any) -> str:
    if not s:
        return ""
    if "<" in str(s):
        return html_to_text(str(s))
    return str(s)


# ---------------------------------------------------------------- advert pages
# Most job sites embed the advert's key facts as schema.org "JobPosting" data for search
# engines: company, closing date, address. Reading that is more reliable than the text.
EMPLOYER_LABEL_RE = re.compile(
    r"^(?:employer|company|organisation|organization|hiring organi[sz]ation|employer name|recruiter)\s*[:\-–]?\s*$|"
    r"^(?:employer|company|organisation|organization|hiring organi[sz]ation|employer name)\s*[:\-–]\s*(?P<inline>.{2,80})$",
    re.I)


def _jsonld_objects(html: str) -> List[Any]:
    out: List[Any] = []
    for m in re.finditer(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html or "", re.I | re.S):
        raw = m.group(1).strip()
        try:
            data = json.loads(raw)
        except ValueError:
            try:
                data = json.loads(re.sub(r"[\x00-\x1f]", " ", raw))
            except ValueError:
                continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                out.append(d)
                if "@graph" in d:
                    stack.append(d["@graph"])
    return out


def job_posting(html: str) -> Dict[str, Any]:
    """Facts from a schema.org JobPosting block, if the page has one."""
    for d in _jsonld_objects(html):
        t = d.get("@type")
        types = t if isinstance(t, list) else [t]
        if "JobPosting" not in types:
            continue
        org = d.get("hiringOrganization") or {}
        employer = clean(org.get("name") if isinstance(org, dict) else org)
        locs = d.get("jobLocation") or []
        locs = locs if isinstance(locs, list) else [locs]
        places, postcodes = [], []
        for loc in locs:
            addr = (loc or {}).get("address") if isinstance(loc, dict) else None
            if isinstance(addr, dict):
                place = ", ".join(clean(addr.get(k)) for k in ("addressLocality", "addressRegion") if addr.get(k))
                if place:
                    places.append(place)
                if addr.get("postalCode"):
                    postcodes.append(clean(addr["postalCode"]).upper())
        return {
            "title": clean(d.get("title")),
            "employer": employer,
            "closing_date": parse_date(d.get("validThrough")),
            "posted_date": parse_date(d.get("datePosted")),
            "location": "; ".join(dict.fromkeys(places)),
            "postcodes": postcodes,
        }
    return {}


def employer_from_text(text: str) -> str:
    """Find 'Employer: X' / 'Company' followed by a name on the next line."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    for i, line in enumerate(lines[:400]):
        m = EMPLOYER_LABEL_RE.match(line)
        if not m:
            continue
        name = m.group("inline") or (lines[i + 1] if i + 1 < len(lines) else "")
        name = clean(name)
        if 2 <= len(name) <= 80 and not re.search(r"https?://|apprentic|vacanc|^(?:about|details|information)\b", name, re.I):
            return name
    return ""
