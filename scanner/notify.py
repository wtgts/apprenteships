"""Sends alerts. Set up whichever you like (all optional):

  webpush   - notifications from the phone app itself (see README "The phone app"): the app
              shows a setup code, which goes in PUSH_SETUP.
  ntfy      - free phone push notifications, no account: install the ntfy app,
              subscribe to a private topic name, put it in NTFY_TOPIC.
  email     - any SMTP account (e.g. Gmail with an app password).
  telegram  - a Telegram bot.
  discord   - a Discord channel webhook.
  desktop   - a pop-up on the computer running the scanner.
"""
from __future__ import annotations

import base64
import html
import json
import logging
import re
import platform
import shutil
import smtplib
import subprocess
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from .models import Assessment, Opportunity, WatchAlert
from .webapp import ad_id

log = logging.getLogger(__name__)


class Item:
    def __init__(self, title: str, body: str, url: str = "", priority: str = "default", tags: str = "",
                 push_title: str = "", push_body: str = ""):
        self.title, self.body, self.url, self.priority, self.tags = title, body, url, priority, tags
        # shorter wording for a phone notification (title line + up to about 4 lines)
        self.push_title = push_title or title
        self.push_body = push_body or "\n".join(body.splitlines()[:3])
        self.push_url = url                      # where tapping the phone notification goes ("" = the app)


PUSH_CODE = re.compile(r"SWAPP1\.[A-Za-z0-9_-]+")


def parse_push_codes(raw: str) -> List[Dict[str, Any]]:
    """Read the PUSH_SETUP secret: one or more codes copied from the phone app (one per phone)."""
    codes = []
    for tok in PUSH_CODE.findall(raw or ""):
        b = tok.split(".", 1)[1]
        try:
            d = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
            sub = d["s"]
            if not (str(sub["endpoint"]).startswith("https://") and sub["keys"]["p256dh"] and sub["keys"]["auth"]
                    and d["k"]):
                raise ValueError("incomplete")
            # Apple wants a contact address (VAPID "sub"); py-vapid only accepts a bare https://host
            host = urlparse(str(d.get("c") or "")).netloc if str(d.get("c") or "").startswith("https://") else ""
            contact = f"https://{host}" if host else "https://github.com"
            codes.append({"sub": sub, "key": d["k"], "contact": contact})
        except Exception:
            log.warning("PUSH_SETUP: a code couldn't be read - copy it again from the app's Alerts screen")
    return codes


def _short_date(iso: Optional[str]) -> str:
    try:
        d = datetime.strptime((iso or "")[:10], "%Y-%m-%d")
    except ValueError:
        return ""
    return f"{d.day} {d.strftime('%b')}"


def headline(opp: Opportunity) -> str:
    """'Company – Role', without repeating the company if the role title already names it."""
    company = (opp.employer or "").strip()
    title = (opp.title or "").strip()
    if not company:
        return f"{title} (company not stated)"
    short = re.sub(r"\b(?:ltd|limited|plc|llp|group|uk)\b\.?", "", company, flags=re.I).strip(" ,.-").lower()
    if short and short in title.lower():
        return title
    return f"{company} – {title}"


def opp_item(opp: Opportunity, a: Assessment, reminder: bool = False) -> Item:
    head = "Closing soon: " if reminder else {"match": "MATCH: ", "likely": "New: ", "check": "Worth a look: "}.get(a.bucket, "")
    lines = [f"Company: {opp.employer or 'not stated - see advert'}",
             f"Role: {opp.title}",
             f"Where: {opp.location}" if opp.location else "",
             f"Closes {opp.closing_date}" if opp.closing_date else "",
             f"Start {opp.start_date}" if opp.start_date else "",
             f"Wage {opp.wage}" if opp.wage else ""]
    lines += a.highlights[:4]
    if a.requirements.ucas_evidence:
        lines.append("Requirement: " + a.requirements.ucas_evidence[0][:120])
    link = (opp.extra or {}).get("link") or {}
    if link.get("state") == "live":
        lines.append("Link checked: advert is live")
    req = a.requirements
    entry = (f"{req.min_ucas} UCAS" if req.min_ucas else "GCSEs only" if req.no_alevels_needed
             else "grades not stated")
    place = (opp.location or "").split(",")[0][:40]
    facts = " · ".join(x for x in (place, f"closes {_short_date(opp.closing_date)}" if opp.closing_date else "",
                                   entry) if x)
    push_head = ("Closing soon" if reminder else {"match": "New match", "likely": "New apprenticeship",
                                                  "check": "Worth a look"}.get(a.bucket, "New"))
    return Item(head + headline(opp), "\n".join(l for l in lines if l), opp.url,
                "high" if a.bucket == "match" or reminder else "default",
                "mortar_board" if a.bucket == "match" else "briefcase",
                push_title=f"{push_head} · {opp.employer or 'company not stated'}",
                push_body=f"{opp.title}\n{facts}")


def alert_item(al: WatchAlert) -> Item:
    head = {"opened": "Applications open? ", "changed": "Page updated: ", "window": "Opening soon: ",
            "closing": "Closing soon: "}.get(al.kind, "")
    return Item(head + al.name, al.message, al.url, "high" if al.kind in ("opened", "closing") else "default",
                "hourglass" if al.kind == "closing" else "bell", push_body=al.message[:220])


class Notifier:
    def __init__(self, config: Dict[str, Any]):
        self.cfg = config.get("notify") or {}
        self.secrets = config.get("_secrets", {})
        self.sent_channels: List[str] = []
        self.push_status: Dict[str, Any] = {}

    # ---------------------------------------------------------------- public
    def send(self, items: List[Item], summary_title: str) -> List[str]:
        if not items:
            return []
        max_push = int(self.cfg.get("max_individual_push", 8))
        channels = []
        if self.secrets.get("PUSH_SETUP"):
            if self._webpush(items, max_push):
                channels.append("phone app")
        if self.secrets.get("NTFY_TOPIC"):
            for it in items[:max_push]:
                self._ntfy(it)
            if len(items) > max_push:
                self._ntfy(Item(f"+{len(items) - max_push} more", "Open your report for the rest.", priority="default"))
            channels.append("ntfy")
        if self.secrets.get("TELEGRAM_BOT_TOKEN") and self.secrets.get("TELEGRAM_CHAT_ID"):
            self._telegram(items, summary_title)
            channels.append("telegram")
        if self.secrets.get("DISCORD_WEBHOOK_URL"):
            self._discord(items, summary_title)
            channels.append("discord")
        if self.secrets.get("SMTP_HOST") and self.secrets.get("EMAIL_TO"):
            self._email(items, summary_title)
            channels.append("email")
        if self.cfg.get("desktop", True):
            if self._desktop(summary_title, "\n".join(i.title for i in items[:5])):
                channels.append("desktop")
        self._console(items, summary_title)
        self.sent_channels = channels
        return channels

    # ---------------------------------------------------------------- channels
    def _webpush(self, items: List[Item], max_push: int) -> bool:
        """Notifications shown by the phone app (Web Push). Returns True if any arrived at Apple/Google."""
        stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        codes = parse_push_codes(self.secrets["PUSH_SETUP"])
        status: Dict[str, Any] = {"last_attempt": stamp, "error": ""}
        if not codes:
            status["error"] = "PUSH_SETUP doesn't contain a code from the app - copy it again from the Alerts screen"
            self.push_status = status
            return False
        try:
            from pywebpush import WebPushException, webpush  # type: ignore
        except ImportError:
            status["error"] = "pywebpush isn't installed (pip install -r requirements.txt)"
            log.warning(status["error"])
            self.push_status = status
            return False
        shown = items[:max_push]
        if len(items) > max_push:
            shown.append(Item(f"+{len(items) - max_push} more", "Open the app for the rest."))
        sent, errors, expired = 0, [], 0
        for c in codes:
            for it in shown:
                payload = {"title": it.push_title[:120], "body": it.push_body[:300], "url": it.push_url,
                           "id": ad_id(it.push_url) if it.push_url else "", "n": len(items)}
                try:
                    webpush(c["sub"], json.dumps(payload, ensure_ascii=False), vapid_private_key=c["key"],
                            vapid_claims={"sub": c["contact"]}, ttl=2 * 86400, timeout=20,
                            headers={"Urgency": "high"})
                    sent += 1
                except WebPushException as e:
                    code = getattr(getattr(e, "response", None), "status_code", None)
                    if code in (404, 410):          # the phone switched notifications off or reinstalled the app
                        expired += 1
                        break
                    errors.append(f"HTTP {code}: {str(e)[:150]}")
                except Exception as e:
                    errors.append(f"{e.__class__.__name__}: {str(e)[:150]}")
        if sent:
            status["last_ok"] = stamp
        if expired:
            status["error"] = (f"{expired} phone{'s' if expired != 1 else ''} no longer accepts notifications - "
                               "turn them on again in the app and replace the PUSH_SETUP code")
        elif errors:
            status["error"] = errors[0]
        if status["error"]:
            log.warning("Phone notifications: %s", status["error"])
        status["sent"] = sent
        self.push_status = status
        return sent > 0

    def _ntfy(self, it: Item) -> None:
        server = (self.cfg.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
        msg = {"topic": self.secrets["NTFY_TOPIC"], "title": it.title[:250], "message": it.body or it.title,
               "priority": {"high": 4, "default": 3, "low": 2}.get(it.priority, 3),
               "tags": [t for t in it.tags.split(",") if t]}
        if it.url:
            msg["click"] = it.url
            msg["actions"] = [{"action": "view", "label": "Open advert", "url": it.url}]
        try:
            r = requests.post(server, json=msg, timeout=20)  # JSON publish keeps any characters intact
            r.raise_for_status()
        except Exception as e:
            log.warning("ntfy failed: %s", e)

    def _telegram(self, items: List[Item], title: str) -> None:
        token, chat = self.secrets["TELEGRAM_BOT_TOKEN"], self.secrets["TELEGRAM_CHAT_ID"]
        chunks, cur = [], f"<b>{html.escape(title)}</b>\n"
        for it in items:
            block = f"\n<b>{html.escape(it.title)}</b>\n{html.escape(it.body)}\n"
            if it.url:
                block += f'<a href="{html.escape(it.url)}">Open advert</a>\n'
            if len(cur) + len(block) > 3800:
                chunks.append(cur)
                cur = ""
            cur += block
        chunks.append(cur)
        for c in chunks:
            try:
                requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                              json={"chat_id": chat, "text": c, "parse_mode": "HTML",
                                    "disable_web_page_preview": True}, timeout=20).raise_for_status()
            except Exception as e:
                log.warning("Telegram failed: %s", e)

    def _discord(self, items: List[Item], title: str) -> None:
        cur = f"**{title}**\n"
        msgs = []
        for it in items:
            block = f"\n**{it.title}**\n{it.body}\n{it.url}\n"
            if len(cur) + len(block) > 1900:
                msgs.append(cur)
                cur = ""
            cur += block
        msgs.append(cur)
        for m in msgs:
            try:
                requests.post(self.secrets["DISCORD_WEBHOOK_URL"], json={"content": m}, timeout=20).raise_for_status()
            except Exception as e:
                log.warning("Discord failed: %s", e)

    def _email(self, items: List[Item], title: str) -> None:
        s = self.secrets
        msg = MIMEMultipart("alternative")
        msg["Subject"] = title
        msg["From"] = s.get("EMAIL_FROM") or s.get("SMTP_USER") or "scanner@localhost"
        msg["To"] = s["EMAIL_TO"]
        text = "\n\n".join(f"{i.title}\n{i.body}\n{i.url}" for i in items)
        rows = "".join(
            f"<div style='margin:0 0 18px'><b><a href='{html.escape(i.url)}'>{html.escape(i.title)}</a></b>"
            f"<br><span style='white-space:pre-line;color:#333'>{html.escape(i.body)}</span></div>" for i in items)
        msg.attach(MIMEText(text, "plain", "utf-8"))
        msg.attach(MIMEText(f"<div style='font-family:Arial,sans-serif'><h2>{html.escape(title)}</h2>{rows}</div>",
                            "html", "utf-8"))
        port = int(s.get("SMTP_PORT") or 587)
        try:
            if port == 465:
                srv = smtplib.SMTP_SSL(s["SMTP_HOST"], port, timeout=30)
            else:
                srv = smtplib.SMTP(s["SMTP_HOST"], port, timeout=30)
                srv.starttls()
            if s.get("SMTP_USER"):
                srv.login(s["SMTP_USER"], s.get("SMTP_PASSWORD", ""))
            srv.sendmail(msg["From"], [a.strip() for a in s["EMAIL_TO"].split(",")], msg.as_string())
            srv.quit()
        except Exception as e:
            log.warning("Email failed: %s", e)

    def _desktop(self, title: str, body: str) -> bool:
        try:
            from plyer import notification  # type: ignore
            notification.notify(title=title[:60], message=body[:250], timeout=15)
            return True
        except Exception:
            pass
        system = platform.system()
        try:
            if system == "Darwin":
                script = f'display notification {_applescript(body[:200])} with title {_applescript(title[:60])}'
                subprocess.run(["osascript", "-e", script], check=False, timeout=10)
                return True
            if system == "Linux" and shutil.which("notify-send"):
                subprocess.run(["notify-send", title[:60], body[:250]], check=False, timeout=10)
                return True
            if system == "Windows":
                ps = ("[void][System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms');"
                      "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
                      f"$n.Visible=$true;$n.ShowBalloonTip(15000,'{_ps(title[:60])}','{_ps(body[:200])}',"
                      "[System.Windows.Forms.ToolTipIcon]::Info);Start-Sleep -s 16;$n.Dispose()")
                subprocess.Popen(["powershell", "-NoProfile", "-Command", ps])
                return True
        except Exception as e:
            log.debug("desktop notification failed: %s", e)
        return False

    def _console(self, items: List[Item], title: str) -> None:
        print(f"\n=== {title} ===")
        for it in items:
            print(f"\n* {it.title}\n  " + it.body.replace("\n", "\n  ") + (f"\n  {it.url}" if it.url else ""))


def _applescript(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _ps(s: str) -> str:
    return s.replace("'", "''").replace("\n", " ")
