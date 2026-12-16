"""One scan: fetch every source -> remove duplicates -> assess -> save -> notify -> report."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .evaluate import assess
import yaml

from .http import Fetcher
from .linkcheck import LinkChecker, LinkStatus
from .models import Assessment, Opportunity, WatchAlert
from .webapp import write_app
from .notify import Item, Notifier, alert_item, opp_item
from .report import write_report
from .sources import base, faa, jobboards, pages
from .store import Store, now

log = logging.getLogger(__name__)

# These come from live search results / APIs that only list open adverts, so their links
# don't need opening again. Everything else is checked before it is shown or sent.
TRUSTED_LIVE = {"faa_api", "faa_web", "nhs_jobs"}
PRIORITY = {"faa_api": 0, "faa_web": 1, "nhs_jobs": 2, "reed": 3, "adzuna": 4, "jooble": 5}
FAA_NUM = re.compile(r"(?:VAC|faa-VAC|/apprenticeship/(?:reference/)?(?:VAC)?)(\d{8,12})", re.I)


def dedupe_key(opp: Opportunity) -> str:
    if opp.source in ("faa_api", "faa_web") and opp.key.isdigit():
        return f"faa:{opp.key}"
    m = FAA_NUM.search(f"{opp.url} {opp.key}")
    if m:
        return f"faa:{m.group(1)}"
    norm = re.sub(r"[^a-z0-9]+", " ", f"{opp.title} | {opp.employer}".lower()).strip()
    return f"t:{norm[:160]}"


def _priority(opp: Opportunity) -> int:
    if opp.source in PRIORITY:
        return PRIORITY[opp.source]
    return 6 if opp.source.startswith("watch:") else 7


def _carry_forward(opp: Opportunity, old: Optional[Opportunity]) -> None:
    """Keep details read on an earlier scan (we don't re-download them every time)."""
    if old is None:
        return
    if len(old.text) > len(opp.text):
        opp.text = old.text
    if not opp.qualifications:
        opp.qualifications = old.qualifications
    for f in ("closing_date", "start_date", "employer", "location", "course", "route", "wage", "level"):
        if not getattr(opp, f) and getattr(old, f):
            setattr(opp, f, getattr(old, f))
    if not opp.postcodes:
        opp.postcodes = old.postcodes
    if not opp.coords:
        opp.coords = old.coords
    opp.needs_details = opp.needs_details and old.needs_details


def run_sources(ctx: base.Context, only: Optional[List[str]] = None) -> List[base.SourceResult]:
    results: List[base.SourceResult] = []

    def want(name: str) -> bool:
        return not only or name in only

    api_ok = False
    if want("faa_api"):
        r = _safe("faa_api", lambda: faa.fetch_api(ctx))
        results.append(r)
        api_ok = r.status == "ok" and bool(r.opportunities)
    if want("faa_website"):
        results.append(_safe("faa_website", lambda: faa.fetch_website(ctx, api_ok)))
    for name, fn in (("nhs_jobs", jobboards.fetch_nhs), ("reed", jobboards.fetch_reed),
                     ("adzuna", jobboards.fetch_adzuna), ("jooble", jobboards.fetch_jooble),
                     ("pages", pages.fetch_listing_pages), ("watchlist", pages.fetch_watchlist)):
        if want(name):
            results.append(_safe(name, lambda fn=fn: fn(ctx)))
    return results


def _safe(name: str, fn: Callable[[], base.SourceResult]) -> base.SourceResult:
    try:
        r = fn()
        log.info("%-12s %-7s %s", name, r.status, r.message)
        return r
    except Exception as e:
        log.warning("%s failed: %s", name, e)
        log.debug(traceback.format_exc())
        return base.SourceResult(name, status="error", message=f"{e.__class__.__name__}: {str(e)[:200]}")


def save_push_status(state_dir: Path, config: Dict[str, Any], latest: Dict[str, Any]) -> Dict[str, Any]:
    """Remember how the last phone notification went, so the app can show it (state/push_status.json)."""
    from .notify import parse_push_codes
    path = state_dir / "push_status.json"
    try:
        status = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        status = {}
    status.update({k: v for k, v in (latest or {}).items() if v is not None})
    codes = parse_push_codes(config.get("_secrets", {}).get("PUSH_SETUP", ""))
    status["devices"] = len(codes)
    status["configured"] = bool(codes)
    # lets the app tell whether GitHub has *this* phone's code (a hash, not the address itself)
    status["fingerprints"] = [hashlib.sha1(c["sub"]["endpoint"].encode()).hexdigest()[:10] for c in codes]
    state_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(status, indent=1), encoding="utf-8")
    return status


def load_ruled_out(root: Path) -> List[Tuple[str, str]]:
    """data/ruled_out.yaml: adverts checked by hand and ruled out -> [(part of the address, why)]."""
    path = root / "data" / "ruled_out.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else []
    except yaml.YAMLError as e:
        log.warning("data/ruled_out.yaml couldn't be read: %s", e)
        return []
    return [(str(r["match"]).strip(), str(r.get("why") or "ruled out after checking"))
            for r in raw or [] if isinstance(r, dict) and len(str(r.get("match") or "").strip()) >= 6]


def _matches(match: str, url: str) -> bool:
    """A ruled_out.yaml match: part of the address, or (ending in $) the end of the address exactly."""
    if match.endswith("$"):
        return url.rstrip("/").endswith(match[:-1].rstrip("/"))
    return match in url


def load_leads(root: Path) -> List[Dict[str, Any]]:
    """Read data/leads.yaml (accepts the old title/employer/deadline layout too)."""
    path = root / "data" / "leads.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else []
    leads = []
    for l in raw or []:
        if not isinstance(l, dict) or not l.get("url"):
            continue
        leads.append({
            "company": l.get("company") or l.get("employer") or "",
            "role": l.get("role") or l.get("title") or "",
            "location": l.get("location") or "",
            "closes": base.parse_date(l.get("closes")) or "",
            "deadline": l.get("deadline") or "",
            "status": (l.get("status") or "open").lower(),
            "level": l.get("level"),
            "entry": l.get("entry") or "",
            "fit": l.get("fit") or "",
            "url": l["url"],
            "also": l.get("also") or "",
            "note": l.get("note") or "",
            "region": (l.get("region") or "").lower(),
        })
    return leads


def check_leads(leads: List[Dict[str, Any]], checker: Optional[LinkChecker], store: Store,
                reminder_days: int, today: date) -> List[WatchAlert]:
    """Mark each lead live / closed / gone, and raise a reminder shortly before it closes."""
    alerts: List[WatchAlert] = []
    for l in leads:
        l["available"] = True
        l["link_state"], l["link_reason"] = "not checked", ""
        if l["status"] == "closed" or (l["closes"] and l["closes"] < today.isoformat()):
            l["available"], l["link_state"] = False, "closed"
            l["link_reason"] = f"closed on {l['closes']}" if l["closes"] else "closed"
            continue
        if checker:
            st = checker.status(l["url"])
        else:                                   # demo/test run: use the last real check, if any
            rec = store.get_link(l["url"]) or {}
            st = LinkStatus.from_dict(rec) if rec.get("state") else None
        if st:
            l["link_state"], l["link_reason"] = st.state, st.reason
            l["link_checked"] = (st.checked or "")[:10]
            l["available"] = st.available
            if st.closing_date and st.state in ("live", "closed"):
                l["closes"] = st.closing_date      # the advert itself is the best source
        if not l["available"] or not l["closes"]:
            continue
        days_left = (date.fromisoformat(l["closes"]) - today).days
        if 0 <= days_left <= reminder_days:
            rec = store.get_link(l["url"]) or {}
            if rec.get("reminded") != l["closes"]:
                when = "today" if days_left == 0 else f"in {days_left} day{'s' if days_left != 1 else ''}"
                alerts.append(WatchAlert(f"{l['company']} – {l['role']}", l["url"], "closing",
                                         f"{l['company']}: {l['role']} ({l['location']}) closes {when}, "
                                         f"on {l['closes']}. {l['entry']}".strip()))
                store.set_link(l["url"], dict(rec, reminded=l["closes"]))
    return alerts


def scan(config: Dict[str, Any], only: Optional[List[str]] = None, notify: bool = True,
         results: Optional[List[base.SourceResult]] = None, fetcher: Optional[Fetcher] = None) -> Dict[str, Any]:
    started = now()
    root = Path(config["_root"])
    state_dir = root / config["output"]["state_dir"]
    out_dir = root / config["output"]["dir"]
    store = Store(state_dir / "scanner.db")
    # links are checked on real scans; a demo/test run passes its own results and only
    # checks links if it also passes a fetcher
    lc_cfg = config.get("linkcheck") or {}
    check_links = bool(lc_cfg.get("enabled", True)) and (results is None or fetcher is not None)
    fetcher = fetcher or Fetcher(config["http"]["delay_seconds"], config["http"]["timeout"])
    ctx = base.Context(config, fetcher, store)
    checker = LinkChecker(fetcher, store, int(lc_cfg.get("max_checks_per_scan", 80)),
                          float(lc_cfg.get("recheck_hours", 20))) if check_links else None
    notified_file = state_dir / "notified.txt"   # small text memory that survives a lost database
    notified_before = set(notified_file.read_text(encoding="utf-8").split()) if notified_file.exists() else set()
    first_run = store.count() == 0 and not notified_before
    try:
        if results is None:
            results = run_sources(ctx, only)
        return _finish(config, store, checker, results, notified_file, notified_before,
                       first_run, started, out_dir, notify, only)
    finally:
        fetcher.close()


def full_scan_due(config: Dict[str, Any]) -> bool:
    """For --auto: is it time for a full scan, or is a quick check of the big job boards enough?"""
    hours = float((config.get("schedule") or {}).get("full_every_hours", 6))
    path = Path(config["_root"]) / config["output"]["state_dir"] / "scanner.db"
    if not path.exists():
        return True
    store = Store(path)
    try:
        last = next((r["started"] for r in store.last_runs(200) if not r.get("quick")), None)
    finally:
        store.close()
    # a little early is fine: GitHub's hourly runs drift by several minutes
    return not last or last < (datetime.now() - timedelta(hours=hours - 0.5)).isoformat()


def _earlier_sources(store, ran: set) -> List[Dict[str, Any]]:
    """After a quick check, show what the other sources returned at the last full scan."""
    out = []
    for run in store.last_runs(200):
        for s in run.get("sources", []):
            if s["name"] not in ran and s["name"] != "link check":
                when = datetime.fromisoformat(run["started"]).astimezone(timezone.utc).isoformat()
                out.append(dict(s, earlier=s.get("earlier") or when))
                ran.add(s["name"])
    return out


def _finish(config, store, checker, results, notified_file, notified_before, first_run,
            started, out_dir, notify, only=None) -> Dict[str, Any]:

    # ---- de-duplicate across sources
    groups: Dict[str, List[Opportunity]] = {}
    for r in results:
        for o in r.opportunities:
            groups.setdefault(dedupe_key(o), []).append(o)
    chosen: List[Tuple[str, Opportunity]] = []
    for key, opps in groups.items():
        opps.sort(key=_priority)
        best = opps[0]
        others = sorted({o.source for o in opps[1:] if o.source != best.source})
        if others:
            best.extra["also_on"] = others
        if not best.text:
            best.text = max((o.text for o in opps), key=len, default="")
        chosen.append((key, best))

    # ---- assess, save, decide what to notify
    profile = config["profile"]
    notify_buckets = set(config["notify"].get("buckets", ["match", "likely"]))
    to_notify: List[Tuple[Opportunity, Assessment]] = []
    counts: Dict[str, int] = {}
    new_count = 0
    ruled_out = load_ruled_out(Path(config["_root"]))
    for key, opp in chosen:
        _carry_forward(opp, store.previous(opp.uid))
        opp.employer = base.tidy_company(opp.employer)
        a = assess(opp, profile)
        # make sure the advert is still up before showing or sending it
        if checker and a.bucket != "excluded" and opp.source not in TRUSTED_LIVE:
            st = checker.status(opp.url)
            if st:
                opp.extra["link"] = st.to_dict()
                opp.employer = opp.employer or st.employer
                opp.closing_date = opp.closing_date or st.closing_date
                a = assess(opp, profile)
                if st.text and len(opp.text) < 300:
                    # Found by its title only (e.g. a link on an employer page). Read the page itself, but
                    # only to rule it out (wrong level, closed, elsewhere): menus and "similar jobs" on a
                    # page are too noisy to promote an advert on.
                    trial = Opportunity.from_dict(dict(opp.to_dict(), text=st.text))
                    ta = assess(trial, profile)
                    if ta.bucket == "excluded":
                        opp.text, a = st.text, ta
        why = next((w for m, w in ruled_out if _matches(m, opp.url)), None)
        if why and a.bucket != "excluded":
            a.bucket, a.reasons = "excluded", [f"Checked by hand: {why}"] + a.reasons
        counts[a.bucket] = counts.get(a.bucket, 0) + 1
        if store.upsert(opp, a, key):
            new_count += 1
        if a.bucket in notify_buckets and not store.dedupe_notified(key) and key not in notified_before:
            to_notify.append((opp, a))
            store.mark_notified(opp.uid)
            notified_before.add(key)
        elif a.bucket in notify_buckets and key in notified_before and not store.dedupe_notified(key):
            store.mark_notified(opp.uid)   # database was rebuilt; remember it was already sent

    # ---- closing-date reminders for things you were already told about
    reminders: List[Tuple[Opportunity, Assessment]] = []
    days = int(config["notify"].get("closing_reminder_days", 5))
    today = date.today()
    for opp, adict, row in store.all():
        if not row["notified_at"] or row["reminded_at"] or row["bucket"] not in notify_buckets:
            continue
        if any(_matches(m, opp.url) for m, _ in ruled_out):
            continue
        cd = row["closing_date"]
        try:
            if cd and today <= date.fromisoformat(cd[:10]) <= today + timedelta(days=days):
                reminders.append((opp, assess(opp, profile)))
                store.mark_reminded(opp.uid)
        except ValueError:
            pass

    alerts = [al for r in results for al in r.alerts] if config["notify"].get("watch_alerts", True) else []

    # ---- researched leads (data/leads.yaml): hide closed ones, remind before deadlines
    leads = load_leads(Path(config["_root"]))
    alerts += check_leads(leads, checker, store, days, today)
    store.commit()

    # ---- notify
    to_notify.sort(key=lambda t: (t[1].bucket != "match", -t[1].score))
    items: List[Item] = [opp_item(o, a) for o, a in to_notify]
    items += [opp_item(o, a, reminder=True) for o, a in reminders]
    items += [alert_item(al) for al in alerts]
    channels: List[str] = []
    push: Dict[str, Any] = {}
    if items:
        n_m = sum(1 for _, a in to_notify if a.bucket == "match")
        parts = []
        if to_notify:
            parts.append(f"{len(to_notify)} new apprenticeship{'s' if len(to_notify) != 1 else ''}"
                         + (f" ({n_m} strong match{'es' if n_m != 1 else ''})" if n_m else ""))
        if reminders:
            parts.append(f"{len(reminders)} closing soon")
        if alerts:
            parts.append(f"{len(alerts)} employer update{'s' if len(alerts) != 1 else ''}")
        title = ("First scan: " if first_run else "") + ", ".join(parts)
        if notify:
            notifier = Notifier(config)
            channels = notifier.send(items, title)
            push = notifier.push_status
        else:
            Notifier({"notify": {"desktop": False}, "_secrets": {}})._console(items, title + " (not sent)")

    sources = [{"name": r.name, "status": r.status, "message": r.message,
                "found": len(r.opportunities)} for r in results]
    sources.append({"name": "link check", "status": "ok" if checker else "skipped",
                    "message": checker.summary() if checker else "links are checked on real scans", "found": 0})
    if only:
        sources += _earlier_sources(store, {s["name"] for s in sources})
    summary = {
        "sources": sources,
        "leads": leads,
        "buckets": counts, "new": new_count, "notified": len(to_notify),
        "reminders": len(reminders), "alerts": [al.__dict__ for al in alerts], "channels": channels,
        "first_run": first_run, "quick": bool(only),
        "push": save_push_status(Path(config["_root"]) / config["output"]["state_dir"], config, push),
    }
    notified_file.parent.mkdir(parents=True, exist_ok=True)
    notified_file.write_text("\n".join(sorted(notified_before)) + "\n", encoding="utf-8")
    store.prune(days=90)
    store.log_run(started, {k: v for k, v in summary.items() if k != "leads"})
    report_path = write_report(store, config, summary, out_dir)
    try:
        summary["app"] = str(write_app(store, config, summary, out_dir / "app", report_path))
    except Exception as e:                      # the app must never stop the scan or its alerts
        log.warning("Couldn't build the phone app: %s", e)
        log.debug(traceback.format_exc())
    store.close()
    summary["report"] = str(report_path)
    return summary
