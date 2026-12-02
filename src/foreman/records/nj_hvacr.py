"""NJ Division of Consumer Affairs license lookup (newjersey.mylicense.com).

The public search is person-only (no business-name search), so this source confirms
people already found on the company site: it searches each candidate's first + last name
under the profession that matches the company's trade, and records a license holder.

Status: the form field names and results table id (#datagrid_results) were read from the
live site on 2026-12-02, but test searches returned zero rows, so the row parsing has not
been confirmed against a real hit. Disabled by default (FOREMAN_ENABLED_RECORD_SOURCES);
enable after checking one known licensee by hand.
"""

from __future__ import annotations

import logging

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from foreman import repo
from foreman.context import Context
from foreman.records.base import RecordFinding, register
from foreman.stages import score
from foreman.util.names import name_key, split_name

log = logging.getLogger(__name__)

SEARCH_URL = "https://newjersey.mylicense.com/verification/Search.aspx"
TRADE_PROFESSION = {
    "hvac": "HVACR",
    "heating": "HVACR",
    "cooling": "HVACR",
    "plumb": "Master Plumbers",
    "electric": "Electrical Contractors",
}
MAX_LOOKUPS = 3


def profession_for(trade: str | None) -> str | None:
    trade = (trade or "").lower()
    return next((p for key, p in TRADE_PROFESSION.items() if key in trade), None)


def parse_results(html: str) -> list[dict]:
    """Rows of #datagrid_results: Full Name | License Number | Profession | License Type |
    License Status | City | State."""
    rows = []
    for tr in HTMLParser(html).css("#datagrid_results tr"):
        cells = [td.text(strip=True) for td in tr.css("td")]
        if len(cells) < 7:
            continue  # header and pager rows
        rows.append(dict(zip(
            ["full_name", "license_no", "profession", "license_type", "status", "city", "state"],
            cells[:7], strict=False,
        )))
    return rows


@register("nj_hvacr")
class NJLicenseSource:
    name = "nj_hvacr"

    def applies(self, company: dict) -> bool:
        return (company.get("state") or "NJ").upper() in ("NJ", "NEW JERSEY") and bool(
            profession_for(company.get("trade"))
        )

    def _search(self, ctx: Context, first: str, last: str, profession: str) -> list[dict]:
        fetcher = ctx.get_fetcher()
        if not fetcher.allowed(SEARCH_URL):
            return []
        form = fetcher.get(SEARCH_URL)
        if form is None or form.status >= 400:
            return []
        tree = HTMLParser(form.html)
        data = {
            n.attributes["name"]: n.attributes.get("value") or ""
            for n in tree.css("input[type=hidden]")
            if n.attributes.get("name")
        }
        data.update({
            "t_web_lookup__profession_name": profession,
            "t_web_lookup__license_type_name": "",
            "t_web_lookup__first_name": first.upper(),
            "t_web_lookup__last_name": last.upper(),
            "t_web_lookup__license_no": "",
            "t_web_lookup__addr_city": "",
            "sch_button": "Search",
        })
        fetcher._wait_turn("newjersey.mylicense.com")
        resp = fetcher.client.post(form.url, data=data)
        return parse_results(resp.text) if resp.status_code < 400 else []

    def lookup(self, ctx: Context, company: dict) -> list[RecordFinding]:
        profession = profession_for(company.get("trade"))
        people = score.decision_makers(repo.people_for(ctx.conn, company["id"]), limit=MAX_LOOKUPS)
        findings = []
        for p in people:
            n = split_name(p["full_name"])
            if n is None:
                continue
            for row in self._search(ctx, n.first, n.last, profession):
                if name_key(row["full_name"]) != name_key(p["full_name"]):
                    continue
                active = "active" in row["status"].lower()
                findings.append(RecordFinding(
                    full_name=p["full_name"],
                    role=f"License holder ({row['license_type'] or profession})",
                    source_url=SEARCH_URL,
                    snippet=f"{row['full_name']} | {row['license_no']} | {row['license_type']}"
                            f" | {row['status']} | {row['city']}",
                    confidence=0.8 if active else 0.5,
                ))
        return findings
