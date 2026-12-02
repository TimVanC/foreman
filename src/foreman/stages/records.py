"""Stage 4: run every enabled public-records source. Sources fail soft."""

from __future__ import annotations

import logging

from foreman import repo
from foreman.context import Context
from foreman.db import add_note
from foreman.records import bbb, nj_hvacr  # noqa: F401  (registers sources)
from foreman.records.base import REGISTRY

log = logging.getLogger(__name__)


def run(ctx: Context, company: dict) -> int:
    """Returns number of findings stored."""
    stored = 0
    for name in ctx.settings.record_sources:
        factory = REGISTRY.get(name)
        if factory is None:
            log.warning("unknown record source %r", name)
            continue
        source = factory()
        if not source.applies(company):
            continue
        try:
            findings = source.lookup(ctx, company)
        except Exception as exc:  # a broken source never fails the pipeline
            log.warning("record source %s failed for %s: %s", name, company["domain"], exc)
            ctx.conn.rollback()
            add_note(ctx.conn, company["id"], f"records.{name}", f"error: {exc}"[:300])
            ctx.conn.commit()
            continue
        for f in findings:
            pid = repo.upsert_person(ctx.conn, company["id"], f.full_name, role=f.role,
                                     confidence=f.confidence, evidence=f.snippet)
            repo.add_source(ctx.conn, "person", pid, f"record:{name}", f.source_url, f.snippet)
            stored += 1
        ctx.conn.commit()
    return stored
