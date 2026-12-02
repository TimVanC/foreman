"""Idempotent writes for pages, people, contacts and their provenance."""

from __future__ import annotations

import re
from typing import Any

from foreman.db import Conn
from foreman.util.names import split_name

# When the same email is found again, keep the strongest origin.
ORIGIN_RANK = {"scraped": 5, "records": 4, "hunter": 3, "places": 2, "pattern": 1}


def upsert_page(
    conn: Conn,
    company_id: int,
    url: str,
    *,
    page_type: str,
    http_status: int | None,
    html_hash: str | None,
    storage_key: str | None,
    rendered: bool = False,
) -> int:
    row = conn.execute(
        """
        INSERT INTO pages (company_id, url, page_type, http_status, html_hash, storage_key,
                           rendered, fetched_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, now())
        ON CONFLICT (company_id, url) DO UPDATE SET
            page_type=EXCLUDED.page_type, http_status=EXCLUDED.http_status,
            html_hash=EXCLUDED.html_hash, storage_key=EXCLUDED.storage_key,
            rendered=EXCLUDED.rendered, fetched_at=now()
        RETURNING id
        """,
        (company_id, url, page_type, http_status, html_hash, storage_key, rendered),
    ).fetchone()
    return row["id"]


def upsert_person(
    conn: Conn,
    company_id: int,
    full_name: str,
    *,
    role: str | None,
    confidence: float,
    evidence: str | None,
    is_decision_maker: bool | None = None,
) -> int:
    name = split_name(full_name)
    first, last = (name.first, name.last) if name else (None, None)
    full = name.full if name else full_name.strip()
    row = conn.execute(
        """
        INSERT INTO people (company_id, full_name, first_name, last_name, role, confidence,
                            evidence, is_decision_maker)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (company_id, lower(full_name)) DO NOTHING
        RETURNING id
        """,
        (company_id, full, first, last, role, confidence, evidence, is_decision_maker),
    ).fetchone()
    if row is not None:
        return row["id"]
    existing = conn.execute(
        "SELECT id, role, evidence, confidence, is_decision_maker FROM people"
        " WHERE company_id=%s AND lower(full_name)=lower(%s)",
        (company_id, full),
    ).fetchone()
    merged = merge_person(existing, {"role": role, "evidence": evidence,
                                     "confidence": confidence,
                                     "is_decision_maker": is_decision_maker})
    conn.execute(
        "UPDATE people SET role=%s, evidence=%s, confidence=%s, is_decision_maker=%s,"
        " updated_at=now() WHERE id=%s",
        (merged["role"], merged["evidence"], merged["confidence"],
         merged["is_decision_maker"], existing["id"]),
    )
    return existing["id"]


_HISTORICAL_ROLE = re.compile(r"found|establish|retired|former|late\b|deceased|original", re.I)


def merge_person(old: dict, new: dict) -> dict:
    """Combine two pages' view of one person.

    A page showing the person runs the business today beats a page that mentions them only in
    the company's history ("Founder", "established it in 1988"). A page that gives them a
    current non-decision role ("Senior Advisor") is not overridden that way; between such
    pages the more confident one wins, as before."""

    def historical(obs: dict) -> bool:
        role = obs["role"] or ""
        return obs["is_decision_maker"] is False and bool(_HISTORICAL_ROLE.search(role))

    if new["is_decision_maker"] is True and old["is_decision_maker"] is not True and (
        old["is_decision_maker"] is None or historical(old)
    ):
        winner = new
    elif old["is_decision_maker"] is True and new["is_decision_maker"] is not True and (
        new["is_decision_maker"] is None or historical(new)
    ):
        winner = old
    elif new["confidence"] > old["confidence"]:
        winner = new
    else:
        winner = old
    loser = old if winner is new else new
    return {
        "role": winner["role"] or loser["role"],
        "evidence": winner["evidence"] or loser["evidence"],
        "confidence": max(old["confidence"], new["confidence"]),
        "is_decision_maker": (winner["is_decision_maker"]
                              if winner["is_decision_maker"] is not None
                              else loser["is_decision_maker"]),
    }


def upsert_contact(
    conn: Conn,
    company_id: int,
    ctype: str,
    value: str,
    origin: str,
    *,
    person_id: int | None = None,
    pattern: str | None = None,
    pattern_rank: int | None = None,
    is_role_inbox: bool = False,
) -> int:
    """Insert or merge a contact. Never touches suppressed or verification fields."""
    value = value.strip().lower() if ctype == "email" else value.strip()
    existing = conn.execute(
        "SELECT id, origin, person_id FROM contacts WHERE company_id=%s AND type=%s AND value=%s",
        (company_id, ctype, value),
    ).fetchone()
    if existing is None:
        row = conn.execute(
            """
            INSERT INTO contacts (company_id, person_id, type, value, origin, pattern,
                                  pattern_rank, is_role_inbox)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (company_id, person_id, ctype, value, origin, pattern, pattern_rank, is_role_inbox),
        ).fetchone()
        return row["id"]
    keep_origin = (
        origin if ORIGIN_RANK[origin] > ORIGIN_RANK[existing["origin"]] else existing["origin"]
    )
    conn.execute(
        """
        UPDATE contacts SET origin=%s, person_id=COALESCE(%s, person_id),
               pattern=COALESCE(%s, pattern),
               pattern_rank=LEAST(COALESCE(pattern_rank, %s), COALESCE(%s, pattern_rank)),
               is_role_inbox=%s, updated_at=now()
         WHERE id=%s
        """,
        (keep_origin, person_id, pattern, pattern_rank, pattern_rank, is_role_inbox,
         existing["id"]),
    )
    return existing["id"]


def add_source(
    conn: Conn,
    entity_type: str,
    entity_id: int,
    field: str,
    source_url: str | None,
    snippet: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO sources (entity_type, entity_id, field, source_url, snippet)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (entity_type, entity_id, field, source_url) DO UPDATE SET
            snippet = EXCLUDED.snippet, fetched_at = now()
        """,
        (entity_type, entity_id, field, source_url, (snippet or "")[:1000] or None),
    )


def people_for(conn: Conn, company_id: int) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT * FROM people WHERE company_id=%s ORDER BY decision_maker_score DESC, id",
        (company_id,),
    ).fetchall()


def contacts_for(conn: Conn, company_id: int, ctype: str | None = None) -> list[dict[str, Any]]:
    if ctype:
        return conn.execute(
            "SELECT * FROM contacts WHERE company_id=%s AND type=%s ORDER BY id",
            (company_id, ctype),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM contacts WHERE company_id=%s ORDER BY id", (company_id,)
    ).fetchall()


def reset_derived(conn: Conn, company_id: int) -> None:
    """Clear people before re-extracting. Contacts stay (they are re-linked to people as the
    stages re-run), so verification results and Hunter lookups are not paid for twice.
    Only unverified pattern guesses are dropped, since the people they guessed for may go."""
    conn.execute(
        """
        DELETE FROM sources WHERE
            (entity_type='company' AND entity_id=%s AND field LIKE 'fact:%%')
         OR (entity_type='person' AND entity_id IN (SELECT id FROM people WHERE company_id=%s))
         OR (entity_type='contact' AND entity_id IN (
                SELECT id FROM contacts WHERE company_id=%s AND origin='pattern'
                   AND verification_status='unknown' AND NOT suppressed))
        """,
        (company_id, company_id, company_id),
    )
    conn.execute(
        "DELETE FROM contacts WHERE company_id=%s AND origin='pattern'"
        " AND verification_status='unknown' AND NOT suppressed",
        (company_id,),
    )
    conn.execute("UPDATE contacts SET person_id=NULL, is_best=false WHERE company_id=%s",
                 (company_id,))
    conn.execute("DELETE FROM people WHERE company_id=%s", (company_id,))
