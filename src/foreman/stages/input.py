"""Stage 1: load companies from a CSV of URLs or a Google Places search. Dedupe by domain."""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass
from pathlib import Path

from foreman import repo, usage
from foreman.context import Context
from foreman.db import Conn
from foreman.util.contacts import normalize_phone
from foreman.util.domains import domain_of, is_company_domain, normalize_url

log = logging.getLogger(__name__)

URL_COLUMNS = ("url", "website", "domain", "site", "web")


@dataclass
class CompanyIn:
    website: str
    name: str | None = None
    trade: str | None = None
    county: str | None = None
    state: str | None = None
    phone: str | None = None
    places_id: str | None = None
    search_id: int | None = None

    @property
    def domain(self) -> str:
        return domain_of(self.website)


@dataclass
class IngestStats:
    inserted: int = 0
    merged: int = 0
    skipped: int = 0


def read_csv(path: Path, *, trade: str | None = None, county: str | None = None,
             state: str | None = None) -> list[CompanyIn]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return []
        cols = {c.lower().strip(): c for c in reader.fieldnames}
        url_col = next((cols[c] for c in URL_COLUMNS if c in cols), None)
        if url_col is None:
            raise ValueError(f"{path} needs one of these columns: {', '.join(URL_COLUMNS)}")

        def col(row: dict, name: str) -> str | None:
            key = cols.get(name)
            value = (row.get(key) or "").strip() if key else ""
            return value or None

        out = []
        for row in reader:
            url = (row.get(url_col) or "").strip()
            if not url:
                continue
            out.append(
                CompanyIn(
                    website=normalize_url(url),
                    name=col(row, "name") or col(row, "company"),
                    trade=col(row, "trade") or trade,
                    county=col(row, "county") or county,
                    state=col(row, "state") or state,
                    phone=col(row, "phone"),
                )
            )
        return out


def from_places(ctx: Context, trade: str, county: str, *, max_results: int = 60,
                label: str | None = None, search_id: int | None = None) -> list[CompanyIn]:
    """Search Places for `trade` (the search phrase, e.g. "plumbers") in `county`. `label` is
    the trade stored on each company (e.g. "Plumbing"); it defaults to the search phrase."""
    from foreman.clients import places

    query = f"{trade} in {county}"
    found, n_requests = places.search(query, max_results=max_results)
    usage.record(ctx.conn, "places", n_requests * usage.PLACES_TEXT_SEARCH_USD,
                 detail=query, units=n_requests)
    state = county.rsplit(",", 1)[-1].strip() if "," in county else None
    out = []
    for p in found:
        if not p.website:
            log.info("skipping %s: no website on Places", p.name)
            continue
        out.append(
            CompanyIn(website=p.website, name=p.name, trade=label or trade, county=county,
                      state=state, phone=p.phone, places_id=p.place_id, search_id=search_id)
        )
    return out


def upsert_company(conn: Conn, c: CompanyIn) -> tuple[int, bool]:
    """Insert or fill in blanks on an existing company. Returns (id, inserted)."""
    row = conn.execute(
        """
        INSERT INTO companies (domain, website, name, trade, county, state, phone, places_id,
                               search_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (domain) DO UPDATE SET
            website   = COALESCE(companies.website, EXCLUDED.website),
            name      = COALESCE(companies.name, EXCLUDED.name),
            trade     = COALESCE(companies.trade, EXCLUDED.trade),
            county    = COALESCE(companies.county, EXCLUDED.county),
            state     = COALESCE(companies.state, EXCLUDED.state),
            phone     = COALESCE(companies.phone, EXCLUDED.phone),
            places_id = COALESCE(companies.places_id, EXCLUDED.places_id),
            search_id = COALESCE(companies.search_id, EXCLUDED.search_id),
            updated_at = now()
        RETURNING id, (xmax = 0) AS inserted
        """,
        (c.domain, c.website, c.name, c.trade, c.county, c.state,
         normalize_phone(c.phone or "") or c.phone, c.places_id, c.search_id),
    ).fetchone()
    return row["id"], row["inserted"]


def ingest(conn: Conn, companies: list[CompanyIn]) -> IngestStats:
    stats = IngestStats()
    seen: set[str] = set()
    blocked = [r["domain"] for r in conn.execute("SELECT domain FROM blocked_domains").fetchall()]
    for c in companies:
        domain = c.domain
        # Never-email list (migration 011): such a company isn't even researched.
        if any(domain == b or domain.endswith("." + b) for b in blocked):
            stats.skipped += 1
            continue
        if not is_company_domain(domain) or domain in seen:
            stats.skipped += 1
            continue
        seen.add(domain)
        company_id, inserted = upsert_company(conn, c)
        if c.phone and c.places_id:
            phone = normalize_phone(c.phone)
            if phone:
                cid = repo.upsert_contact(conn, company_id, "phone", phone, "places")
                repo.add_source(conn, "contact", cid, "phone",
                                f"https://www.google.com/maps/place/?q=place_id:{c.places_id}",
                                "Google Places listing")
        if inserted:
            stats.inserted += 1
        else:
            stats.merged += 1
    conn.commit()
    return stats
