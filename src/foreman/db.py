"""Database access: connections, migrations, and the company job queue."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from foreman.config import get_settings

IN_PROGRESS = ("crawling", "extracting", "enriching")
STALE_LOCK_MINUTES = 15

Conn = psycopg.Connection


def connect() -> Conn:
    settings = get_settings()
    settings.require("database_url")
    # Neon's pooled endpoint runs PgBouncer in transaction mode: no server-side
    # prepared statements.
    return psycopg.connect(settings.database_url, row_factory=dict_row, prepare_threshold=None)


@contextmanager
def connection() -> Iterator[Conn]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate(conn: Conn, migrations_dir: Path | None = None) -> list[str]:
    """Apply numbered .sql files not yet recorded in schema_migrations."""
    migrations_dir = migrations_dir or get_settings().migrations_dir
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    conn.commit()
    done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.stem in done:
            continue
        conn.execute(path.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
        conn.commit()
        applied.append(path.stem)
    return applied


def release_stale_locks(conn: Conn) -> int:
    cur = conn.execute(
        "UPDATE companies SET status='pending', locked_at=NULL, updated_at=now()"
        " WHERE status = ANY(%s) AND locked_at < now() - make_interval(mins => %s)",
        (list(IN_PROGRESS), STALE_LOCK_MINUTES),
    )
    conn.commit()
    return cur.rowcount


def claim_next(conn: Conn, max_attempts: int) -> dict[str, Any] | None:
    """Claim one pending company. Safe with many concurrent workers."""
    row = conn.execute(
        """
        UPDATE companies
           SET status='crawling', locked_at=now(), attempts=attempts+1,
               error=NULL, updated_at=now()
         WHERE id = (
               SELECT id FROM companies
                WHERE status='pending' AND attempts < %s
                ORDER BY id
                FOR UPDATE SKIP LOCKED
                LIMIT 1)
     RETURNING *
        """,
        (max_attempts,),
    ).fetchone()
    conn.commit()
    return row


def set_status(conn: Conn, company_id: int, status: str, error: str | None = None) -> None:
    conn.execute(
        "UPDATE companies SET status=%s, error=%s, updated_at=now(),"
        " locked_at = CASE WHEN %s THEN now() ELSE NULL END"
        " WHERE id=%s",
        (status, error, status in IN_PROGRESS, company_id),
    )
    conn.commit()


def add_note(conn: Conn, company_id: int, key: str, value: Any) -> None:
    conn.execute(
        "UPDATE companies SET notes = notes || jsonb_build_object(%s::text, %s::jsonb)"
        " WHERE id=%s",
        (key, Jsonb(value), company_id),
    )


def get_company(conn: Conn, company_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM companies WHERE id=%s", (company_id,)).fetchone()
    if row is None:
        raise LookupError(f"company {company_id} not found")
    return row
