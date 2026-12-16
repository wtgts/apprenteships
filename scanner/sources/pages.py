"""Web pages that have no API:

* listing pages  (data/pages.yaml)     - job boards, UCAS, university / college vacancy
                                          pages. New links to apprenticeship adverts are
                                          read and checked like any other advert.
* employer pages (data/watchlist.yaml) - early-careers pages of South West employers.
                                          The scanner tells you when one switches to
                                          "applications open", changes, or reaches the
                                          month it usually opens. This is how it catches
                                          up-and-coming schemes before they are advertised.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import yaml
from bs4 import BeautifulSoup

from ..linkcheck import ERROR_TEXT, ERROR_TITLE
from ..models import Opportunity, WatchAlert
from ..region import find_postcodes
from .base import (Context, SourceResult, clean, employer_from_text, find_closing_date,
                   find_start_date, html_to_text, job_posting)

log = logging.getLogger(__name__)

SKIP_HREF = re.compile(
    r"^(?:mailto:|tel:|javascript:|#)|/(?:login|log-in|sign-?in|sign-?up|register|account|privacy|"
    r"cookies?|terms|accessibility|contact|about|about-us|faqs?|help|sitemap|search|news|blog|events?|"
    r"advice|guides?|resources|parents|teachers|employers)(?:[/?#]|$)|"
    r"/(?:courses?|article|articles|forms?|stories|case-studies|people-culture)/|"
    r"/jobs/[\w-]+/in-[\w-]+/?(?:[?#]|$)|"        # job-board searches, e.g. totaljobs.com/jobs/<role>/in-bristol
    r"skillsengland\.education\.gov\.uk|instituteforapprenticeships\.org|"
    r"apprenticeships\.gov\.uk/(?:apprentices|employers|influencers)|"
    r"facebook\.com|twitter\.com|x\.com/|linkedin\.com/(?:company|shareArticle)|instagram\.com|"
    r"youtube\.com|tiktok\.com|\.pdf$",
    re.I,
)
# A category or filter link with a count, e.g. "Social care 28", "Bath 138 live roles" (not "Level 6")
CATEGORY_TEXT = re.compile(r"^(?!.*\blevel\s*\d+$)[A-Za-z][^\d]{1,60}?\s\d{1,3}(?:\s+(?:live )?(?:roles|jobs|vacancies)\b.*)?$", re.I)
# A whole link text that names a category of apprenticeships, e.g. "Finance Apprenticeships"
CATEGORY_NAME = re.compile(r"^[\w ,&'-]{0,40}\bapprenticeships$", re.I)
# Outlook "safe links" and similar wrappers hide the real address in a parameter
WRAPPED = re.compile(r"safelinks\.protection\.outlook\.com|^https?://(?:www\.)?google\.[a-z.]+/url", re.I)
GENERIC_TEXT = re.compile(
    r"^(?:read more|find out more|more info(?:rmation)?|view(?: job| details| vacancy| role)?|"
    r"apply(?: now| here| today)?|learn more|see more|details|click here|more|view all.*|"
    r"apprenticeships?|degree apprenticeships?|higher apprenticeships?|our apprenticeships|"
    r"apprenticeship vacancies|vacancies|current vacancies|jobs|careers|early careers|"
    r"school leavers?|students?|graduates?|next|previous|\d+)$",
    re.I,
)
INFO_TITLE = re.compile(
    r"^(?:about|what|how|why|when|who|guide|faqs?|types of|our approach|meet|stories|blog|news|"
    r"apprenticeship (?:levels|funding|guide|faqs?|week|stories|ambassador)|find out|learn about|discover|"
    r"view (?:more|our|all|the|latest)|see all|search all|tell us|parents|teachers|carers|applying to|benefits|university of|"
    r"current (?:\w+ )?vacancies|find an apprenticeship|at school or college|our programmes|(?:the )?application process|"
    r"(?:rate ?my ?placement|rate ?my ?apprenticeship))\b",
    re.I,
)
TRACKING = re.compile(r"^(?:utm_|gclid|fbclid|mc_|_ga|ref$|source$)", re.I)

OPEN_PHRASES = ["applications are open", "applications are now open", "applications now open",
                "now open", "apply now", "apply today", "currently recruiting", "now recruiting",
                "open for applications", "accepting applications", "start your application",
                "apply here", "vacancies are open", "applications open", "is open"]
CLOSED_PHRASES = ["applications are closed", "applications have closed", "applications closed",
                  "currently closed", "not currently recruiting", "no current vacancies",
                  "no vacancies", "closed for applications", "not recruiting", "recruitment is closed",
                  "has now closed", "have now closed", "no longer accepting", "scheme not available",
                  "is now closed", "are now closed"]
SOON_PHRASES = ["opening soon", "opens soon", "open soon", "register your interest",
                "register interest", "will open", "coming soon", "launching soon",
                "applications open in", "applications open from", "applications will",
                "opens in", "open in", "sign up for alerts", "job alert"]


def _load_yaml(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        log.warning("%s not found", path)
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return [d for d in data if isinstance(d, dict) and d.get("url") and not d.get("disabled")]


def is_error_page(html: str) -> bool:
    """The site answered, but with an error or bot-check page instead of its content."""
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
    title = clean(m.group(1)) if m else ""
    return bool(ERROR_TITLE.search(title) or ERROR_TEXT.search(html_to_text(html or "")[:600]))


def _unwrap(url: str) -> str:
    """https://eur03.safelinks.protection.outlook.com/?url=https%3A%2F%2F... -> the real address."""
    if WRAPPED.search(url):
        for k, v in parse_qsl(urlparse(url).query):
            if k.lower() in ("url", "q") and v.startswith("http"):
                return v
    return url


def normalise_url(url: str) -> str:
    p = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urlunparse((p.scheme, p.netloc.lower(), p.path.rstrip("/") or "/", "", urlencode(q), ""))


def _heading_for(a) -> str:
    node = a
    for _ in range(4):
        node = node.parent
        if node is None or len(node.find_all("a", href=True)) > 1:
            break
        h = node.find(["h1", "h2", "h3", "h4", "h5", "strong"])
        if h and h.get_text(strip=True):
            return clean(h.get_text(" "))
    return ""


def _block_text(a) -> str:
    """Text of the smallest container around the link that holds no other links
    (so one advert's details don't leak into its neighbours)."""
    node = a
    best = clean(a.get_text(" "))
    for _ in range(4):
        node = node.parent
        if node is None or len(node.find_all("a", href=True)) > 1:
            break
        t = node.get_text("\n", strip=True)
        if len(t) > 900:
            break
        best = t
    return best


def extract_links(html: str, base_url: str, keywords: List[str], link_pattern: Optional[str] = None
                  ) -> List[Tuple[str, str, str]]:
    """Return (url, title, block_text) for links that look like apprenticeship adverts."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    page_norm = normalise_url(base_url)
    kw = re.compile("|".join(re.escape(k) for k in keywords), re.I)
    pattern = re.compile(link_pattern, re.I) if link_pattern else None
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if SKIP_HREF.search(href):
            continue
        url = _unwrap(urljoin(base_url, href))
        if not url.startswith("http") or SKIP_HREF.search(url):
            continue
        norm = normalise_url(url)
        if norm == page_norm or norm in seen:
            continue
        text = clean(a.get_text(" ")) or clean(a.get("aria-label") or a.get("title") or "")
        if not text or GENERIC_TEXT.match(text):
            text = _heading_for(a) or text
        if pattern and not pattern.search(url):
            continue
        if not pattern and not (kw.search(text) or kw.search(href)):
            continue
        if len(text) < 8 or len(text) > 220 or GENERIC_TEXT.match(text) or INFO_TITLE.match(text) \
                or CATEGORY_TEXT.match(text) or CATEGORY_NAME.match(text):
            continue
        seen.add(norm)
        out.append((norm, text, _block_text(a)))
    return out


def _page_status(text: str) -> Tuple[str, List[str]]:
    """Classify an employer page: open | soon | closed | unknown, plus evidence lines."""
    low = text.lower()
    lines = [l.strip() for l in re.split(r"\n+|(?<=[.!?])\s+", text) if l.strip()]
    relevant = [l for l in lines if re.search(r"apprentic|degree|school leaver|applic|apply|deadline|clos|open", l, re.I)]
    soon = [p for p in SOON_PHRASES if p in low]
    scrubbed = low
    for p in SOON_PHRASES:
        scrubbed = scrubbed.replace(p, " ")
    opened = [p for p in OPEN_PHRASES if p in scrubbed]
    closed = [p for p in CLOSED_PHRASES if p in low]
    if opened and len(opened) >= len(closed):
        status = "open"
    elif closed and not soon:
        status = "closed"
    elif soon:
        status = "soon"
    elif closed:
        status = "closed"
    else:
        status = "unknown"
    evidence = [l for l in relevant if re.search(r"open|clos|deadline|register|202[6-9]", l, re.I)][:4]
    return status, evidence


def _fingerprint(text: str) -> str:
    lines = [l.strip().lower() for l in text.splitlines()]
    keep = [re.sub(r"\d+ (?:days?|hours?) ago", "", l) for l in lines
            if l and re.search(r"apprentic|degree|school leaver|applic|apply|deadline|clos|open|202[6-9]", l)]
    return hashlib.sha256("\n".join(keep).encode()).hexdigest()[:16]


def _opp_from_link(source: str, url: str, title: str, block: str, entry: Dict[str, Any]) -> Opportunity:
    return Opportunity(
        source=source, key=url, title=title, url=url,
        employer=entry.get("employer", "") if entry.get("employer") else "",
        location=entry.get("location_text", "") or "",
        postcodes=find_postcodes(block),
        summary=block[:600], text=block,
        closing_date=find_closing_date(block), start_date=find_start_date(block),
        region_hint=entry.get("region"),
        needs_details=True,
        extra={"found_on": entry.get("name")},
    )


def _follow(ctx: Context, opps: List[Opportunity], limit: int, render: str) -> None:
    done = 0
    for o in opps:
        if done >= limit:
            break
        if not ctx.is_new(o.uid):
            continue
        try:
            html = ctx.fetcher.get_html(o.url, render="never" if render == "never" else "auto", browser_ua=True)
            text = html_to_text(html)
            facts = job_posting(html)
            o.text = f"{o.text}\n{text[:20000]}"
            o.closing_date = o.closing_date or facts.get("closing_date") or find_closing_date(text)
            o.start_date = o.start_date or find_start_date(text)
            o.posted_date = o.posted_date or facts.get("posted_date")
            # company: from the advert's own data, else the employer whose page linked here,
            # else an "Employer: ..." line in the advert text
            o.employer = facts.get("employer") or o.employer or employer_from_text(text)
            if facts.get("location") and not o.location:
                o.location = facts["location"]
            if not o.postcodes:
                o.postcodes = (facts.get("postcodes") or find_postcodes(text))[:5]
            o.needs_details = False
        except Exception as e:
            log.debug("could not read %s: %s", o.url, e)
        done += 1


def fetch_listing_pages(ctx: Context) -> SourceResult:
    res = SourceResult("pages")
    cfg = ctx.src("pages")
    if not cfg.get("enabled", True):
        res.status = "skipped"
        return res
    entries = _load_yaml(Path(ctx.config["_root"]) / cfg.get("file", "data/pages.yaml"))
    ok, failed = 0, []
    for e in entries:
        render = e.get("render", "auto")
        try:
            html = ctx.fetcher.get_html(e["url"], render=render, browser_ua=True)
        except Exception as ex:
            failed.append(f"{e['name']} ({ex.__class__.__name__})")
            continue
        if render == "always" and ctx.fetcher.render_available is False:
            failed.append(f"{e['name']} (needs Playwright)")
            continue
        if is_error_page(html):
            failed.append(f"{e['name']} (site showed an error page)")
            continue
        links = extract_links(html, e["url"], e.get("keywords") or ["apprentic"], e.get("link_pattern"))
        opps = [_opp_from_link(f"page:{e['name']}", u, t, b, e) for u, t, b in links]
        _follow(ctx, opps, int(e.get("follow", cfg.get("follow_default", 8))), render)
        res.opportunities.extend(opps)
        ok += 1
    res.message = f"{ok}/{len(entries)} pages read, {len(res.opportunities)} advert links"
    if failed:
        res.message += f"; could not read {len(failed)}: " + ", ".join(failed[:8]) + \
            (f" and {len(failed) - 8} more" if len(failed) > 8 else "")
    return res


def fetch_watchlist(ctx: Context) -> SourceResult:
    res = SourceResult("watchlist")
    cfg = ctx.src("watchlist")
    if not cfg.get("enabled", True):
        res.status = "skipped"
        return res
    entries = _load_yaml(Path(ctx.config["_root"]) / cfg.get("file", "data/watchlist.yaml"))
    store = ctx.store
    today = date.today()
    first_run = store is not None and store.page_count() == 0
    ok, failed = 0, []
    for e in entries:
        url, name = e["url"], e["name"]
        prev = store.get_page(url) if store else None
        # reminder when we reach the month this scheme usually opens
        months = [int(m) for m in (e.get("opens") or [])]
        stamp = f"{today.year}-{today.month:02d}"
        if today.month in months and (not prev or prev.get("window_alert") != stamp):
            res.alerts.append(WatchAlert(name, url, "window",
                                         f"{name} usually opens applications around now - check it. "
                                         f"{e.get('programmes', '')}".strip()))
            if store:
                store.update_page(url, window_alert=stamp)
        try:
            html = ctx.fetcher.get_html(url, render=e.get("render", "auto"), browser_ua=True)
        except Exception as ex:
            failed.append(name)
            if store:
                store.update_page(url, name=name, status="error", error=str(ex)[:200])
            continue
        if is_error_page(html):           # don't compare an error page with last time's real page
            failed.append(f"{name} (error page)")
            if store:
                store.update_page(url, name=name, status="error", error="site showed an error page")
            continue
        ok += 1
        text = html_to_text(html)
        status, evidence = _page_status(text)
        fp = _fingerprint(text)
        if store:
            store.update_page(url, name=name, status=status, fingerprint=fp,
                              evidence="\n".join(evidence), error="")
        if prev and prev.get("status") not in (None, "error"):
            if status == "open" and prev.get("status") != "open":
                res.alerts.append(WatchAlert(name, url, "opened",
                                             f"{name}: page now looks OPEN for applications. " + " | ".join(evidence[:2]),
                                             status))
            elif fp != prev.get("fingerprint") and status in ("open", "soon"):
                res.alerts.append(WatchAlert(name, url, "changed",
                                             f"{name}: apprenticeship page updated ({status}). " + " | ".join(evidence[:2]),
                                             status))
        elif first_run and status == "open":
            res.alerts.append(WatchAlert(name, url, "opened", f"{name}: currently looks open. " + " | ".join(evidence[:1]), status))
        # specific roles linked from the employer page
        links = extract_links(html, url, e.get("keywords") or ["apprentic", "degree", "school leaver"], e.get("link_pattern"))
        entry = dict(e, region=e.get("region", "south_west" if e.get("sw_only") else None),
                     employer=e.get("employer") or name.split(" - ")[0].split(" – ")[0])
        opps = [_opp_from_link(f"watch:{name}", u, t, b, entry) for u, t, b in links]
        _follow(ctx, opps, int(e.get("follow", cfg.get("follow_default", 3))), e.get("render", "auto"))
        res.opportunities.extend(opps)
    res.message = f"{ok}/{len(entries)} employer pages read, {len(res.alerts)} alerts"
    if failed:
        res.message += f"; could not read {len(failed)}: " + ", ".join(failed[:10]) + \
            (f" and {len(failed) - 10} more" if len(failed) > 10 else "")
    return res
