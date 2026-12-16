"""Job boards with free official APIs: NHS Jobs, Reed, Adzuna and Jooble.

These catch apprenticeships employers post on general job sites instead of
(or as well as) Find an Apprenticeship.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from typing import Dict, List

from ..models import Opportunity
from ..region import find_postcodes
from .base import Context, SourceResult, clean, parse_date, strip_html

log = logging.getLogger(__name__)


def _keywords(ctx: Context, name: str, default: List[str]) -> List[str]:
    return ctx.src(name).get("keywords") or default


DEFAULT_KEYWORDS = ["degree apprenticeship", "level 5 apprenticeship", "higher apprenticeship",
                    "level 6 apprenticeship", "level 7 apprenticeship"]


def _towns(ctx: Context) -> List[Dict]:
    return ctx.config["region"]["search_centres"]


# ---------------------------------------------------------------- NHS Jobs
def fetch_nhs(ctx: Context) -> SourceResult:
    """NHS Jobs public XML search (https://www.jobs.nhs.uk/api/v1/search_xml).
    No key needed. Mostly health roles, but NHS trusts also run finance, project
    management and Chartered Manager degree apprenticeships."""
    res = SourceResult("nhs_jobs")
    if not ctx.src("nhs_jobs").get("enabled", True):
        res.status = "skipped"
        return res
    seen: Dict[str, Opportunity] = {}
    centres = ctx.src("nhs_jobs").get("locations") or ["Bristol", "Exeter", "Plymouth", "Truro",
                                                         "Taunton", "Gloucester", "Swindon",
                                                         "Bournemouth", "Salisbury"]
    for kw in _keywords(ctx, "nhs_jobs", ["degree apprenticeship", "apprentice level 5", "apprentice level 6",
                                          "apprentice level 7"]):
        for loc in centres:
            params = {"keyword": kw, "location": loc, "distance": 30, "limit": 100}
            r = ctx.fetcher.get("https://www.jobs.nhs.uk/api/v1/search_xml", params=params)
            if r.status_code in (404, 410):
                res.status, res.message = "error", f"NHS Jobs XML endpoint returned {r.status_code}"
                return res
            r.raise_for_status()
            for item in _xml_items(r.text):
                title = item.get("title", "")
                if "apprentic" not in (title + item.get("description", "")).lower():
                    continue
                key = item.get("id") or item.get("reference") or item.get("url") or title
                url = item.get("url") or item.get("link") or ""
                loc_text = item.get("location") or item.get("locations") or loc
                seen.setdefault(key, Opportunity(
                    source="nhs_jobs", key=str(key), title=clean(title), url=url,
                    employer=clean(item.get("employer") or item.get("employername") or item.get("organisation")),
                    location=clean(loc_text), postcodes=find_postcodes(item.get("postcode", "") + " " + loc_text),
                    closing_date=parse_date(item.get("closingdate") or item.get("closedate")),
                    posted_date=parse_date(item.get("postdate") or item.get("posteddate")),
                    wage=clean(item.get("salary")),
                    summary=strip_html(item.get("description", ""))[:600],
                    text=strip_html(item.get("description", "")),
                ))
    res.opportunities = list(seen.values())
    res.message = f"{len(res.opportunities)} apprenticeship adverts"
    return res


def _xml_items(xml_text: str) -> List[Dict[str, str]]:
    """Generic: every element that has a <title>-like child becomes a dict of child tag -> text."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items = []
    for el in root.iter():
        children = list(el)
        if not children:
            continue
        # a list such as <locations><location>Dorchester, DT1 1XJ</location>...</locations> is joined with "; "
        tags = {c.tag.split("}")[-1].lower(): (c.text or "").strip()
                or "; ".join((g.text or "").strip() for g in c if (g.text or "").strip()) for c in children}
        if "title" in tags or "jobtitle" in tags:
            tags.setdefault("title", tags.get("jobtitle", ""))
            for k in list(tags):
                if k in ("joburl", "advertisementurl", "vacancyurl"):
                    tags["url"] = tags[k]
            items.append(tags)
    return items


# ---------------------------------------------------------------- Reed
def fetch_reed(ctx: Context) -> SourceResult:
    res = SourceResult("reed")
    key = ctx.secrets.get("REED_API_KEY")
    if not key:
        res.status, res.message = "skipped", "no REED_API_KEY (free from reed.co.uk/developers)"
        return res
    seen: Dict[str, Opportunity] = {}
    for kw in _keywords(ctx, "reed", DEFAULT_KEYWORDS):
        for c in _towns(ctx):
            params = {"keywords": kw, "locationName": c["name"].split(",")[0],
                      "distanceFromLocation": c["miles"], "resultsToTake": 100}
            r = ctx.fetcher.get("https://www.reed.co.uk/api/1.0/search", params=params, auth=(key, ""))
            if r.status_code == 401:
                res.status, res.message = "error", "Reed API key rejected"
                return res
            r.raise_for_status()
            for j in r.json().get("results", []):
                jid = str(j.get("jobId"))
                if jid in seen:
                    continue
                seen[jid] = Opportunity(
                    source="reed", key=jid, title=clean(j.get("jobTitle")),
                    url=j.get("jobUrl") or f"https://www.reed.co.uk/jobs/{jid}",
                    employer=clean(j.get("employerName")), location=clean(j.get("locationName")),
                    closing_date=parse_date(j.get("expirationDate")), posted_date=parse_date(j.get("date")),
                    wage=" - ".join(str(x) for x in (j.get("minimumSalary"), j.get("maximumSalary")) if x),
                    summary=strip_html(j.get("jobDescription"))[:600], text=strip_html(j.get("jobDescription")),
                    needs_details=True,
                )
    # full description for new adverts
    budget = int(ctx.src("reed").get("max_detail_fetches", 60))
    for opp in seen.values():
        if budget <= 0:
            break
        if ctx.is_new(opp.uid) and "apprentic" in opp.title.lower():
            try:
                r = ctx.fetcher.get(f"https://www.reed.co.uk/api/1.0/jobs/{opp.key}", auth=(key, ""))
                if r.ok:
                    opp.text = strip_html(r.json().get("jobDescription")) or opp.text
            except Exception:
                pass
            budget -= 1
    res.opportunities = [o for o in seen.values() if "apprentic" in (o.title + o.text).lower()]
    res.message = f"{len(res.opportunities)} apprenticeship adverts"
    return res


# ---------------------------------------------------------------- Adzuna
def fetch_adzuna(ctx: Context) -> SourceResult:
    res = SourceResult("adzuna")
    app_id, app_key = ctx.secrets.get("ADZUNA_APP_ID"), ctx.secrets.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        res.status, res.message = "skipped", "no ADZUNA_APP_ID / ADZUNA_APP_KEY (free from developer.adzuna.com)"
        return res
    seen: Dict[str, Opportunity] = {}
    for kw in _keywords(ctx, "adzuna", DEFAULT_KEYWORDS):
        for c in _towns(ctx):
            params = {"app_id": app_id, "app_key": app_key, "what": kw, "where": c["name"].split(",")[0],
                      "distance": int(c["miles"] * 1.609), "results_per_page": 50,
                      "max_days_old": 60, "content-type": "application/json"}
            r = ctx.fetcher.get("https://api.adzuna.com/v1/api/jobs/gb/search/1", params=params)
            if r.status_code in (401, 403):
                res.status, res.message = "error", "Adzuna credentials rejected"
                return res
            r.raise_for_status()
            for j in r.json().get("results", []):
                jid = str(j.get("id"))
                if jid in seen:
                    continue
                loc = j.get("location") or {}
                area = loc.get("area") or []
                coords = [(j["latitude"], j["longitude"])] if j.get("latitude") and j.get("longitude") else []
                seen[jid] = Opportunity(
                    source="adzuna", key=jid, title=clean(strip_html(j.get("title"))),
                    url=j.get("redirect_url", ""), employer=clean((j.get("company") or {}).get("display_name")),
                    location=clean(", ".join(area[1:]) or loc.get("display_name")), coords=coords,
                    posted_date=parse_date(j.get("created")),
                    wage=str(j.get("salary_min") or ""),
                    summary=strip_html(j.get("description"))[:600], text=strip_html(j.get("description")),
                )
    res.opportunities = [o for o in seen.values() if "apprentic" in (o.title + o.text).lower()]
    res.message = f"{len(res.opportunities)} apprenticeship adverts"
    return res


# ---------------------------------------------------------------- Jooble
def fetch_jooble(ctx: Context) -> SourceResult:
    res = SourceResult("jooble")
    key = ctx.secrets.get("JOOBLE_API_KEY")
    if not key:
        res.status, res.message = "skipped", "no JOOBLE_API_KEY (free from jooble.org/api/about)"
        return res
    seen: Dict[str, Opportunity] = {}
    for kw in _keywords(ctx, "jooble", DEFAULT_KEYWORDS):
        for c in _towns(ctx):
            body = {"keywords": kw, "location": c["name"].split(",")[0], "radius": str(int(c["miles"] * 1.609))}
            r = ctx.fetcher.post(f"https://jooble.org/api/{key}", json=body)
            if r.status_code in (401, 403):
                res.status, res.message = "error", "Jooble key rejected"
                return res
            r.raise_for_status()
            for j in r.json().get("jobs", []):
                jid = str(j.get("id") or j.get("link"))
                if jid in seen:
                    continue
                seen[jid] = Opportunity(
                    source="jooble", key=jid, title=clean(strip_html(j.get("title"))), url=j.get("link", ""),
                    employer=clean(j.get("company")), location=clean(j.get("location")),
                    posted_date=parse_date(j.get("updated")), wage=clean(j.get("salary")),
                    summary=strip_html(j.get("snippet"))[:600], text=strip_html(j.get("snippet")),
                )
    res.opportunities = [o for o in seen.values() if "apprentic" in (o.title + o.text).lower()]
    res.message = f"{len(res.opportunities)} apprenticeship adverts"
    return res
