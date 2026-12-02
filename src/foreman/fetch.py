"""Polite HTTP fetching: real User-Agent, robots.txt, per-host rate limit."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from foreman.config import get_settings

log = logging.getLogger(__name__)

MAX_BYTES = 3_000_000


@dataclass
class FetchResult:
    url: str  # final URL after redirects
    status: int
    html: str
    content_type: str


class Fetcher:
    def __init__(self, user_agent: str | None = None, host_delay: float | None = None,
                 client: httpx.Client | None = None):
        settings = get_settings()
        self.user_agent = user_agent or settings.user_agent
        self.host_delay = settings.host_delay_seconds if host_delay is None else host_delay
        self.client = client or httpx.Client(
            headers={
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            },
            follow_redirects=True,
            timeout=httpx.Timeout(20.0, connect=10.0),
        )
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def close(self) -> None:
        self.client.close()

    def _host_lock(self, host: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(host, threading.Lock())

    def _wait_turn(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            wait = self.host_delay - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last[host] = time.monotonic()

    def robots(self, url: str) -> RobotFileParser | None:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            try:
                with self._host_lock(parsed.netloc):
                    self._wait_turn(parsed.netloc)
                    resp = self.client.get(origin + "/robots.txt")
                if resp.status_code in (401, 403):
                    rp.disallow_all = True  # site forbids robots.txt itself: treat as no-crawl
                elif resp.status_code >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(resp.text.splitlines())
            except httpx.HTTPError:
                rp = None  # unreachable robots.txt: allowed, per convention
            self._robots[origin] = rp
        return self._robots[origin]

    def allowed(self, url: str) -> bool:
        rp = self.robots(url)
        return True if rp is None else rp.can_fetch(self.user_agent, url)

    def sitemaps(self, url: str) -> list[str]:
        rp = self.robots(url)
        return list(rp.site_maps() or []) if rp else []

    def get(self, url: str) -> FetchResult | None:
        """GET a page if robots.txt allows it. Returns None when disallowed."""
        if not self.allowed(url):
            log.info("robots.txt disallows %s", url)
            return None
        host = urlparse(url).netloc
        with self._host_lock(host):
            self._wait_turn(host)
            resp = self.client.get(url)
        ctype = resp.headers.get("content-type", "")
        body = resp.content[:MAX_BYTES].decode(resp.encoding or "utf-8", "replace")
        return FetchResult(url=str(resp.url), status=resp.status_code, html=body,
                           content_type=ctype)


def render_with_playwright(url: str, user_agent: str, timeout_ms: int = 25_000) -> str | None:
    """Render a JS-built page. Returns None if Playwright or its browser is not installed."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.warning("playwright not installed; skipping render of %s", url)
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(user_agent=user_agent)
                page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                return page.content()
            finally:
                browser.close()
    except PlaywrightError as exc:
        log.warning("playwright render failed for %s: %s", url, exc)
        return None
