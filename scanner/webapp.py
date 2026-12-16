"""Builds the phone app in output/app/ after every scan.

The app is a web app you add to your iPhone's Home Screen from Safari. GitHub Pages hosts it (see
README), so it updates after every scan, works offline with the last results, and can show
notifications sent by the scanner (see notify.py, "webpush").

    output/app/index.html, app.js, app.css   the app (copied from scanner/app/)
    output/app/sw.js                         its service worker (offline copy + notifications)
    output/app/data.json                     this scan's results, read by the app
    output/app/report.html                   the full report
"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .evaluate import assess
from .sources.base import tidy_company
from .report import MONTH_NAMES

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "app"
SHOWN = ("match", "likely", "check")


def ad_id(url: str) -> str:
    """Short, stable id for an advert, shared by the app and the notifications."""
    return hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:12]


def _entry(a: Dict[str, Any]) -> str:
    req = a.get("requirements") or {}
    if req.get("min_ucas"):
        return f"{req['min_ucas']} UCAS"
    if req.get("no_alevels_needed"):
        return "GCSEs only"
    return "Grades not stated"


def _item(opp, a: Dict[str, Any], first_seen: str, note: str = "", fit_text: str = "") -> Dict[str, Any]:
    req = a.get("requirements") or {}
    link = (opp.extra or {}).get("link") or {}
    return {
        "id": ad_id(opp.url), "bucket": a.get("bucket"), "company": tidy_company(opp.employer or ""), "title": opp.title,
        "location": opp.location or "", "closes": (opp.closing_date or "")[:10], "start": (opp.start_date or "")[:10],
        "wage": opp.wage or "", "level": a.get("level") or opp.level, "url": opp.url, "source": opp.source,
        "also": (opp.extra or {}).get("also_on", []), "first_seen": first_seen,
        "entry": _entry(a), "fit": fit_text or ", ".join(h[5:] for h in a.get("highlights", []) if h.startswith("Fit: ")),
        "highlights": a.get("highlights", [])[:6], "reasons": a.get("reasons", []) if a.get("bucket") == "check" else [],
        "requirement": (req.get("ucas_evidence") or [""])[0][:300], "gcse": req.get("gcse_notes", [])[:3],
        "link": link.get("state", ""), "link_checked": str(link.get("checked", ""))[:10],
        "unconfirmed": bool((opp.extra or {}).get("unconfirmed")), "national": a.get("region") == "national",
        "note": note,
    }


def build_data(store, config: Dict[str, Any], summary: Dict[str, Any]) -> Dict[str, Any]:
    from .cli import lead_opportunity
    from .pipeline import _matches, load_leads, load_ruled_out

    root = Path(config["_root"])
    profile = config["profile"]
    today = date.today()
    stale_cutoff = (datetime.now() - timedelta(days=4)).isoformat()
    items: List[Dict[str, Any]] = []
    urls = set()
    ruled_out = [m for m, _ in load_ruled_out(root)]
    for opp, a, row in store.all():
        if a.get("bucket") not in SHOWN or row["last_seen"] < stale_cutoff:
            continue
        if any(_matches(m, opp.url) for m in ruled_out):      # ruled out since this advert was last assessed
            continue
        if opp.closing_date and opp.closing_date[:10] < today.isoformat():
            continue
        items.append(_item(opp, a, str(row["first_seen"] or "")[:19]))
        urls.add(opp.url)

    # researched adverts (data/leads.yaml) that the scan itself didn't find
    leads = summary.get("leads")
    if leads is None:
        leads = load_leads(root)
    notes = {}
    gone = []
    for l in leads:
        notes[l["url"]] = l
        closed = l["status"] == "closed" or (l["closes"] and l["closes"] < today.isoformat()) \
            or not l.get("available", True)
        if closed:
            gone.append({"company": l["company"], "title": l["role"], "url": l["url"],
                         "why": l.get("link_reason") or ("closed early" if l["status"] == "closed" else "closing date passed")})
            continue
        if l["url"] in urls:
            continue
        opp = lead_opportunity(l)
        if l.get("link_state"):
            opp.extra["link"] = {"state": l["link_state"], "checked": l.get("link_checked", "")}
        a = assess(opp, profile).to_dict()
        if a["bucket"] in SHOWN:
            items.append(_item(opp, a, "", l["note"], l["fit"]))
            urls.add(l["url"])
    for it in items:                       # researched notes, also for adverts the scan found itself
        l = notes.get(it["url"])
        if l and not it["note"]:
            it["note"] = l["note"]

    order = {"match": 0, "likely": 1, "check": 2}
    items.sort(key=lambda i: (order.get(i["bucket"], 3), i["closes"] or "9999", i["company"]))

    # employer watchlist: usual opening months and what each page says now
    wl_path = root / (config["sources"]["watchlist"].get("file") or "data/watchlist.yaml")
    wl = yaml.safe_load(wl_path.read_text(encoding="utf-8")) if wl_path.exists() else []
    pages = dict(store.pages())
    next_months = [((today.month - 1 + i) % 12) + 1 for i in range(3)]
    watch, upcoming = [], []
    for e in wl or []:
        if not isinstance(e, dict) or e.get("disabled"):
            continue
        st = pages.get(e.get("url"), {})
        months = [int(m) for m in e.get("opens") or []]
        w = {"name": e.get("name", ""), "url": e.get("url", ""), "status": st.get("status", "not checked"),
             "changed": str(st.get("status_changed", ""))[:10], "locations": e.get("locations", ""),
             "programmes": e.get("programmes", ""), "entry": e.get("entry", ""),
             "opens": ", ".join(MONTH_NAMES[m] for m in months)}
        watch.append(w)
        if any(m in next_months for m in months):
            upcoming.append(w)

    counts = {b: sum(1 for i in items if i["bucket"] == b) for b in SHOWN}
    return {
        "v": 1,
        "generated": datetime.now().replace(microsecond=0).isoformat(),
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "profile": {"levels": profile["levels"], "max_ucas": profile["max_ucas_points"], "a_levels": profile["a_levels"]},
        "counts": counts, "new": summary.get("new", 0),
        "items": items, "gone": gone, "upcoming": upcoming, "watch": watch,
        "sources": summary.get("sources", []), "quick": bool(summary.get("quick")),
        "push": summary.get("push") or {},
    }


def write_app(store, config: Dict[str, Any], summary: Dict[str, Any], out_dir: Path,
              report_path: Optional[Path] = None) -> Path:
    """Copy the app into out_dir and write this scan's data.json next to it."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(STATIC, out_dir, ignore=shutil.ignore_patterns("*.svg.src", "README*"))
    # a new version number whenever the app's own files change, so phones pick up the update
    digest = hashlib.sha1()
    for f in sorted(p for p in STATIC.rglob("*") if p.is_file()):
        digest.update(f.read_bytes())
    sw = out_dir / "sw.js"
    sw.write_text(sw.read_text(encoding="utf-8").replace("__VERSION__", digest.hexdigest()[:10]), encoding="utf-8")
    data = build_data(store, config, summary)
    (out_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if report_path and Path(report_path).exists():
        shutil.copy(report_path, out_dir / "report.html")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")   # GitHub Pages: serve files as they are
    return out_dir / "index.html"
