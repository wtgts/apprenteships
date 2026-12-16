"""Checks that an advert link still leads to a live apprenticeship advert.

Every advert shown in the report or sent as an alert is opened and checked:
  live        - the page loads and nothing says it has closed
  closed      - the page says applications have closed, or its closing date has passed
  gone        - page not found, or the link now redirects to a search/home page
  unreachable - the site couldn't be reached or refused the check (kept, marked "not checked")

Results are cached: closed/gone are permanent, live results are re-checked about once a day.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests

from .http import BROWSER_UA, _looks_js_only
from .sources.base import employer_from_text, find_closing_dates, html_to_text, job_posting, parse_text_date

log = logging.getLogger(__name__)

# Wording that only appears on an advert once it has closed. Safe to look for anywhere in the advert.
STRONG_CLOSED = re.compile(
    r"you can no longer apply for this (?:apprenticeship|job|vacancy)"
    r"|this (?:job|vacancy|advert|apprenticeship|role|position|opportunity) (?:has|is) (?:now )?(?:closed|expired)"
    r"|this (?:job|vacancy|advert|role|position) is no longer (?:available|advertised|live)"
    r"|(?:job|vacancy|advert|listing) has expired"
    r"|the closing date for this (?:job|vacancy|role|apprenticeship|advert) has passed",
    re.I)

# Wording that usually means closed, but could also describe another intake, so it is
# only trusted near the top of the advert (page title, banner, first lines).
HEAD_CLOSED = re.compile(
    r"no longer (?:accepting|taking|receiving) applications"
    r"|applications (?:for this (?:role|vacancy|position|apprenticeship|job|programme) )?(?:are|have) (?:now )?closed"
    r"|(?:this|the) (?:role|position|vacancy) has (?:now )?been filled"
    r"|(?:job|vacancy|page) (?:not found|no longer exists)"
    r"|sorry,? (?:this|the) (?:job|vacancy|role|page) (?:is no longer|has been|could not)"
    r"|deadline has passed"
    r"|(?:sign up|register) to (?:hear|be (?:the first to know|notified)|find out)(?: first)? when (?:we|applications|it) (?:re)?open",
    re.I)

# A page that loads but only shows an error or a bot check. Not proof the advert has gone,
# so it's reported as "couldn't check" and tried again next scan.
ERROR_TITLE = re.compile(r"\b(?:error|something went wrong|temporarily unavailable|access denied|just a moment|"
                         r"attention required|service unavailable)\b", re.I)
ERROR_TEXT = re.compile(r"an error (?:has )?occurred|something went wrong|please try again later"
                        r"|checking (?:if the site connection is secure|your browser)", re.I)
CLOSED_ON = re.compile(r"closed on ([^.\n]{6,40})", re.I)
# a job board's search results, e.g. "Apprentice Electrician Jobs in Bristol - Updated Daily"
LISTING_TITLE = re.compile(r"\bjobs? in [A-Z][\w ,'&-]{1,40}?(?:\s*[-|–]\s*updated daily|\s*[-|–]\s*\d[\d,]* jobs?\b)"
                           r"|\bjob vacancies (?:in )?[A-Z]", re.I)

LISTING_PATH = re.compile(
    r"(?:^|/)(?:search|jobs|vacancies|apprenticeships|careers|opportunities|results|404|not-?found|error|expired)(?:/|$)"
    r"|[?&](?:q|query|keywords|searchTerm)=", re.I)


@dataclass
class LinkStatus:
    state: str                      # live | closed | gone | unreachable
    reason: str = ""
    checked: str = ""
    final_url: str = ""
    closing_date: Optional[str] = None
    employer: str = ""
    title: str = ""
    text: str = field(default="", repr=False)   # page text (not cached) for adverts found by title only

    @property
    def available(self) -> bool:
        """True unless we know for sure the advert has gone."""
        return self.state not in ("closed", "gone")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d.pop("text", None)
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "LinkStatus":
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__ if k in d})


def closed_reason(text: str, head_only: bool = False) -> str:
    """The closed wording found, or ''. Searches the whole text for unmistakable wording,
    and only the first part (or all of it if head_only) for the weaker wording."""
    text = text or ""
    m = STRONG_CLOSED.search(text)
    if m:
        return m.group(0)
    m = HEAD_CLOSED.search(text if head_only else text[:2500])
    return m.group(0) if m else ""


def _redirected_to_listing(orig: str, final: str) -> bool:
    o, f = urlparse(orig), urlparse(final)
    if o.netloc.lower().removeprefix("www.") != f.netloc.lower().removeprefix("www."):
        return False                 # sent to the employer's application system - fine
    if f.path.rstrip("/") == o.path.rstrip("/") and f.query == o.query:
        return False
    if f.path.strip("/") == "":
        return True                  # dumped on the home page
    return bool(LISTING_PATH.search(f"{f.path}?{f.query}")) and not LISTING_PATH.search(f"{o.path}?{o.query}")


def check(fetcher, url: str, today: Optional[date] = None) -> LinkStatus:
    """Open one advert link and decide whether it's still live."""
    today = today or date.today()
    ts = datetime.now().replace(microsecond=0).isoformat()
    if not url or not url.startswith(("http://", "https://")):
        return LinkStatus("gone", "no web link", ts)
    try:
        r = fetcher.get(url, headers={"User-Agent": BROWSER_UA}, allow_redirects=True)
    except requests.RequestException as e:
        return LinkStatus("unreachable", f"couldn't reach the site ({e.__class__.__name__})", ts)
    final = getattr(r, "url", "") or url
    code = getattr(r, "status_code", 200)
    if code in (404, 410):
        return LinkStatus("gone", f"advert page not found (HTTP {code})", ts, final)
    if code >= 400:
        return LinkStatus("unreachable", f"site refused the check (HTTP {code})", ts, final)
    if _redirected_to_listing(url, final):
        return LinkStatus("gone", f"advert removed - link now goes to {final}", ts, final)

    page = r.text or ""
    if _looks_js_only(page):
        try:
            rendered = fetcher.render(url)
        except Exception:
            rendered = None
        page = rendered or page
    facts = job_posting(page)
    text = html_to_text(page)
    title_m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    page_title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    if ERROR_TITLE.search(page_title) or ERROR_TEXT.search(text[:600]):
        return LinkStatus("unreachable", "site showed an error page instead of the advert - try the link later",
                          ts, final)
    if LISTING_TITLE.search(page_title) and not facts.get("title"):
        return LinkStatus("gone", "link is a page of search results, not one advert", ts, final)
    why = closed_reason(f"{page_title}\n{text[:2500]}", head_only=True) or closed_reason(text)
    if why:
        m = CLOSED_ON.search(text)
        closed_on = parse_text_date(m.group(1)) if m else None
        return LinkStatus("closed", f"advert says “{why}”" + (f" (closed {closed_on})" if closed_on else ""),
                          ts, final, closed_on, employer=facts.get("employer", ""))
    closing = facts.get("closing_date")
    if not closing:
        # Information pages often list old rounds too: any date still to come wins.
        dates = find_closing_dates(text)
        future = sorted(d for d in dates if d >= today.isoformat())
        closing = future[0] if future else (max(dates) if dates else None)
    if closing and closing < today.isoformat():
        return LinkStatus("closed", f"closing date {closing} has passed", ts, final, closing,
                          facts.get("employer", ""))
    employer = facts.get("employer") or employer_from_text(text)
    reason = "advert is live" + (f", closes {closing}" if closing else "")
    if len(text) < 200:
        reason = "page loads, but its contents need JavaScript to read"
    return LinkStatus("live", reason, ts, final, closing, employer, facts.get("title") or page_title, text[:30000])


class LinkChecker:
    """Checks links with a per-run budget, using the database as a cache."""

    def __init__(self, fetcher, store=None, max_checks: int = 80, recheck_hours: float = 20):
        self.fetcher, self.store = fetcher, store
        self.max_checks, self.recheck_hours = max_checks, recheck_hours
        self.checked = 0
        self.counts: Dict[str, int] = {}
        self.bad_hosts: Dict[str, str] = {}     # sites that couldn't be reached this run

    def cached(self, url: str) -> Optional[LinkStatus]:
        data = self.store.get_link(url) if self.store else None
        return LinkStatus.from_dict(data) if data and data.get("state") else None

    def status(self, url: str) -> Optional[LinkStatus]:
        """Current status of a link: from the cache if fresh, else checked now (within budget)."""
        old = self.cached(url)
        if old and old.state in ("closed", "gone"):
            return old                                    # closed adverts don't reopen
        if old and old.state == "live" and old.checked:
            try:
                age = datetime.now() - datetime.fromisoformat(old.checked)
                if age < timedelta(hours=self.recheck_hours):
                    return old
            except ValueError:
                pass
        if self.checked >= self.max_checks:
            return old
        host = urlparse(url).netloc.lower()
        if host in self.bad_hosts:                        # don't wait on a dead site again
            return old or LinkStatus("unreachable", self.bad_hosts[host],
                                     datetime.now().replace(microsecond=0).isoformat())
        self.checked += 1
        st = check(self.fetcher, url)
        if st.state == "unreachable" and "couldn't reach" in st.reason:
            self.bad_hosts[host] = st.reason
        self.counts[st.state] = self.counts.get(st.state, 0) + 1
        if self.store:
            extra = self.store.get_link(url) or {}
            self.store.set_link(url, dict(extra, **st.to_dict()))
        log.debug("link %s -> %s (%s)", url, st.state, st.reason)
        return st

    def summary(self) -> str:
        if not self.checked:
            return "no links needed checking"
        parts = [f"{n} {k}" for k, n in sorted(self.counts.items())]
        return f"checked {self.checked} advert links: " + ", ".join(parts)
