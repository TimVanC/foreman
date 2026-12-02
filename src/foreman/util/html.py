"""HTML helpers: readable text for the LLM, and link extraction for the crawler."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

_DROP = "script, style, noscript, svg, iframe, template, form select"


@dataclass(frozen=True)
class Link:
    url: str
    text: str


def page_text(html: str, max_chars: int = 30_000) -> str:
    """Visible text with line breaks preserved between blocks. Header/footer are kept:
    small-business sites often put the owner's name and email in the footer."""
    tree = HTMLParser(html)
    for node in tree.css(_DROP):
        node.decompose()
    root = tree.body or tree.root
    if root is None:
        return ""
    text = root.text(separator="\n")
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln and (not out or out[-1] != ln):
            out.append(ln)
    return "\n".join(out)[:max_chars]


def title(html: str) -> str:
    node = HTMLParser(html).css_first("title")
    return node.text(strip=True) if node else ""


def links(html: str, base_url: str) -> list[Link]:
    tree = HTMLParser(html)
    out: list[Link] = []
    seen: set[str] = set()
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url, _ = urldefrag(urljoin(base_url, href))
        if url in seen:
            continue
        seen.add(url)
        out.append(Link(url=url, text=a.text(strip=True)[:120]))
    return out


def looks_js_rendered(html: str) -> bool:
    """True when the static HTML has almost no readable text (site built in JS)."""
    text = page_text(html)
    if len(text) >= 400:
        return False
    lowered = html.lower()
    return len(text) < 150 or "enable javascript" in lowered or 'id="root"></div>' in lowered


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()
