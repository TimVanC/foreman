"""Automatic sending: drafts that passed every check go out from the connected Zoho mailbox.

Off unless someone turns it on in the dashboard's Settings. Guardrails, all in the
`auto_send` row (migration 007):

* only drafts in the `auto_send_queue` view (validated draft, MillionVerifier-valid best
  email, never emailed, not suppressed), written after the switch was turned on;
* at most `daily_cap` emails a day from that mailbox, counting ones sent by hand;
* at least `gap_seconds` between emails, and only inside business hours;
* any failure pauses sending until a person looks; nothing is retried blindly.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from foreman.clients.zoho import MailError, MailRejected, MailUnknown
from foreman.config import get_settings
from foreman.db import Conn
from foreman.email_html import logo_email
from foreman.stages.draft import full_body

log = logging.getLogger(__name__)

MAX_PER_RUN = 2          # the worker runs every 5 minutes; two sends a gap apart fit in one run
LEASE_MINUTES = 15


class Mailer(Protocol):
    def send(self, sender: dict[str, Any], to: str, subject: str, text: str,
             html: str | None = None) -> str | None: ...


@dataclass
class SendStats:
    sent: int = 0
    stopped: str = ""  # why this run sent no more


def in_window(cfg: dict[str, Any], now: datetime) -> bool:
    """Is `now` inside the sending hours (local to the configured time zone)?"""
    local = now.astimezone(ZoneInfo(cfg["timezone"]))
    if cfg["weekdays_only"] and local.isoweekday() > 5:
        return False
    return cfg["start_hour"] <= local.hour < cfg["end_hour"]


def day_start(cfg: dict[str, Any], now: datetime) -> datetime:
    """Midnight today in the configured time zone."""
    local = now.astimezone(ZoneInfo(cfg["timezone"]))
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def _state(conn: Conn) -> dict[str, Any] | None:
    return conn.execute(
        """SELECT a.*, s.data_center, s.from_address, s.account_id, s.client_id,
                  s.client_secret_enc, s.refresh_token_enc, s.signature, s.display_name,
                  s.logo_signature
             FROM auto_send a LEFT JOIN mail_senders s ON s.username = a.username"""
    ).fetchone()


def signature_for(draft_signature: str | None, sender: dict[str, Any]) -> str | None:
    """The signature an email goes out with. A draft whose body was hand-edited stores no
    signature (the edited text has its own), and keeps it that way. Otherwise the sending
    mailbox's own signature wins over the default from The pitch."""
    if draft_signature is None:
        return None
    return (sender.get("signature") or "").strip() or draft_signature


def _why_not(cfg: dict[str, Any] | None) -> str:
    if cfg is None or not cfg["enabled"]:
        return "off"
    if cfg["paused_reason"]:
        return "paused"
    if not cfg["from_address"]:
        return "no mailbox connected"
    return ""


def queue(conn: Conn, since: datetime | None, limit: int | None = None) -> list[dict[str, Any]]:
    """Drafts waiting to be sent automatically, oldest first."""
    return conn.execute(
        """SELECT q.draft_id, q.recipient, c.domain
             FROM auto_send_queue q JOIN companies c ON c.id = q.company_id
            WHERE q.created_at >= %s
            ORDER BY q.draft_id LIMIT %s""",
        (since or datetime.now(UTC), limit),
    ).fetchall()


def _pause(conn: Conn, reason: str) -> None:
    log.warning("automatic sending paused: %s", reason)
    conn.execute("UPDATE auto_send SET paused_reason=%s, paused_at=now()", (reason[:500],))
    conn.commit()


def run(conn: Conn, *, mailer: Mailer | None = None, now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] = time.sleep, max_sends: int = MAX_PER_RUN) -> SendStats:
    """Send what is due right now. Safe to call on every worker run."""
    now = now or (lambda: datetime.now(UTC))
    stats = SendStats()
    cfg = _state(conn)
    conn.commit()
    stats.stopped = _why_not(cfg)
    if stats.stopped:
        return stats
    if mailer is None:
        secret = get_settings().mail_secret
        if not secret:
            log.warning("automatic sending is on, but this worker has no MAIL_SECRET")
            stats.stopped = "no MAIL_SECRET on this worker"
            return stats
        from foreman.clients.zoho import ZohoMail

        mailer = ZohoMail(secret)

    leased = conn.execute(
        "UPDATE auto_send SET running_at=now(), last_run_at=now()"
        " WHERE running_at IS NULL OR running_at < now() - make_interval(mins => %s)"
        " RETURNING id", (LEASE_MINUTES,)).fetchone()
    conn.commit()
    if leased is None:
        stats.stopped = "another worker is sending"
        return stats
    try:
        _send_due(conn, mailer, now, sleep, max_sends, stats)
    finally:
        conn.rollback()
        conn.execute("UPDATE auto_send SET running_at=NULL")
        conn.commit()
    log.info("automatic sending: %d sent (%s)", stats.sent, stats.stopped or "more waiting")
    return stats


def _send_due(conn: Conn, mailer: Mailer, now: Callable[[], datetime],
              sleep: Callable[[float], None], max_sends: int, stats: SendStats) -> None:
    while stats.sent < max_sends:
        cfg = _state(conn)  # re-read: someone may have switched it off while we waited
        stats.stopped = _why_not(cfg)
        if stats.stopped:
            return
        assert cfg is not None
        if not in_window(cfg, now()):
            stats.stopped = "outside sending hours"
            return
        sent = conn.execute(
            "SELECT count(*) FILTER (WHERE sent_at >= %s) AS today,"
            "       extract(epoch FROM now() - max(sent_at)) AS since_last"
            "  FROM drafts WHERE lower(sent_from) = lower(%s)",
            (day_start(cfg, now()), cfg["from_address"])).fetchone()
        if sent["today"] >= cfg["daily_cap"]:
            stats.stopped = f"daily cap of {cfg['daily_cap']} reached"
            return
        nxt = queue(conn, cfg["since"], limit=1)
        conn.commit()
        if not nxt:
            stats.stopped = "nothing waiting"
            return
        since_last = sent["since_last"]
        wait = 0.0 if since_last is None else cfg["gap_seconds"] - float(since_last)
        if wait > 0:
            sleep(min(wait, cfg["gap_seconds"]))
            stats.stopped = _why_not(_state(conn))  # switched off while we waited?
            conn.commit()
            if stats.stopped:
                return
        if not _send_one(conn, mailer, cfg, nxt[0], stats):
            return


def _send_one(conn: Conn, mailer: Mailer, cfg: dict[str, Any], item: dict[str, Any],
              stats: SendStats) -> bool:
    """Claim and send one draft. False means stop this run."""
    draft_id, to = item["draft_id"], item["recipient"]
    # Claim it, re-checking the rules in the same statement: a person may have edited, sent
    # or rejected it (or suppressed the address) since the queue was read.
    d = conn.execute(
        "UPDATE drafts SET sending_at=now(), send_error=NULL"
        " WHERE id=%s AND id IN (SELECT draft_id FROM auto_send_queue"
        "                          WHERE lower(recipient)=lower(%s))"
        " RETURNING subject, body, signature", (draft_id, to)).fetchone()
    conn.commit()
    if d is None:
        return True  # no longer eligible; look for the next one
    signature = signature_for(d["signature"], cfg)
    # With the mailbox's logo switched on the email goes out as HTML; a hand-edited draft
    # (no separate signature) stays plain text.
    html = logo_email(d["body"], signature) if cfg.get("logo_signature") else None
    try:
        message_id = mailer.send(cfg, to, d["subject"], full_body(d["body"], signature),
                                 **({"html": html} if html else {}))
    except Exception as exc:
        conn.rollback()
        _failed(conn, exc, draft_id, to, item["domain"])
        stats.stopped = "paused"
        return False
    conn.execute(
        "UPDATE drafts SET status='sent', sent_at=now(), sent_by=%s, sent_from=%s, sent_to=%s,"
        " provider_message_id=%s, signature=%s, sent_auto=true, sending_at=NULL, updated_at=now()"
        " WHERE id=%s",
        (cfg["username"], cfg["from_address"], to, message_id, signature, draft_id))
    conn.commit()
    stats.sent += 1
    log.info("sent draft %s to %s (%s)", draft_id, to, item["domain"])
    return True


def _failed(conn: Conn, exc: Exception, draft_id: int, to: str, domain: str) -> None:
    """Record a failed send and pause. Every failure pauses: a person decides what's next."""
    if isinstance(exc, MailRejected):
        # Zoho refused this message: back to review so it isn't tried again as it is.
        conn.execute(
            "UPDATE drafts SET sending_at=NULL, send_error=%s, status='needs_review',"
            " review_notes=concat_ws(E'\\n', review_notes, %s::text), updated_at=now()"
            " WHERE id=%s",
            (str(exc)[:500], f"Automatic send failed: {exc}"[:500], draft_id))
        _pause(conn, f"The email to {to} ({domain}) was refused. {exc}")
    elif isinstance(exc, MailError) and not isinstance(exc, MailUnknown):
        # Nothing left the building (credentials, network): the draft stays in the queue.
        conn.execute("UPDATE drafts SET sending_at=NULL, send_error=%s WHERE id=%s",
                     (str(exc)[:500], draft_id))
        _pause(conn, str(exc))
    else:
        # No clear answer (or something unexpected) after the request left: it may have gone
        # out. Keep the claim so it is never re-sent automatically.
        why = str(exc) if isinstance(exc, MailUnknown) else f"{type(exc).__name__}: {exc}"
        conn.execute("UPDATE drafts SET send_error=%s WHERE id=%s", (why[:500], draft_id))
        _pause(conn, f"Not sure whether the email to {to} ({domain}) went out. {why} "
                     "Check the Sent folder in Zoho Mail; if it is there, approve that draft "
                     "and mark it as sent, otherwise send it by hand.")
