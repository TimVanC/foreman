"""Claim companies from the queue and run every stage, updating status as it goes."""

from __future__ import annotations

import logging
import threading
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from foreman import db, usage
from foreman.context import Context
from foreman.fetch import Fetcher
from foreman.stages import (
    crawl,
    draft,
    email_infer,
    extract,
    fallback,
    records,
    score,
    verify,
)

log = logging.getLogger(__name__)

# (name, status while running, function). Order matters.
STAGES: list[tuple[str, str, Callable]] = [
    ("crawl", "crawling", crawl.run),
    ("extract", "extracting", extract.run),
    ("records", "enriching", records.run),
    ("infer", "enriching", email_infer.run),
    ("verify", "enriching", verify.run),
    ("fallback", "enriching", fallback.run),
    ("score", "enriching", score.run),
    ("draft", "enriching", draft.run),
]
STAGE_NAMES = [s[0] for s in STAGES]


class CacheMissing(RuntimeError):
    """A re-run needs pages cached on another machine. Nothing was changed, so the company
    keeps its status."""


@dataclass
class RunStats:
    done: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    budget_paused: bool = False  # stopped because the monthly Claude cap was reached
    lock: threading.Lock = field(default_factory=threading.Lock)


def run_stages(ctx: Context, company: dict, start: str = "crawl") -> None:
    """Run stages from `start` to the end for one company. Raises on failure."""
    names = STAGE_NAMES[STAGE_NAMES.index(start):]
    if start == "extract":
        from foreman import repo, storage

        # Re-extracting clears people first; never do that on a machine without the cache
        # (e.g. Railway re-running a company crawled on a laptop).
        keys = [r["storage_key"] for r in ctx.conn.execute(
            "SELECT storage_key FROM pages WHERE company_id=%s AND storage_key IS NOT NULL",
            (company["id"],))]
        if keys and not any(storage.exists(k) for k in keys):
            raise CacheMissing("cached HTML is not on this machine; rerun from --stage crawl")
        repo.reset_derived(ctx.conn, company["id"])
        ctx.conn.commit()
    status = None
    for name, stage_status, fn in STAGES:
        if name not in names:
            continue
        if stage_status != status:
            db.set_status(ctx.conn, company["id"], stage_status)
            status = stage_status
        company = db.get_company(ctx.conn, company["id"])  # pick up fields earlier stages set
        log.info("%s: %s", company["domain"], name)
        fn(ctx, company)
    db.set_status(ctx.conn, company["id"], "done")


def process(ctx: Context, company: dict, stats: RunStats, start: str = "crawl") -> None:
    try:
        run_stages(ctx, company, start)
        with stats.lock:
            stats.done += 1
    except usage.BudgetExceeded as exc:
        # Not the company's fault: put it back in the queue untouched for next month.
        ctx.conn.rollback()
        log.warning("%s paused: %s", company["domain"], exc)
        ctx.conn.execute(
            "UPDATE companies SET status='pending', locked_at=NULL, error=NULL,"
            " attempts=greatest(attempts-1, 0), updated_at=now() WHERE id=%s",
            (company["id"],))
        ctx.conn.commit()
        with stats.lock:
            stats.budget_paused = True
    except Exception as exc:
        ctx.conn.rollback()
        detail = f"{type(exc).__name__}: {exc}"
        log.warning("%s failed: %s", company["domain"], detail)
        log.debug(traceback.format_exc())
        if not isinstance(exc, CacheMissing):
            db.set_status(ctx.conn, company["id"], "failed", detail[:1000])
        with stats.lock:
            stats.failed += 1
            stats.errors.append(f"{company['domain']}: {detail}")


def _worker(fetcher: Fetcher, stats: RunStats, limit: int | None, counter: list[int],
            on_progress: Callable[[], None] | None) -> None:
    conn = db.connect()
    ctx = Context(conn=conn, fetcher=fetcher)
    try:
        while True:
            with stats.lock:
                if limit is not None and counter[0] >= limit:
                    return
                counter[0] += 1
            if stats.budget_paused:
                return
            try:
                usage.check_claude_budget(conn, ctx.settings.claude_monthly_budget_usd)
            except usage.BudgetExceeded as exc:
                log.warning("queue paused: %s", exc)
                with stats.lock:
                    stats.budget_paused = True
                return
            company = db.claim_next(conn, ctx.settings.max_attempts)
            if company is None:
                return
            process(ctx, company, stats)
            if on_progress:
                on_progress()
    finally:
        conn.close()


def drain_queue(workers: int = 4, limit: int | None = None,
                on_progress: Callable[[], None] | None = None) -> RunStats:
    """Process pending companies until the queue is empty (or `limit` claimed)."""
    with db.connection() as conn:
        released = db.release_stale_locks(conn)
        if released:
            log.info("released %d stale locks", released)
    stats = RunStats()
    fetcher = Fetcher()  # shared, so per-host rate limits hold across workers
    counter = [0]
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_worker, fetcher, stats, limit, counter, on_progress)
                       for _ in range(workers)]
            for f in futures:
                f.result()
    finally:
        fetcher.close()
    return stats


def rerun(stage: str, company_ids: list[int], *, force: bool = False,
          redraft: bool = True) -> RunStats:
    """Re-run `stage` and everything after it, from cached pages (no re-crawl unless
    stage == 'crawl')."""
    if stage not in STAGE_NAMES:
        raise ValueError(f"unknown stage {stage!r}; choose from {', '.join(STAGE_NAMES)}")
    stats = RunStats()
    with db.connection() as conn:
        # A re-run means inputs changed (prompt, config, people), so drafts are regenerated;
        # approved or sent drafts are kept unless force is set.
        ctx = Context(conn=conn, options={"regenerate_drafts": redraft, "force": force})
        for cid in company_ids:
            process(ctx, db.get_company(conn, cid), stats, start=stage)
        if ctx.fetcher:
            ctx.fetcher.close()
    return stats
