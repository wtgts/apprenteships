"""GOV.UK Find an Apprenticeship - the official national vacancy database.

Two ways in:
  * faa_api      - the free "Display Advert API" (needs a key from
                   https://developer.apprenticeships.education.gov.uk). Most reliable.
                   It can also pull in NHS Jobs and Civil Service Jobs apprenticeships.
  * faa_website  - reads the public search pages (filtered to your levels) with no key.
                   Used automatically when you have no API key, or as a backup.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

from ..models import Opportunity
from ..region import find_postcodes
from .base import (Context, SourceResult, clean, find_closing_date, find_start_date,
                   html_to_text, parse_date, strip_html)

log = logging.getLogger(__name__)

API_BASE = "https://api.apprenticeships.education.gov.uk/vacancies"
WEB_BASE = "https://www.findapprenticeship.service.gov.uk"
FAA_REF_RE = re.compile(r"/apprenticeship/(?:reference/)?(?:VAC)?(\d{8,12})", re.I)


# --------------------------------------------------------------------- API
def _api_headers(key: str, extra_sources: bool) -> Dict[str, str]:
    h = {"Ocp-Apim-Subscription-Key": key, "X-Version": "2", "Accept": "application/json"}
    if extra_sources:
        h["AdditionalDataSources"] = "Nhs,Csj"
    return h


WAGE_TYPES = {
    "NationalMinimumWageForApprentices": "Apprentice minimum wage",
    "NationalMinimumWage": "National Minimum Wage",
    "CompetitiveSalary": "Competitive salary",
}


def _wage_text(w: Dict[str, Any]) -> str:
    amount, unit = w.get("wageAmount"), str(w.get("wageUnit") or "")
    if amount:
        try:
            txt = f"£{float(amount):,.0f}"
        except (TypeError, ValueError):
            txt = str(amount)
        if unit and unit != "Unspecified":
            txt += " " + unit.lower().replace("annually", "a year").replace("weekly", "a week").replace("monthly", "a month")
        return txt
    wt = str(w.get("wageType") or "")
    return WAGE_TYPES.get(wt, re.sub(r"(?<!^)(?=[A-Z])", " ", wt)).strip()


def _vacancy_to_opp(v: Dict[str, Any]) -> Opportunity:
    course = v.get("course") or {}
    addresses = v.get("addresses") or ([v["address"]] if v.get("address") else [])
    postcodes, coords, towns = [], [], []
    for a in addresses:
        if not a:
            continue
        if a.get("postcode"):
            postcodes.append(a["postcode"].upper())
        if a.get("latitude") and a.get("longitude"):
            coords.append((float(a["latitude"]), float(a["longitude"])))
        town = a.get("addressLine4") or a.get("addressLine3") or a.get("addressLine2")
        if town:
            towns.append(town)
    wage_txt = _wage_text(v.get("wage") or {})
    ref = str(v.get("vacancyReference") or "").replace("VAC", "")
    level = course.get("level") or None
    text_parts = [v.get("description"), v.get("fullDescription"), v.get("employerDescription"),
                  v.get("trainingDescription"), v.get("additionalTrainingDescription"),
                  v.get("outcomeDescription"), v.get("thingsToConsider"),
                  "Skills: " + ", ".join(v.get("skills") or []) if v.get("skills") else "",
                  v.get("isNationalVacancyDetails")]
    return Opportunity(
        source="faa_api",
        key=ref or v.get("vacancyUrl", ""),
        title=clean(v.get("title")),
        url=v.get("vacancyUrl") or (f"{WEB_BASE}/apprenticeship/VAC{ref}" if ref else ""),
        employer=clean(v.get("employerName")),
        location=", ".join(dict.fromkeys(towns + postcodes)),
        postcodes=postcodes,
        coords=coords,
        level=int(level) if level else None,
        course=clean(course.get("title")),
        route=clean(course.get("route")),
        closing_date=parse_date(v.get("closingDate")),
        start_date=parse_date(v.get("startDate")),
        posted_date=parse_date(v.get("postedDate")),
        wage=wage_txt,
        summary=strip_html(v.get("description"))[:600],
        text="\n".join(strip_html(t) for t in text_parts if t),
        qualifications=[{k: str(q.get(k) or "") for k in ("qualificationType", "subject", "grade", "weighting")}
                        for q in (v.get("qualifications") or [])],
        national=bool(v.get("isNationalVacancy")),
        needs_details=not v.get("qualifications") and not v.get("fullDescription"),
        extra={"provider": v.get("providerName"), "apply_url": v.get("applicationUrl"),
               "level_name": v.get("apprenticeshipLevel"), "lars": course.get("larsCode")},
    )


def fetch_api(ctx: Context) -> SourceResult:
    res = SourceResult("faa_api")
    key = ctx.secrets.get("FAA_API_KEY")
    if not key:
        res.status, res.message = "skipped", "no FAA_API_KEY (website fallback used instead)"
        return res
    cfg = ctx.src("faa_api")
    extra = bool(cfg.get("include_nhs_and_civil_service", True))
    levels = set(ctx.config["profile"].get("levels", [5, 6, 7]))
    centres = ctx.config["region"]["search_centres"]
    seen: Dict[str, Opportunity] = {}
    total_seen = 0
    for c in centres:
        page, pages = 1, 1
        while page <= pages and page <= int(cfg.get("max_pages_per_centre", 40)):
            params = {"Lat": c["lat"], "Lon": c["lon"], "DistanceInMiles": c["miles"],
                      "PageSize": 100, "PageNumber": page, "Sort": "AgeDesc"}
            r = ctx.fetcher.get(f"{API_BASE}/vacancy", params=params, headers=_api_headers(key, extra))
            if r.status_code == 400 and extra:
                log.info("API rejected NHS/Civil Service data option; retrying without it")
                extra = False
                continue
            if r.status_code == 401:
                res.status, res.message = "error", "API key rejected (401). Check FAA_API_KEY."
                return res
            r.raise_for_status()
            data = r.json()
            pages = int(data.get("totalPages") or 1)
            for v in data.get("vacancies") or []:
                total_seen += 1
                opp = _vacancy_to_opp(v)
                lvl = opp.level
                # keep the levels wanted; keep unknown-level (NHS/CSJ adverts) for text checks
                if lvl and lvl not in levels:
                    continue
                seen.setdefault(opp.key, opp)
            page += 1

    # full details (qualifications, full text) for adverts we haven't stored yet
    detail_budget = int(cfg.get("max_detail_fetches", 150))
    for opp in seen.values():
        if detail_budget <= 0:
            break
        if not opp.needs_details or not ctx.is_new(opp.uid) or not opp.key.isdigit():
            continue
        try:
            r = ctx.fetcher.get(f"{API_BASE}/vacancy/{opp.key}", headers=_api_headers(key, False))
            if r.ok:
                full = _vacancy_to_opp(r.json())
                opp.text, opp.qualifications = full.text or opp.text, full.qualifications
                opp.needs_details = False
        except Exception as e:  # keep the summary version
            log.debug("detail fetch failed for %s: %s", opp.key, e)
        detail_budget -= 1

    res.opportunities = list(seen.values())
    res.message = f"{len(res.opportunities)} adverts at your levels (or level not given) from {total_seen} scanned"
    return res


# --------------------------------------------------------------------- website
def _container_text(a) -> str:
    node = a
    for _ in range(7):
        if node.parent is None:
            break
        node = node.parent
        t = node.get_text("\n", strip=True)
        if re.search(r"training course|closes|start date|wage", t, re.I) and len(t) < 2500:
            return t
    return a.get_text(" ", strip=True)


def _parse_listing(html: str, base_url: str) -> List[Opportunity]:
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        m = FAA_REF_RE.search(a["href"])
        if not m:
            continue
        ref = m.group(1)
        if ref in seen:
            continue
        seen.add(ref)
        title = clean(a.get_text(" "))
        block = _container_text(a)
        lines = [l for l in block.split("\n") if l.strip()]
        employer = ""
        if title in lines:
            i = lines.index(title)
            if i + 1 < len(lines):
                employer = lines[i + 1]
        lvl = re.search(r"\(level\s*(\d)\)", block, re.I)
        course = re.search(r"training course\s*\n?\s*([^\n]+)", block, re.I)
        pcs = find_postcodes(block)
        out.append(Opportunity(
            source="faa_web", key=ref, title=title,
            url=urljoin(base_url, a["href"]), employer=clean(employer),
            location=" ".join(l for l in lines if re.search(r"\([A-Z]{1,2}\d", l))[:120],
            postcodes=pcs, level=int(lvl.group(1)) if lvl else None,
            course=clean(course.group(1)) if course else "",
            closing_date=find_closing_date(block),
            start_date=find_start_date(block),
            summary=block[:600], needs_details=True,
        ))
    return out


def _enrich_web(ctx: Context, opp: Opportunity) -> None:
    r = ctx.fetcher.get(opp.url)
    if not r.ok:
        return
    text = html_to_text(r.text)
    opp.text = text[:20000]
    opp.closing_date = opp.closing_date or find_closing_date(text)
    opp.start_date = opp.start_date or find_start_date(text)
    if not opp.postcodes:
        opp.postcodes = find_postcodes(text)[:5]
    # "A Level in: Maths (grade B)" style lines -> structured qualifications
    for m in re.finditer(r"(A Level|UCAS points|BTEC|GCSE)s?\s+in:?\s*([^\n(]+?)\s*\(grade\s*([^)]+)\)", text, re.I):
        opp.qualifications.append({"qualificationType": m.group(1), "subject": m.group(2).strip(),
                                   "grade": m.group(3).strip(), "weighting": "Essential"})
    opp.needs_details = False


def fetch_website(ctx: Context, api_ok: bool) -> SourceResult:
    res = SourceResult("faa_website")
    cfg = ctx.src("faa_website")
    mode = str(cfg.get("enabled", "auto")).lower()
    if mode in ("false", "no", "off") or (mode == "auto" and api_ok):
        res.status, res.message = "skipped", "API results used instead" if api_ok else "disabled"
        return res
    levels = ctx.config["profile"].get("levels", [5, 6, 7])
    seen: Dict[str, Opportunity] = {}
    for c in ctx.config["region"]["search_centres"]:
        miles = min([d for d in (5, 10, 15, 20, 30, 40) if d >= c["miles"]] or [40])
        centre_refs: set = set()
        for page in range(1, int(cfg.get("max_pages_per_centre", 15)) + 1):
            q = [("location", c["name"]), ("distance", miles), ("sort", "AgeAsc"), ("pageNumber", page)]
            q += [("levelIds", l) for l in levels]
            url = f"{WEB_BASE}/apprenticeships?{urlencode(q)}"
            r = ctx.fetcher.get(url)
            if r.status_code == 404:
                break
            r.raise_for_status()
            items = _parse_listing(r.text, WEB_BASE)
            refs = {o.key for o in items}
            if not refs or refs <= centre_refs:   # empty page, or same page again = last page
                break
            centre_refs |= refs
            for o in items:
                if (o.level is None or o.level in levels) and o.key not in seen:
                    seen[o.key] = o
    budget = int(cfg.get("max_detail_fetches", 80))
    for opp in seen.values():
        if budget <= 0:
            break
        if ctx.is_new(opp.uid) and ctx.is_new(f"faa_api:{opp.key}"):
            try:
                _enrich_web(ctx, opp)
            except Exception as e:
                log.debug("detail page failed %s: %s", opp.url, e)
            budget -= 1
    res.opportunities = list(seen.values())
    res.message = f"{len(res.opportunities)} level {'/'.join(map(str, levels))} adverts"
    if not res.opportunities:
        res.message += " (if this stays at 0 the website layout may have changed; get a free API key)"
    return res
