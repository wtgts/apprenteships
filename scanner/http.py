"""Polite HTTP fetching with retries, per-site delays and optional browser rendering."""
from __future__ import annotations

import logging
import threading
import time
from typing import Dict, Optional
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; SW-Apprenticeship-Scanner/1.0; personal job-alert script; "
    "checks a few pages a day)"
)
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)


class Fetcher:
    def __init__(self, delay_seconds: float = 1.5, timeout: int = 30):
        self.delay = delay_seconds
        self.timeout = timeout
        self._last: Dict[str, float] = {}
        self._lock = threading.Lock()
        self.session = requests.Session()
        retry = Retry(total=3, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504),
                      allowed_methods=("GET", "POST"), respect_retry_after_header=True)
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-GB,en;q=0.9"})
        self._browser = None
        self._playwright = None
        self.render_available: Optional[bool] = None

    def _wait(self, url: str) -> None:
        host = urlparse(url).netloc
        with self._lock:
            last = self._last.get(host, 0.0)
            gap = time.time() - last
            if gap < self.delay:
                time.sleep(self.delay - gap)
            self._last[host] = time.time()

    def get(self, url: str, **kw) -> requests.Response:
        self._wait(url)
        kw.setdefault("timeout", self.timeout)
        return fix_encoding(self.session.get(url, **kw))

    def post(self, url: str, **kw) -> requests.Response:
        self._wait(url)
        kw.setdefault("timeout", self.timeout)
        return self.session.post(url, **kw)

    def get_html(self, url: str, render: str = "auto", browser_ua: bool = False) -> str:
        """render: never | auto | always. 'auto' renders with a browser only if the
        plain page looks empty (JavaScript-built pages)."""
        html = ""
        if render != "always":
            headers = {"User-Agent": BROWSER_UA} if browser_ua else None
            r = self.get(url, headers=headers)
            r.raise_for_status()
            html = r.text
            if render == "never" or not _looks_js_only(html):
                return html
        rendered = self.render(url)
        return rendered if rendered else html

    # ---- optional Playwright rendering
    def render(self, url: str) -> Optional[str]:
        if self.render_available is False:
            return None
        try:
            if self._browser is None:
                from playwright.sync_api import sync_playwright  # type: ignore
                self._playwright = sync_playwright().start()
                self._browser = self._playwright.chromium.launch()
            self.render_available = True
        except Exception as e:  # playwright not installed / no browser
            if self.render_available is None:
                log.info("Browser rendering unavailable (%s). Install Playwright to scan JavaScript pages.", e.__class__.__name__)
            self.render_available = False
            return None
        self._wait(url)
        page = self._browser.new_page(user_agent=BROWSER_UA)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            return page.content()
        finally:
            page.close()

    def close(self) -> None:
        try:
            if self._browser:
                self._browser.close()
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass


def fix_encoding(r: requests.Response) -> requests.Response:
    """Many sites send text/html without saying which character set they use. requests then
    assumes ISO-8859-1, which turns UTF-8 punctuation into junk ("we’re" becomes "weâ€™re")."""
    ctype = (r.headers.get("Content-Type") or "").lower()
    if "charset" not in ctype and ("html" in ctype or "json" in ctype or not ctype):
        try:
            r.content.decode("utf-8")
            r.encoding = "utf-8"
        except (UnicodeDecodeError, AttributeError):
            r.encoding = r.apparent_encoding
    return r


def _looks_js_only(html: str) -> bool:
    low = html.lower()
    if len(low) < 2500:
        return True
    text_ratio = low.count("<a ") + low.count("<p")
    return text_ratio < 8 and ("__next" in low or "ng-app" in low or "id=\"root\"" in low or "id=\"app\"" in low)
