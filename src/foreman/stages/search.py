"""Run lead searches queued from the dashboard: Places search per county, then queue results."""

from __future__ import annotations

import logging

from foreman import db
from foreman.context import Context
from foreman.stages import input as input_stage

log = logging.getLogger(__name__)


def claim_search(conn: db.Conn) -> dict | None:
    row = conn.execute(
        """
        UPDATE searches SET status='running', started_at=now()
         WHERE id = (SELECT id FROM searches
                      WHERE status='queued'
                         OR (status='running' AND started_at < now() - interval '30 minutes')
                      ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING *
        """
    ).fetchone()
    conn.commit()
    return row


def run_search(s: dict) -> None:
    """One fresh connection per county: a Places search can outlast an idle pooled connection."""
    found = added = known = 0
    for county in s["counties"]:
        where = f"{county}, {s['state']}"
        with db.connection() as conn:
            companies = input_stage.from_places(Context(conn=conn), s["query"], where,
                                                label=s["trade"], search_id=s["id"])
        with db.connection() as conn:
            stats = input_stage.ingest(conn, companies)
            found += len(companies)
            added += stats.inserted
            known += stats.merged
            conn.execute("UPDATE searches SET found=%s, added=%s, known=%s WHERE id=%s",
                         (found, added, known, s["id"]))
            conn.commit()
        log.info("search %s: %s: %d found, %d new", s["id"], where, len(companies),
                 stats.inserted)
    with db.connection() as conn:
        conn.execute("UPDATE searches SET status='done', finished_at=now() WHERE id=%s",
                     (s["id"],))
        conn.commit()


def run_queued() -> int:
    """Run every queued search. Returns how many ran."""
    n = 0
    while True:
        with db.connection() as conn:
            s = claim_search(conn)
        if s is None:
            return n
        try:
            run_search(s)
        except Exception as exc:  # noqa: BLE001 - recorded on the search for the dashboard
            log.exception("search %s failed", s["id"])
            with db.connection() as conn:
                conn.execute(
                    "UPDATE searches SET status='failed', error=%s, finished_at=now() WHERE id=%s",
                    (str(exc)[:500], s["id"]))
                conn.commit()
        n += 1
