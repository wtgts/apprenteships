"""Writes output/report.html (open it in any browser) and output/opportunities.csv."""
from __future__ import annotations

import csv
import html
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

import yaml

MONTH_NAMES = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

LIGHT = ("--bg:#f6f7f9;--card:#fff;--ink:#1d2433;--muted:#5d6779;--line:#e3e6eb;--accent:#1b6ef3;"
         "--good:#0f8a4b;--warn:#b26a00;--bad:#b42318;--chip:#eef2f8")
DARK = ("--bg:#12151b;--card:#1b2029;--ink:#e8ebf1;--muted:#9aa4b5;--line:#2b313c;--accent:#6ea2ff;"
        "--good:#3ccf86;--warn:#f0b35a;--bad:#ff7a6e;--chip:#252c38")
CSS = f"""
:root{{{LIGHT}}}
@media (prefers-color-scheme:dark){{:root{{{DARK}}}}}
:root[data-theme=light]{{{LIGHT}}}:root[data-theme=dark]{{{DARK}}}
""" + """
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;
background:var(--bg);color:var(--ink)}main{max-width:1050px;margin:0 auto;padding:24px 16px 60px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:34px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.muted{color:var(--muted)}a{color:var(--accent)}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0}.stat{background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:10px 14px;min-width:120px}.stat b{display:block;font-size:22px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:10px 0}
.card h3{margin:0 0 2px;font-size:16px}.meta{color:var(--muted);font-size:13px}
.chips{margin-top:8px;display:flex;flex-wrap:wrap;gap:6px}.chip{background:var(--chip);border-radius:999px;padding:2px 10px;font-size:12.5px}
.chip.good{color:var(--good)}.chip.warn{color:var(--warn)}.chip.bad{color:var(--bad)}
.badge{display:inline-block;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;
padding:2px 8px;border-radius:6px;margin-right:6px;vertical-align:2px}
.b-match{background:#dff6e9;color:#0b6b3a}.b-likely{background:#e3edff;color:#1846a3}.b-check{background:#fff1d6;color:#8a5300}
.b-open{background:#dff6e9;color:#0b6b3a}.b-soon{background:#e3edff;color:#1846a3}.b-closed{background:#eee;color:#555}
.b-unknown{background:#f2f2f2;color:#666}.b-error{background:#fde4e1;color:#a1251a}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:13.5px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{background:var(--chip);font-weight:600}
details{margin:10px 0}summary{cursor:pointer;font-weight:600}.closing{font-weight:600}.soon{color:var(--bad)}
.url{font-size:12px;color:var(--muted);overflow-wrap:anywhere;margin-top:4px}.url a{color:inherit}
.company{font-size:13px;font-weight:700;letter-spacing:.02em;color:var(--muted);text-transform:uppercase;margin-bottom:2px}
.company.none{font-weight:500;text-transform:none;font-style:italic}
td .co{font-weight:700}
.note{background:var(--card);border-left:4px solid var(--accent);padding:10px 14px;border-radius:6px;margin:12px 0}
"""


def _e(s: Any) -> str:
    return html.escape(str(s or ""))


def _when(iso: str) -> str:
    """A UTC time from the run log, shown in UK time (the report is read in the UK)."""
    try:
        from zoneinfo import ZoneInfo
        t = datetime.fromisoformat(iso).astimezone(ZoneInfo("Europe/London"))
    except Exception:
        return iso[:16].replace("T", " ")
    return t.strftime("%-d %b %H:%M")


def _days_left(cd: str) -> str:
    try:
        d = (date.fromisoformat(cd[:10]) - date.today()).days
    except (ValueError, TypeError):
        return ""
    if d < 0:
        return "closed"
    if d == 0:
        return "closes today"
    return f"{d} day{'s' if d != 1 else ''} left"


def _card(opp, a, row) -> str:
    req = a.get("requirements", {})
    chips = []
    for h in a.get("highlights", [])[:6]:
        cls = "good" if h.startswith(("Entry", "South West", "Mentions your")) else ""
        chips.append(f"<span class='chip {cls}'>{_e(h)}</span>")
    for r in a.get("reasons", []) if a.get("bucket") == "check" else []:
        chips.append(f"<span class='chip warn'>{_e(r)}</span>")
    for g in req.get("gcse_notes", [])[:2]:
        chips.append(f"<span class='chip'>{_e(g)}</span>")
    link = (opp.extra or {}).get("link") or {}
    if link.get("state") == "live":
        chips.append(f"<span class='chip good'>Link checked {_e(str(link.get('checked', ''))[:10])}: advert is live</span>")
    elif link.get("state") == "unreachable":
        chips.append(f"<span class='chip warn'>Couldn't check link: {_e(link.get('reason'))}</span>")
    ev = req.get("ucas_evidence") or []
    left = _days_left(opp.closing_date) if opp.closing_date else ""
    soon = " soon" if left and (left == "closes today" or (left.split()[0].isdigit() and int(left.split()[0]) <= 7)) else ""
    company = (f"<div class='company'>{_e(opp.employer)}</div>" if opp.employer
               else "<div class='company none'>Company not stated – see advert</div>")
    lines = [
        company,
        f"<span class='badge b-{_e(a.get('bucket'))}'>{_e(a.get('bucket'))}</span>"
        f"<a href='{_e(opp.url)}'><b>{_e(opp.title)}</b></a>",
        f"<div class='meta'>{_e(opp.location) or 'Location not stated'}"
        f"{' · ' + _e(opp.course) if opp.course else ''}</div>",
        "<div class='meta'>"
        + (f"<span class='closing{soon}'>Closes {_e(opp.closing_date)} ({_e(left)})</span>" if opp.closing_date else "Closing date not found")
        + (" – <b>not confirmed, check the advert</b>" if opp.extra.get("unconfirmed") else "")
        + (f" · Starts {_e(opp.start_date)}" if opp.start_date else "")
        + (f" · {_e(opp.wage)}" if opp.wage else "")
        + f" · found via {_e(opp.source)}" + (f" (+{_e(', '.join(opp.extra.get('also_on', [])))})" if opp.extra.get("also_on") else "")
        + f" · first seen {_e(str(row['first_seen'])[:10])}</div>",
        f"<div class='chips'>{''.join(chips)}</div>",
    ]
    if ev:
        lines.append(f"<div class='meta' style='margin-top:6px'>Requirement text: “{_e(ev[0][:220])}”</div>")
    lines.append(f"<div class='url'>Advert: <a href='{_e(opp.url)}'>{_e(opp.url)}</a></div>")
    return "<div class='card'>" + "".join(lines) + "</div>"


def write_report(store, config: Dict[str, Any], summary: Dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    root = Path(config["_root"])
    today = date.today()
    stale_cutoff = (datetime.now() - timedelta(days=4)).isoformat()

    sections: Dict[str, List[str]] = {"match": [], "likely": [], "check": []}
    card_urls = set()
    excluded_rows, csv_rows = [], []
    stale = 0
    entries = list(store.all())
    entries.sort(key=lambda t: (t[0].closing_date or "9999", -(t[1].get("score") or 0)))
    for opp, a, row in entries:
        bucket = a.get("bucket")
        closed = False
        if opp.closing_date:
            try:
                closed = date.fromisoformat(opp.closing_date[:10]) < today
            except ValueError:
                pass
        if closed:
            continue
        if row["last_seen"] < stale_cutoff:
            stale += 1
            continue
        if bucket in sections:
            sections[bucket].append(_card(opp, a, row))
            card_urls.add(opp.url)
            link = (opp.extra or {}).get("link") or {}
            csv_rows.append([bucket, opp.employer or "not stated", opp.title, opp.location, opp.level or "",
                             opp.closing_date or "", opp.start_date or "",
                             (a.get("requirements") or {}).get("min_ucas") or "",
                             link.get("state", "not checked"), "; ".join(a.get("highlights", [])), opp.url, opp.source])
        else:
            excluded_rows.append(f"<tr><td><span class='co'>{_e(opp.employer or 'Company not stated')}</span><br>"
                                 f"<a href='{_e(opp.url)}'>{_e(opp.title)}</a>"
                                 f"<div class='muted'>{_e(opp.location)}</div></td>"
                                 f"<td>{_e('; '.join(a.get('reasons', [])))}</td><td>{_e(opp.source)}</td></tr>")

    # ---- watchlist table
    wl_path = root / (config["sources"]["watchlist"].get("file") or "data/watchlist.yaml")
    wl = yaml.safe_load(wl_path.read_text(encoding="utf-8")) if wl_path.exists() else []
    pages = dict(store.pages())
    wl_rows, upcoming = [], []
    next_months = [((today.month - 1 + i) % 12) + 1 for i in range(0, 3)]
    for e in wl or []:
        if not isinstance(e, dict) or e.get("disabled"):
            continue
        st = pages.get(e.get("url"), {})
        status = st.get("status", "not checked")
        months = e.get("opens") or []
        opens = ", ".join(MONTH_NAMES[int(m)] for m in months)
        wl_rows.append(
            f"<tr><td><a href='{_e(e['url'])}'>{_e(e['name'])}</a>"
            f"<div class='muted'>{_e(e.get('locations', ''))}</div></td>"
            f"<td><span class='badge b-{_e(status if status in ('open','soon','closed','error') else 'unknown')}'>{_e(status)}</span>"
            f"<div class='muted'>{_e(str(st.get('status_changed', ''))[:10])}</div></td>"
            f"<td>{_e(e.get('programmes', ''))}<div class='muted'>{_e(e.get('entry', ''))}</div></td>"
            f"<td>{_e(opens)}</td><td class='muted'>{_e((st.get('evidence') or '')[:200])}</td></tr>")
        if any(int(m) in next_months for m in months):
            upcoming.append(f"<li><a href='{_e(e['url'])}'>{_e(e['name'])}</a> – usually opens "
                            f"{_e(opens)}. {_e(e.get('programmes', ''))} <span class='muted'>{_e(e.get('entry', ''))}</span></li>")

    # ---- researched adverts (data/leads.yaml), already marked live/closed by the scan
    lead_rows, gone_rows = [], []
    leads = summary.get("leads")
    if leads is None:                     # report written outside a scan
        from .pipeline import load_leads
        leads = load_leads(root)
        for l in leads:
            l["available"] = not (l["closes"] and l["closes"] < today.isoformat())
            l["link_state"], l["link_reason"] = ("not checked", "") if l["available"] else ("closed", "closing date passed")
    leads = sorted(leads, key=lambda l: (l.get("closes") or "9999", l.get("company", "")))
    shown_above = 0
    for l in leads:
        if l.get("available", True) and l["url"] in card_urls:
            shown_above += 1
            continue
        co = f"<span class='co'>{_e(l['company'])}</span>"
        role = f"<a href='{_e(l['url'])}'>{_e(l['role'])}</a>"
        if not l.get("available", True):
            gone_rows.append(f"<tr><td>{co}<br>{role}</td><td>{_e(l.get('link_reason') or l.get('link_state'))}</td></tr>")
            continue
        status = l.get("status", "open")
        badge = {"open": "open", "rolling": "soon", "unconfirmed": "check"}.get(status, "unknown")
        if l.get("closes"):
            left = _days_left(l["closes"])
            soon = " soon" if left == "closes today" or (left.split()[0].isdigit() and int(left.split()[0]) <= 7) else ""
            closes = f"<span class='closing{soon}'>{_e(l['closes'])}</span><div class='muted'>{_e(left)}</div>"
        else:
            closes = "<span class='muted'>No fixed date – closes when filled</span>" if status == "rolling" \
                else "<span class='muted'>Not shown – check advert</span>"
        ls = l.get("link_state", "not checked")
        link_txt = {"live": "Link checked: live", "unreachable": "Couldn't check link",
                    "not checked": "Link not checked yet (checked on the next scan)"}.get(ls, ls)
        also = f" · <a href='{_e(l['also'])}'>other listing</a>" if l.get("also") else ""
        lead_rows.append(
            f"<tr><td>{co}<br>{role}<div class='muted'>{_e(l['location'])}</div>"
            f"<div class='url'><a href='{_e(l['url'])}'>{_e(l['url'])}</a></div></td>"
            f"<td>{closes}</td>"
            f"<td><span class='badge b-{badge}'>{_e(status)}</span><div class='muted'>{_e(link_txt)}</div></td>"
            f"<td>{_e(l['entry'])}<div class='muted'>{_e(l['fit'])}</div></td>"
            f"<td class='muted'>{_e(l['note'])}{also}</td></tr>")

    src_rows = "".join(
        f"<tr><td>{_e(s['name'])}</td><td><span class='badge b-{'open' if s['status']=='ok' else ('error' if s['status']=='error' else 'unknown')}'>"
        f"{_e(s['status'])}</span></td><td>{_e(s['message'])}"
        + (f"<div class='muted'>at the last full scan, {_e(_when(s['earlier']))}</div>" if s.get("earlier") else "")
        + "</td></tr>" for s in summary.get("sources", []))

    p = config["profile"]
    body = f"""
<main>
<h1>South West higher and degree apprenticeships</h1>
<div class='muted'>Levels {', '.join(map(str, p['levels']))} · entry ≤ {p['max_ucas_points']} UCAS points (BBC) ·
A levels: {_e(', '.join(p['a_levels']))} · last scan {_e(datetime.now().strftime('%a %d %b %Y %H:%M'))}</div>
<div class='stats'>
 <div class='stat'><b>{len(sections['match'])}</b>strong matches</div>
 <div class='stat'><b>{len(sections['likely'])}</b>likely (grades not stated)</div>
 <div class='stat'><b>{len(sections['check'])}</b>worth checking</div>
 <div class='stat'><b>{summary.get('new', 0)}</b>new this scan</div>
 <div class='stat'><b>{len(excluded_rows)}</b>filtered out</div>
</div>
<div class='note'>Always read the full advert before applying: requirements are read automatically from the advert text
and can be wrong. Many employers accept slightly lower grades, contextual offers or BTECs – if you're close, apply.</div>

<h2>Strong matches</h2>
{''.join(sections['match']) or "<p class='muted'>None open right now.</p>"}
<h2>Likely – right level, in the South West, grades not stated</h2>
{''.join(sections['likely']) or "<p class='muted'>None right now.</p>"}
<h2>Worth checking – something was unclear</h2>
{''.join(sections['check']) or "<p class='muted'>Nothing here.</p>"}

<h2>Open adverts found during research</h2>
<p class='muted'>Each link goes straight to the advert. The scanner re-opens every link on each run and moves
adverts that have closed or been taken down to the list below. “Unconfirmed” means it looked open but couldn't
be confirmed – check it.</p>
<table><tr><th>Company and role</th><th>Closes</th><th>Status</th><th>Entry / fit</th><th>Note</th></tr>
{''.join(lead_rows) or f"<tr><td colspan='5' class='muted'>{'All ' + str(shown_above) + ' are shown above as cards.' if shown_above else 'None open right now.'}</td></tr>"}</table>
<details><summary>No longer available ({len(gone_rows)})</summary>
<table><tr><th>Company and role</th><th>Why</th></tr>{''.join(gone_rows)}</table></details>


<h2>Opening in the next 3 months (based on previous years)</h2>
<ul>{''.join(upcoming) or "<li class='muted'>Nothing due.</li>"}</ul>

<h2>Employer watchlist</h2>
<p class='muted'>South West employers and national schemes with South West offices. You get an alert when a page
switches to “open”, changes while open, or reaches its usual opening month.</p>
<table><tr><th>Employer</th><th>Status</th><th>Programmes / typical entry</th><th>Usually opens</th><th>What the page says</th></tr>
{''.join(wl_rows)}</table>

<details><summary>Filtered out ({len(excluded_rows)}) – and why</summary>
<table><tr><th>Advert</th><th>Reason</th><th>Source</th></tr>{''.join(excluded_rows)}</table></details>

<details><summary>Sources this scan</summary>
<table><tr><th>Source</th><th>Status</th><th>Detail</th></tr>{src_rows}</table>
<p class='muted'>{stale} older adverts not seen in the last 4 days are hidden.</p></details>
</main>"""
    search = ("A report of higher, degree and masters-level apprenticeships (Levels 5-7) in South West England for a student taking "
              "Economics, Business and Geography. Each card names the company, role, closing date and entry grades, "
              "with a direct link to the advert. Like a job-alert digest or vacancy tracker.")
    page = ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>SW degree apprenticeships</title><meta name='claude:search' content='{_e(search)}'>"
            f"<style>{CSS}</style></head><body>{body}</body></html>")
    path = out_dir / "report.html"
    path.write_text(page, encoding="utf-8")
    with open(out_dir / "opportunities.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["bucket", "company", "role", "location", "level", "closing_date", "start_date",
                    "min_ucas_found", "link_status", "highlights", "url", "source"])
        w.writerows(csv_rows)
    return path
