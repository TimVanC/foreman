"""Re-check the email addresses of leads that have an unsent draft.

Asked for in the dashboard's Settings (auto_send.recheck_requested_at, migration 012) and run
by the worker on its next pass. Every such address goes back to MillionVerifier, whatever
its earlier result, so a lead found a while ago is confirmed again before anything is sent.
An address that no longer verifies drops out of the automatic-sending queue by itself: the
queue only holds 'valid' addresses.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field

from foreman import usage
from foreman.context import Context
from foreman.db import Conn

log = logging.getLogger(__name__)

STALE_MINUTES = 30
LABELS = {"valid": "verified", "unverifiable": "can't confirm", "risky": "risky",
          "unknown": "no answer", "invalid": "invalid"}


@dataclass
class RecheckStats:
    checked: int = 0
    changed: int = 0
    failed: int = 0
    results: Counter = field(default_factory=Counter)

    def summary(self) -> str:
        if not self.checked and not self.failed:
            return "No leads with an unsent draft to check."
        parts = [f"{self.results[s]} {LABELS[s]}" for s in LABELS if self.results[s]]
        text = f"{self.checked} checked: {', '.join(parts) or 'none'}. {self.changed} changed."
        if self.failed:
            text += f" {self.failed} couldn't be checked and keep their earlier result."
        return text


def targets(conn: Conn) -> list[dict]:
    """The address each unsent draft would go to: the newest draft of every done company."""
    return conn.execute(
        """SELECT e.id, e.value, e.verification_status, c.id AS company_id, c.domain
             FROM companies c
             JOIN LATERAL (SELECT * FROM drafts WHERE company_id = c.id
                            ORDER BY id DESC LIMIT 1) d ON true
             JOIN contacts e ON e.id = d.contact_id AND e.type = 'email' AND NOT e.suppressed
            WHERE c.status = 'done' AND d.sent_at IS NULL
              AND d.status IN ('draft', 'needs_review', 'approved')
            ORDER BY e.id"""
    ).fetchall()


def _claim(conn: Conn) -> bool:
    row = conn.execute(
        """UPDATE auto_send SET recheck_started_at = now()
            WHERE recheck_requested_at IS NOT NULL
              AND (recheck_done_at IS NULL OR recheck_done_at < recheck_requested_at)
              AND (recheck_started_at IS NULL OR recheck_started_at < recheck_requested_at
                   OR recheck_started_at < now() - make_interval(mins => %s))
        RETURNING id""", (STALE_MINUTES,)).fetchone()
    conn.commit()
    return row is not None


def _finish(conn: Conn, summary: str) -> None:
    conn.execute("UPDATE auto_send SET recheck_done_at = now(), recheck_summary = %s",
                 (summary[:500],))
    conn.commit()


def run(conn: Conn, verifier=None) -> RecheckStats | None:
    """Run a requested re-check. None when nobody asked (or another worker has it)."""
    if not _claim(conn):
        return None
    ctx = Context(conn=conn)
    verifier = verifier if verifier is not None else ctx.client("verifier")
    stats = RecheckStats()
    if verifier is None:
        _finish(conn, "Not run: the MillionVerifier key isn't set (Settings, API keys).")
        return stats
    for t in targets(conn):
        try:
            v = verifier.verify(t["value"])
        except Exception as exc:
            log.warning("re-check failed for %s: %s", t["value"], exc)
            stats.failed += 1
            continue
        usage.record(conn, "millionverifier", usage.MILLIONVERIFIER_USD,
                     company_id=t["company_id"], detail=t["value"])
        conn.execute(
            "UPDATE contacts SET verification_status=%s, verification_raw=%s, verified_at=now(),"
            " updated_at=now() WHERE id=%s", (v.status, v.raw, t["id"]))
        if v.is_catch_all and t["value"].lower().endswith("@" + t["domain"]):
            conn.execute("UPDATE companies SET catch_all=true WHERE id=%s", (t["company_id"],))
        conn.commit()
        stats.checked += 1
        stats.results[v.status] += 1
        stats.changed += v.status != t["verification_status"]
    _finish(conn, stats.summary())
    log.info("email re-check: %s", stats.summary())
    return stats
