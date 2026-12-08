"""Stage 7: Hunter Email Finder, only when no owner email is verified yet."""

from __future__ import annotations

import logging

from foreman import repo, usage
from foreman.context import Context
from foreman.db import add_note
from foreman.stages import score, verify
from foreman.util.names import person_key, split_name

log = logging.getLogger(__name__)


def needs_fallback(people: list[dict], emails: list[dict]) -> dict | None:
    """The person to look up, or None when an owner email is already valid."""
    makers = score.decision_makers(people, limit=1)
    if not makers:
        return None
    top = makers[0]
    if any(e["person_id"] == top["id"] and e["verification_status"] == "valid" for e in emails):
        return None
    if split_name(top["full_name"]) is None:
        return None
    return top


def run(ctx: Context, company: dict, hunter=None, verifier=None) -> bool:
    """Returns True when Hunter was called."""
    conn = ctx.conn
    people = score.score_people(conn, company["id"])
    emails = repo.contacts_for(conn, company["id"], "email")
    person = needs_fallback(people, emails)
    if person is None:
        return False
    hunter = hunter if hunter is not None else ctx.client("hunter")
    if hunter is None:
        add_note(conn, company["id"], "hunter", "skipped: HUNTER_API_KEY not set")
        conn.commit()
        return False
    name = split_name(person["full_name"])
    looked_up = (company.get("notes") or {}).get("hunter_lookups") or {}
    key = person_key(person["full_name"])
    if key in looked_up:
        # Already paid for this person: re-link the earlier result instead of calling again.
        if looked_up[key]:
            conn.execute(
                "UPDATE contacts SET person_id=%s WHERE company_id=%s AND value=%s",
                (person["id"], company["id"], looked_up[key]),
            )
            conn.commit()
        return False
    capped = usage.over_budget(conn, "hunter", ctx.settings.hunter_monthly_budget_usd)
    if capped:
        # Hunter is a last resort; the company still finishes without it. Re-run these
        # next month with: foreman rerun --stage fallback
        log.info("hunter skipped for %s: %s", company["domain"], capped)
        add_note(conn, company["id"], "hunter", f"skipped: {capped}")
        conn.commit()
        return False
    try:
        found = hunter.find(company["domain"], name.first, name.last)
    except Exception as exc:
        log.warning("hunter failed for %s: %s", company["domain"], exc)
        add_note(conn, company["id"], "hunter", f"error: {exc}")
        conn.commit()
        return True
    usage.record(conn, "hunter", usage.HUNTER_FINDER_USD, company_id=company["id"],
                 detail=person["full_name"])
    add_note(conn, company["id"], "hunter_lookups",
             {**looked_up, key: found.email if found else None})
    if found is None:
        conn.commit()
        return True
    cid = repo.upsert_contact(conn, company["id"], "email", found.email, "hunter",
                              person_id=person["id"])
    repo.add_source(conn, "contact", cid, "email",
                    found.sources[0] if found.sources else "https://hunter.io",
                    f"Hunter email finder, score {found.score}")
    contact = conn.execute("SELECT * FROM contacts WHERE id=%s", (cid,)).fetchone()
    verifier = verifier if verifier is not None else ctx.client("verifier")
    if verifier is not None and contact["verification_status"] == "unknown":
        company = {**company, **conn.execute(
            "SELECT catch_all FROM companies WHERE id=%s", (company["id"],)).fetchone()}
        if company.get("catch_all") and found.email.endswith("@" + company["domain"]):
            verify._save(conn, cid, "unverifiable", "catch_all (domain)")
        else:
            verify.verify_one(ctx, verifier, company, contact)
    conn.commit()
    return True
