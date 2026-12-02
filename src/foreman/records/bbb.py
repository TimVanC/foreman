"""BBB business profile: the "Business Management" / principal contacts section.

bbb.org's robots.txt disallows search URLs (anything with "?"), but allows profile pages.
So this source never searches BBB: it only follows a bbb.org profile link that the
company's own site already links to (badge links are common on trade sites).
"""

from __future__ import annotations

import logging
import re

from foreman import storage
from foreman.context import Context
from foreman.records.base import RecordFinding, register
from foreman.util.html import links, page_text

log = logging.getLogger(__name__)

PROFILE_RE = re.compile(r"^https?://(www\.)?bbb\.org/us/[^?#]+/profile/[^?#]+", re.I)
SECTION_RE = re.compile(
    r"(Business Management|Principal Contacts?|Customer Contacts?)\s*\n(.{0,600})", re.I | re.S
)
PERSON_RE = re.compile(
    r"^(?:(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+)?([A-Z][a-zA-Z'’.-]+(?: [A-Z][a-zA-Z'’.-]+){1,3}),[ ]*"
    r"([A-Za-z][A-Za-z /&-]{1,40})$"
)


def find_profile_links(ctx: Context, company_id: int) -> list[str]:
    pages = ctx.conn.execute(
        "SELECT url, storage_key FROM pages WHERE company_id=%s AND storage_key IS NOT NULL",
        (company_id,),
    ).fetchall()
    found: list[str] = []
    for page in pages:
        if not storage.exists(page["storage_key"]):
            continue
        for link in links(storage.load(page["storage_key"]), page["url"]):
            m = PROFILE_RE.match(link.url)
            if m and m.group(0) not in found:
                found.append(m.group(0))
    return found


def parse_profile(text: str) -> list[tuple[str, str, str]]:
    """[(name, role, snippet)] from a profile's visible text."""
    out = []
    for section in SECTION_RE.finditer(text):
        for line in section.group(2).splitlines():
            m = PERSON_RE.match(line.strip())
            if m is None:
                if out and line.strip().endswith(":"):
                    break  # next labelled field
                continue
            name, role = m.group(1).strip(), m.group(2).strip()
            if (name, role) not in [(a, b) for a, b, _ in out]:
                out.append((name, role, line.strip()))
    return out


@register("bbb")
class BBBSource:
    name = "bbb"

    def applies(self, company: dict) -> bool:
        return True

    def lookup(self, ctx: Context, company: dict) -> list[RecordFinding]:
        findings = []
        for url in find_profile_links(ctx, company["id"])[:1]:
            res = ctx.get_fetcher().get(url)
            if res is None or res.status >= 400:
                log.info("BBB profile unavailable (%s): %s", res.status if res else "robots", url)
                continue
            for name, role, snippet in parse_profile(page_text(res.html)):
                findings.append(RecordFinding(name, role, url, snippet, confidence=0.85))
        return findings
