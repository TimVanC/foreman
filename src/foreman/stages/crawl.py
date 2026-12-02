"""Stage 2: fetch the homepage plus about/team/contact pages, cache raw HTML."""

from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from foreman import repo, storage
from foreman.context import Context
from foreman.fetch import Fetcher, FetchResult, render_with_playwright
from foreman.util.domains import domain_of
from foreman.util.html import links, looks_js_rendered

log = logging.getLogger(__name__)

PAGE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "about": ("about", "our-story", "our_story", "ourstory", "story", "history", "who-we-are",
              "why-us", "company"),
    "team": ("team", "staff", "leadership", "meet", "owner", "people", "crew", "management",
             "family"),
    "contact": ("contact",),
}
# Paths that look like keyword matches but are not company pages.
_SKIP = re.compile(
    r"\.(pdf|jpe?g|png|gif|webp|svg|zip|docx?|xlsx?)$|/(wp-content|wp-json|feed|tag|category|"
    r"cart|checkout|login|account|blog/page)/",
    re.I,
)
TYPE_ORDER = {"home": 0, "about": 1, "team": 2, "contact": 3}


class CrawlError(RuntimeError):
    pass


def classify(url: str, anchor_text: str = "") -> str | None:
    path = urlparse(url).path.lower()
    text = anchor_text.lower()
    if path in ("", "/"):
        return "home"
    for page_type, words in PAGE_KEYWORDS.items():
        if any(w in path for w in words) or any(w.replace("-", " ") in text for w in words):
            return page_type
    return None


def parse_sitemap(xml: str) -> tuple[list[str], list[str]]:
    """Returns (page_urls, child_sitemaps)."""
    tree = HTMLParser(xml)
    pages = [n.text(strip=True) for n in tree.css("url > loc")]
    children = [n.text(strip=True) for n in tree.css("sitemap > loc")]
    return pages, children


def select_pages(
    home_url: str,
    home_links: list[tuple[str, str]],
    sitemap_urls: list[str],
    domain: str,
    max_pages: int,
) -> list[tuple[str, str]]:
    """Pick which URLs to fetch: (url, page_type), homepage first. Pure function."""
    picked: dict[str, str] = {home_url.rstrip("/"): "home"}
    candidates = list(home_links) + [(u, "") for u in sitemap_urls]
    for url, text in candidates:
        if len(picked) >= max_pages:
            break
        clean = url.split("?", 1)[0].rstrip("/")
        if not clean.startswith("http") or domain_of(clean) != domain or _SKIP.search(clean):
            continue
        # skip deep paths (blog posts, service-area pages) unless clearly a team page
        depth = len([p for p in urlparse(clean).path.split("/") if p])
        page_type = classify(clean, text)
        if page_type is None or page_type == "home" or depth > 2:
            continue
        picked.setdefault(clean, page_type)
    items = sorted(picked.items(), key=lambda kv: TYPE_ORDER.get(kv[1], 9))
    return items[:max_pages]


def _fetch_home(fetcher: Fetcher, domain: str, website: str | None) -> FetchResult:
    tries = [website] if website else []
    tries += [f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"]
    last_error = "no response"
    for url in dict.fromkeys(t for t in tries if t):
        try:
            res = fetcher.get(url)
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            continue
        if res is None:
            raise CrawlError(f"robots.txt disallows {url}")
        if res.status < 400 and "html" in res.content_type.lower():
            return res
        last_error = f"HTTP {res.status} at {url}"
    raise CrawlError(f"homepage unreachable for {domain} ({last_error})")


def _sitemap_urls(fetcher: Fetcher, home: str) -> list[str]:
    origin = "{0.scheme}://{0.netloc}".format(urlparse(home))
    queue = fetcher.sitemaps(home) or [origin + "/sitemap.xml"]
    pages: list[str] = []
    fetched = 0
    while queue and fetched < 4:
        sm = queue.pop(0)
        fetched += 1
        try:
            res = fetcher.get(sm)
        except httpx.HTTPError:
            continue
        if res is None or res.status >= 400:
            continue
        found, children = parse_sitemap(res.html)
        pages.extend(found)
        # page sitemaps first; skip product/post sitemaps
        queue.extend(c for c in children if not re.search(r"post|product|tag|categor", c, re.I))
    return pages


def _store(ctx: Context, company_id: int, url: str, page_type: str, res: FetchResult | None,
           html: str | None = None, rendered: bool = False) -> None:
    html = html if html is not None else (res.html if res else None)
    ok = res is not None and res.status < 400 and html
    digest, key = storage.save(html) if ok else (None, None)
    repo.upsert_page(ctx.conn, company_id, url, page_type=page_type,
                     http_status=res.status if res else None, html_hash=digest,
                     storage_key=key, rendered=rendered)


def run(ctx: Context, company: dict) -> int:
    """Crawl one company. Returns number of pages cached."""
    fetcher = ctx.get_fetcher()
    domain = company["domain"]
    home = _fetch_home(fetcher, domain, company.get("website"))
    home_html, rendered = home.html, False
    if looks_js_rendered(home_html):
        html = render_with_playwright(home.url, ctx.settings.user_agent)
        if html:
            home_html, rendered = html, True
    _store(ctx, company["id"], home.url.rstrip("/"), "home", home, home_html, rendered)

    home_links = [(lk.url, lk.text) for lk in links(home_html, home.url)]
    try:
        sitemap = _sitemap_urls(fetcher, home.url)
    except Exception:  # sitemap trouble never blocks the crawl
        log.debug("sitemap read failed for %s", domain, exc_info=True)
        sitemap = []
    targets = select_pages(home.url, home_links, sitemap, domain_of(home.url) or domain,
                           ctx.settings.max_pages)
    cached = 1
    for url, page_type in targets:
        if page_type == "home":
            continue
        try:
            res = fetcher.get(url)
        except httpx.HTTPError as exc:
            log.info("fetch failed %s: %s", url, exc)
            continue
        if res is None:
            continue
        html = res.html
        page_rendered = False
        if res.status < 400 and rendered and looks_js_rendered(html):
            html = render_with_playwright(url, ctx.settings.user_agent) or html
            page_rendered = True
        _store(ctx, company["id"], url, page_type, res, html, page_rendered)
        cached += res.status < 400
    ctx.conn.commit()
    return cached
