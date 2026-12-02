"""Stage 6: verify owner emails with MillionVerifier. Catch-all is 'unverifiable', never 'valid'.

Order: each decision maker's scraped emails, then pattern candidates by rank, stopping at
the first valid address. Once a domain answers catch_all, the remaining addresses at that
domain are marked unverifiable without spending more credits.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from foreman import usage
from foreman.clients.millionverifier import Verification
from foreman.context import Context
from foreman.db import Conn, add_note
from foreman.stages import score

log = logging.getLogger(__name__)

REVERIFY_AFTER = timedelta(days=30)
MAX_UNATTRIBUTED = 2


def _fresh(c: dict) -> bool:
    return (
        c["verified_at"] is not None
        and c["verification_status"] != "unknown"
        and datetime.now(UTC) - c["verified_at"] < REVERIFY_AFTER
    )


def _save(conn: Conn, contact_id: int, status: str, raw: str) -> None:
    conn.execute(
        "UPDATE contacts SET verification_status=%s, verification_raw=%s, verified_at=now(),"
        " updated_at=now() WHERE id=%s",
        (status, raw, contact_id),
    )


def verification_queue(people: list[dict], emails: list[dict]) -> list[list[dict]]:
    """Groups of emails to try in order; verification stops at the first valid in a group."""
    groups = []
    for person in score.decision_makers(people):
        mine = [e for e in emails if e["person_id"] == person["id"] and not e["suppressed"]
                and not e["is_role_inbox"]]
        mine.sort(key=lambda e: (e["origin"] == "pattern", e["pattern_rank"] or 0, e["id"]))
        if mine:
            groups.append(mine)
    loose = [e for e in emails if e["person_id"] is None and not e["is_role_inbox"]
             and e["origin"] == "scraped" and not e["suppressed"]]
    groups.extend([e] for e in loose[:MAX_UNATTRIBUTED])
    return groups


def verify_one(ctx: Context, verifier, company: dict, contact: dict) -> Verification | None:
    try:
        v = verifier.verify(contact["value"])
    except Exception as exc:
        log.warning("verification failed for %s: %s", contact["value"], exc)
        return None
    usage.record(ctx.conn, "millionverifier", usage.MILLIONVERIFIER_USD,
                 company_id=company["id"], detail=contact["value"])
    _save(ctx.conn, contact["id"], v.status, v.raw)
    return v


def run(ctx: Context, company: dict, verifier=None) -> int:
    """Returns number of paid verification calls made."""
    verifier = verifier if verifier is not None else ctx.client("verifier")
    conn, domain = ctx.conn, company["domain"]
    if verifier is None:
        add_note(conn, company["id"], "verify", "skipped: MILLIONVERIFIER_API_KEY not set")
        conn.commit()
        return 0
    people = score.score_people(conn, company["id"])
    emails = conn.execute(
        "SELECT * FROM contacts WHERE company_id=%s AND type='email' ORDER BY id",
        (company["id"],),
    ).fetchall()
    catch_all = bool(company.get("catch_all"))
    calls = 0
    for group in verification_queue(people, emails):
        for contact in group:
            if _fresh(contact):
                if contact["verification_status"] == "valid":
                    break
                continue
            at_domain = contact["value"].endswith("@" + domain)
            if catch_all and at_domain:
                _save(conn, contact["id"], "unverifiable", "catch_all (domain)")
                continue
            v = verify_one(ctx, verifier, company, contact)
            calls += 1
            if v is None:
                continue
            if v.is_catch_all and at_domain:
                catch_all = True
                conn.execute("UPDATE companies SET catch_all=true WHERE id=%s", (company["id"],))
            if v.status == "valid":
                break
    if catch_all:
        # everything else at this domain inherits the verdict, free of charge
        conn.execute(
            "UPDATE contacts SET verification_status='unverifiable',"
            " verification_raw='catch_all (domain)', verified_at=now()"
            " WHERE company_id=%s AND type='email' AND verification_status='unknown'"
            " AND value LIKE %s",
            (company["id"], "%@" + domain),
        )
    elif calls:
        conn.execute("UPDATE companies SET catch_all=false WHERE id=%s AND catch_all IS NULL",
                     (company["id"],))
    conn.commit()
    return calls
