"""CSV export for Joe. Suppressed contacts never leave the database."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from foreman.db import Conn

COLUMNS = [
    "company", "domain", "trade", "county", "owner_name", "role", "best_email",
    "email_status", "email_origin", "phone", "confidence", "evidence", "source_urls",
]

QUERY = """
SELECT c.id, c.name, c.domain, c.trade, c.county,
       p.full_name, p.role, p.decision_maker_score, p.evidence,
       e.value AS email, e.verification_status, e.origin AS email_origin,
       ph.value AS phone,
       (SELECT string_agg(DISTINCT s.source_url, ' ' ORDER BY s.source_url)
          FROM sources s
         WHERE s.source_url IS NOT NULL AND (
               (s.entity_type='person' AND s.entity_id = p.id)
            OR (s.entity_type='contact' AND s.entity_id IN (e.id, ph.id)))) AS source_urls
  FROM companies c
  LEFT JOIN people p ON p.company_id=c.id AND p.is_primary
  LEFT JOIN contacts e ON e.company_id=c.id AND e.type='email' AND e.is_best AND NOT e.suppressed
  LEFT JOIN contacts ph ON ph.company_id=c.id AND ph.type='phone' AND ph.is_best
                        AND NOT ph.suppressed
 WHERE c.status='done'
   AND (%(trade)s::text IS NULL OR c.trade ILIKE %(trade)s)
   AND (%(county)s::text IS NULL OR c.county ILIKE %(county)s)
 ORDER BY p.decision_maker_score DESC NULLS LAST, c.name
"""


@dataclass
class ExportFilters:
    min_confidence: float = 0.0
    verified_only: bool = False
    trade: str | None = None
    county: str | None = None


def to_row(r: dict) -> dict:
    return {
        "company": r["name"] or r["domain"],
        "domain": r["domain"],
        "trade": r["trade"] or "",
        "county": r["county"] or "",
        "owner_name": r["full_name"] or "",
        "role": r["role"] or "",
        "best_email": r["email"] or "",
        "email_status": r["verification_status"] or "",
        "email_origin": r["email_origin"] or "",
        "phone": r["phone"] or "",
        "confidence": f"{(r['decision_maker_score'] or 0):.2f}",
        "evidence": (r["evidence"] or "").replace("\n", " ")[:300],
        "source_urls": r["source_urls"] or "",
    }


def keep(r: dict, f: ExportFilters) -> bool:
    if (r["decision_maker_score"] or 0) < f.min_confidence:
        return False
    return not (f.verified_only and r["verification_status"] != "valid")


def rows(conn: Conn, f: ExportFilters) -> list[dict]:
    raw = conn.execute(QUERY, {"trade": f.trade, "county": f.county}).fetchall()
    return [to_row(r) for r in raw if keep(r, f)]


def write_csv(path: Path, data: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(data)
    return path
