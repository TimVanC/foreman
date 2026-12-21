"""foreman: run, export, rerun, and housekeeping commands."""

from __future__ import annotations

import logging
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from foreman import db, settings_store
from foreman.config import ROOT, get_settings
from foreman.context import Context
from foreman.stages import export as export_stage
from foreman.stages import input as input_stage
from foreman.stages import search as search_stage
from foreman.stages import send as send_stage
from foreman.worker import STAGE_NAMES, drain_queue, rerun

app = typer.Typer(add_completion=False, help="Find owner-level contacts for trade companies.")
console = Console()


@app.callback()
def main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,  # hosts like Railway label stderr lines as errors
    )
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _default_export_path() -> Path:
    return ROOT / "exports" / f"foreman-{datetime.now():%Y%m%d-%H%M}.csv"


@app.command()
def migrate() -> None:
    """Apply pending SQL migrations."""
    with db.connection() as conn:
        applied = db.migrate(conn)
    console.print(f"applied: {', '.join(applied)}" if applied else "schema up to date")


@app.command()
def run(
    csv_path: Annotated[Path | None, typer.Option("--csv", help="CSV with a url column")] = None,
    places: Annotated[str | None, typer.Option("--places", help='e.g. "HVAC contractors"')] = None,
    county: Annotated[str | None, typer.Option(help='e.g. "Morris County, NJ"')] = None,
    trade: Annotated[str | None, typer.Option(help="Trade for CSV rows without one")] = None,
    state: Annotated[str | None, typer.Option(help="State for CSV rows without one")] = None,
    workers: Annotated[int, typer.Option(min=1, max=16)] = 4,
    limit: Annotated[int | None, typer.Option(help="Process at most N companies")] = None,
    max_places: Annotated[int, typer.Option(help="Places results cap (max 60)")] = 60,
    out: Annotated[Path | None, typer.Option(help="Export path")] = None,
    no_export: Annotated[bool, typer.Option("--no-export")] = False,
) -> None:
    """Load companies (CSV or Places), enrich everything pending, export a CSV."""
    if places and not county:
        raise typer.BadParameter("--places needs --county")
    with db.connection() as conn:
        db.migrate(conn)
        settings_store.apply(conn)
        companies: list[input_stage.CompanyIn] = []
        if csv_path:
            companies += input_stage.read_csv(csv_path, trade=trade, county=county, state=state)
        if places:
            companies += input_stage.from_places(Context(conn=conn), places, county,
                                                 max_results=max_places)
        if companies:
            s = input_stage.ingest(conn, companies)
            console.print(f"input: {s.inserted} new, {s.merged} already known, {s.skipped} skipped")
    # Drafts queued by hand go out one every five minutes while the rest of the run works.
    queued = threading.Thread(target=_send_queued, name="send-queue", daemon=True)
    queued.start()
    searches = search_stage.run_queued()  # lead searches started from the dashboard
    if searches:
        console.print(f"searches: {searches} run")
    stats = drain_queue(workers=workers, limit=limit)
    console.print(f"enriched: {stats.done} done, {stats.failed} failed")
    if stats.budget_paused:
        console.print("[yellow]paused: this month's Claude budget is used up;"
                      " queued companies wait for next month[/yellow]")
    for err in stats.errors[:20]:
        console.print(f"  [red]failed[/red] {err}")
    _recheck()
    queued.join()
    _auto_send()
    if not no_export:
        export(out=out or _default_export_path())


def _recheck() -> None:
    """Re-check lead emails when someone asked for it in the dashboard's Settings."""
    from foreman.stages import recheck

    with db.connection() as conn:
        settings_store.apply(conn)
        stats = recheck.run(conn)
    if stats is not None:
        console.print(f"email re-check: {stats.summary()}")


def _send_queued() -> None:
    """Send the drafts queued in the dashboard (own connection: runs in a thread)."""
    try:
        with db.connection() as conn:
            stats = send_stage.send_queued(conn)
    except Exception:
        logging.getLogger(__name__).exception("queued sending failed")
        return
    if stats.stopped != "nothing queued" or stats.sent or stats.skipped:
        console.print(f"queued sending: {stats.sent} sent, {stats.skipped} taken out"
                      f" ({stats.stopped})")


def _auto_send() -> None:
    """Send what automatic sending allows right now (nothing unless it is switched on)."""
    with db.connection() as conn:
        sent = send_stage.run(conn)
    if sent.stopped != "off":
        console.print(f"automatic sending: {sent.sent} sent ({sent.stopped or 'more waiting'})")


@app.command()
def send(
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="List what is waiting; send nothing")] = False,
) -> None:
    """Send drafts that automatic sending allows right now. Does nothing unless it is
    switched on in the dashboard's Settings."""
    with db.connection() as conn:
        db.migrate(conn)
    if not dry_run:
        _auto_send()
        return
    with db.connection() as conn:
        cfg = conn.execute("SELECT enabled, paused_reason, since FROM auto_send").fetchone()
        waiting = send_stage.queue(conn, cfg["since"]) if cfg["enabled"] else []
    state = "off" if not cfg["enabled"] else "paused" if cfg["paused_reason"] else "on"
    console.print(f"automatic sending is {state}; {len(waiting)} draft(s) waiting")
    for w in waiting:
        console.print(f"  {w['recipient']}  ({w['domain']})")


@app.command()
def export(
    out: Annotated[Path | None, typer.Option(help="Output CSV path")] = None,
    min_confidence: Annotated[float, typer.Option(min=0, max=1)] = 0.0,
    verified_only: Annotated[bool, typer.Option("--verified-only")] = False,
    trade: Annotated[str | None, typer.Option()] = None,
    county: Annotated[str | None, typer.Option()] = None,
) -> None:
    """Export done companies to CSV. Suppressed contacts are never exported."""
    filters = export_stage.ExportFilters(min_confidence, verified_only, trade, county)
    with db.connection() as conn:
        data = export_stage.rows(conn, filters)
    path = export_stage.write_csv(out or _default_export_path(), data)
    console.print(f"exported {len(data)} rows to {path}")


@app.command(name="rerun")
def rerun_cmd(
    stage: Annotated[str, typer.Option(help=f"One of: {', '.join(STAGE_NAMES)}")],
    domain: Annotated[list[str] | None, typer.Option(help="Only these domains")] = None,
    status: Annotated[str, typer.Option(help="Which companies when no --domain")] = "done",
    force: Annotated[bool, typer.Option("--force", help="Also redraft approved/sent")] = False,
    unsure_owners: Annotated[bool, typer.Option(
        "--unsure-owners",
        help="Only done companies with named people but no main contact, or someone marked "
             "not a decision maker")] = False,
    redraft: Annotated[bool, typer.Option(
        "--redraft/--no-redraft",
        help="Rewrite every draft (default), or only where the main contact changed")] = True,
) -> None:
    """Re-run a stage and everything after it, from cached HTML."""
    with db.connection() as conn:
        settings_store.apply(conn)
        if unsure_owners:
            ids = [r["id"] for r in conn.execute(
                """SELECT c.id FROM companies c
                    WHERE c.status='done'
                      AND EXISTS (SELECT 1 FROM people p WHERE p.company_id=c.id)
                      AND (NOT EXISTS (SELECT 1 FROM people p
                                        WHERE p.company_id=c.id AND p.is_primary)
                           OR EXISTS (SELECT 1 FROM people p
                                       WHERE p.company_id=c.id AND p.is_decision_maker IS FALSE))
                    ORDER BY c.id""")]
        elif domain:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM companies WHERE domain = ANY(%s)", (domain,))]
        else:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM companies WHERE status=%s ORDER BY id", (status,))]
    stats = rerun(stage, ids, force=force, redraft=redraft)
    console.print(f"rerun {stage}: {stats.done} done, {stats.failed} failed")
    for err in stats.errors[:20]:
        console.print(f"  [red]failed[/red] {err}")


@app.command(name="draft")
def draft_cmd(
    company: Annotated[str, typer.Option("--company", help="Company domain")],
    force: Annotated[bool, typer.Option("--force", help="Redraft even if approved/sent")] = False,
) -> None:
    """Draft (or redraft) the outreach email for one company. Sends nothing."""
    from foreman.stages import draft as draft_stage
    from foreman.util.domains import domain_of

    with db.connection() as conn:
        db.migrate(conn)
        settings_store.apply(conn)
        row = conn.execute("SELECT * FROM companies WHERE domain=%s",
                           (domain_of(company) or company,)).fetchone()
        if row is None:
            raise typer.BadParameter(f"{company} is not in Foreman")
        ctx = Context(conn=conn, options={"regenerate_drafts": True, "force": force})
        outcome = draft_stage.run(ctx, row)
        console.print(f"{row['domain']}: {outcome}")
        d = draft_stage.current_draft(conn, row["id"])
        if d is not None and not outcome.startswith("skipped"):
            console.print()
            console.print(f"[bold]Subject:[/bold] {d['subject']}")
            console.print()
            console.print(draft_stage.full_body(d["body"], d["signature"]), markup=False)
            if d["review_notes"]:
                console.print()
                console.print("[yellow]Needs review:[/yellow]")
                console.print(d["review_notes"], markup=False)


@app.command()
def retry() -> None:
    """Send failed companies (under the attempt limit) back to pending."""
    with db.connection() as conn:
        n = conn.execute(
            "UPDATE companies SET status='pending', updated_at=now()"
            " WHERE status='failed' AND attempts < %s",
            (get_settings().max_attempts,),
        ).rowcount
    console.print(f"{n} companies back to pending")


@app.command()
def suppress(value: Annotated[str, typer.Argument(help="Email or phone to suppress")]) -> None:
    """Flag a contact so it is never exported again (opt-outs, removal requests)."""
    with db.connection() as conn:
        n = conn.execute(
            "UPDATE contacts SET suppressed=true, is_best=false, updated_at=now()"
            " WHERE lower(value)=lower(%s)",
            (value.strip(),),
        ).rowcount
    console.print(f"suppressed {n} contact row(s)" if n else "no matching contact found")


@app.command()
def status() -> None:
    """Queue counts, hit rates, and cost per company."""
    with db.connection() as conn:
        counts = conn.execute(
            "SELECT status, count(*) n FROM companies GROUP BY status ORDER BY status"
        ).fetchall()
        rates = conn.execute(
            """
            SELECT count(*) AS done,
                   count(*) FILTER (WHERE EXISTS (SELECT 1 FROM people p
                        WHERE p.company_id=c.id AND p.is_primary)) AS owner_name,
                   count(*) FILTER (WHERE EXISTS (SELECT 1 FROM contacts e
                        WHERE e.company_id=c.id AND e.type='email' AND e.is_best
                          AND e.verification_status='valid')) AS verified_email,
                   count(*) FILTER (WHERE EXISTS (SELECT 1 FROM contacts e
                        WHERE e.company_id=c.id AND e.is_best)) AS any_contact
              FROM companies c WHERE status='done'
            """
        ).fetchone()
        cost = conn.execute(
            "SELECT provider, sum(cost_usd) usd, count(DISTINCT company_id) companies"
            " FROM api_usage GROUP BY provider ORDER BY provider"
        ).fetchall()
    t = Table("status", "companies")
    for r in counts:
        t.add_row(r["status"], str(r["n"]))
    console.print(t)
    done = rates["done"] or 0
    if done:
        def pct(k: str) -> str:
            return f"{rates[k]}/{done} ({100 * rates[k] / done:.0f}%)"

        console.print(f"owner name found:  {pct('owner_name')}  (target 80%)")
        console.print(f"verified email:    {pct('verified_email')}  (target 50%)")
        console.print(f"any usable contact:{pct('any_contact')}  (target 85%)")
    total = sum(float(r["usd"]) for r in cost)
    for r in cost:
        console.print(f"cost {r['provider']}: ${float(r['usd']):.4f}")
    if done:
        console.print(f"cost per done company: ${total / done:.4f}  (target < $0.10)")


if __name__ == "__main__":
    app()
