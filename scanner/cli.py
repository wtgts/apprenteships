"""Command line.

  python -m scanner                 one scan now (notifies you about anything new)
  python -m scanner --loop 6        keep running, scanning every 6 hours
  python -m scanner --test-notify   send a test message to every channel you set up
  python -m scanner --demo          offline preview built from the real adverts in data/leads.yaml
  python -m scanner --no-notify     scan but only print results
  python -m scanner --only faa_api,watchlist
  python -m scanner --auto          quick check of the big job boards, or a full scan if one is due
                                    (every 6 hours - see schedule: in config.yaml); used by GitHub every hour
"""
from __future__ import annotations

import argparse
import shutil
import logging
import sys
import time
from pathlib import Path

from . import config as config_mod
from .notify import Item, Notifier


def relative_dates(vacancies) -> None:
    """Sample data stores dates as '+N' / '-N' days from today so the demo never goes stale."""
    from datetime import date, timedelta
    for v in vacancies:
        for k in ("closingDate", "startDate", "postedDate"):
            val = str(v.get(k) or "")
            if val[:1] in "+-" and val[1:].isdigit():
                v[k] = (date.today() + timedelta(days=int(val))).isoformat() + "T00:00:00"


def lead_opportunity(l: dict):
    """One researched advert from data/leads.yaml as an advert the scanner can assess."""
    from .models import Opportunity
    from .region import find_postcodes
    national = l.get("region") == "national"
    text = (f"{l['role']}. Level {l['level']} apprenticeship. " if l.get("level") else f"{l['role']}. ") + \
        f"Entry requirements: {l['entry']}. {l['note']}"
    return Opportunity(
        source="research", key=l["url"], title=l["role"], url=l["url"], employer=l["company"],
        location=l["location"], postcodes=find_postcodes(l["location"]),
        level=int(l["level"]) if l.get("level") else None, closing_date=l["closes"] or None,
        region_hint=None if national else "south_west", national=national, summary=l["note"], text=text,
        extra={"unconfirmed": True} if l.get("status") == "unconfirmed" else {})


def leads_as_opportunities(root: Path) -> list:
    """Turn the researched adverts in data/leads.yaml into adverts the scanner can assess.
    Every link is a real advert, so the preview report has no made-up links."""
    from datetime import date
    from .pipeline import load_leads
    return [lead_opportunity(l) for l in load_leads(root)
            if not (l["status"] == "closed" or (l["closes"] and l["closes"] < date.today().isoformat()))]


def _demo(cfg) -> dict:
    from .pipeline import scan
    from .sources import base

    res = base.SourceResult("research (data/leads.yaml)")
    res.opportunities = leads_as_opportunities(Path(cfg["_root"]))
    res.message = f"{len(res.opportunities)} real adverts found during research - links not re-checked in the preview"
    cfg["output"] = {"dir": "output-demo", "state_dir": "state-demo"}
    shutil.rmtree(Path(cfg["_root"]) / "state-demo", ignore_errors=True)   # start fresh every time
    return scan(cfg, notify=False, results=[res])


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m scanner", description="South West degree apprenticeship scanner")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--loop", type=float, metavar="HOURS", help="keep running, scanning every HOURS hours")
    ap.add_argument("--only", help="comma-separated sources: faa_api,faa_website,nhs_jobs,reed,adzuna,jooble,pages,watchlist")
    ap.add_argument("--auto", action="store_true",
                    help="quick check of the main job boards, or a full scan when one is due (config: schedule)")
    ap.add_argument("--no-notify", action="store_true", help="don't send notifications (print only)")
    ap.add_argument("--test-notify", action="store_true", help="send a test notification and exit")
    ap.add_argument("--demo", action="store_true", help="offline preview using the researched adverts (no internet needed)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3", "charset_normalizer"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    cfg = config_mod.load(args.config)

    if args.test_notify:
        n = Notifier(cfg)
        test = Item("Test: apprenticeship scanner is working",
                    "If you can read this, notifications are set up correctly.",
                    "https://www.findapprenticeship.service.gov.uk", "default", "white_check_mark",
                    push_title="Your scanner can reach this phone",
                    push_body="You'll get a notification like this for each new apprenticeship that fits.")
        test.push_url = ""                       # tapping it just opens the app
        ch = n.send([test], "Apprenticeship scanner test")
        if cfg.get("_secrets", {}).get("PUSH_SETUP"):
            from pathlib import Path
            from .pipeline import save_push_status
            save_push_status(Path(cfg["_root"]) / cfg["output"]["state_dir"], cfg, n.push_status)
            if n.push_status.get("error"):
                print("Phone app:", n.push_status["error"])
        print("Sent via:", ", ".join(ch) or "console only - no channels configured (see README)")
        return

    if args.demo:
        s = _demo(cfg)
        print(f"\nDemo report: {s['report']}")
        return

    from .pipeline import full_scan_due, scan
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    while True:
        if args.auto and not only:
            quick = None if full_scan_due(cfg) else list(cfg["schedule"]["quick_sources"])
            print("Full scan of every source" if quick is None else "Quick check: " + ", ".join(quick))
            s = scan(cfg, only=quick, notify=not args.no_notify)
        else:
            s = scan(cfg, only=only, notify=not args.no_notify)
        b = s["buckets"]
        print(f"\nDone. matches={b.get('match', 0)} likely={b.get('likely', 0)} check={b.get('check', 0)} "
              f"excluded={b.get('excluded', 0)} | new={s['new']} notified={s['notified']} "
              f"| report: {s['report']}")
        if not args.loop:
            break
        print(f"Next scan in {args.loop} hours (Ctrl+C to stop)")
        try:
            time.sleep(args.loop * 3600)
        except KeyboardInterrupt:
            sys.exit(0)
        cfg = config_mod.load(args.config)


if __name__ == "__main__":
    main()
