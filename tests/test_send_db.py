"""Automatic sending against a real Postgres (same throwaway schema as test_pipeline_db)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from foreman.clients.zoho import MailError, MailRejected, MailUnknown
from foreman.stages import send
from foreman.stages.input import CompanyIn, ingest

from .conftest import TEST_DB_URL

pytestmark = pytest.mark.skipif(not TEST_DB_URL, reason="TEST_DATABASE_URL not set")

FRIDAY_10AM = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)   # New York
FRIDAY_8PM = datetime(2026, 12, 12, 1, 0, tzinfo=UTC)


class FakeMailer:
    def __init__(self, fail: Exception | None = None):
        self.sent: list[tuple[str, str, str]] = []
        self.fail = fail

    def send(self, sender, to, subject, text):
        if self.fail:
            raise self.fail
        assert sender["from_address"] == "joe@vanhaus.test"
        self.sent.append((to, subject, text))
        return f"m{len(self.sent)}"


def lead(conn, n: int, *, status="draft", verification="valid", created="now()") -> int:
    """A done company with a main contact, a best email and one draft. Returns the draft id."""
    domain = f"shop{n}.test"
    ingest(conn, [CompanyIn(website=f"https://{domain}", name=f"Shop {n}", trade="HVAC",
                            state="NJ")])
    cid = conn.execute("UPDATE companies SET status='done' WHERE domain=%s RETURNING id",
                       (domain,)).fetchone()["id"]
    pid = conn.execute(
        "INSERT INTO people (company_id, full_name, role, is_primary, is_decision_maker,"
        " decision_maker_score) VALUES (%s, 'Mike Kowalski', 'Owner', true, true, 0.9)"
        " RETURNING id", (cid,)).fetchone()["id"]
    eid = conn.execute(
        "INSERT INTO contacts (company_id, person_id, type, value, origin, verification_status,"
        " is_best) VALUES (%s, %s, 'email', %s, 'scraped', %s, true) RETURNING id",
        (cid, pid, f"mike@{domain}", verification)).fetchone()["id"]
    did = conn.execute(
        "INSERT INTO drafts (company_id, person_id, contact_id, subject, opener, body, signature,"
        f" prompt_version, model, status, created_at) VALUES (%s, %s, %s, %s, 'o', 'Hi Mike,',"
        f" 'Joe', 'v', 'm', %s, {created}) RETURNING id",
        (cid, pid, eid, f"subject {n}", status)).fetchone()["id"]
    conn.commit()
    return did


def turn_on(conn, **over) -> None:
    conn.execute(
        "INSERT INTO mail_senders (username, data_center, from_address, account_id, client_id,"
        " client_secret_enc, refresh_token_enc) VALUES ('joe', 'com', 'joe@vanhaus.test', '1',"
        " 'c', 'x', 'x') ON CONFLICT DO NOTHING")
    conn.execute("UPDATE auto_send SET enabled=true, username='joe',"
                 " since=now() - interval '1 hour'")
    for k, v in over.items():
        conn.execute(f"UPDATE auto_send SET {k}=%s", (v,))
    conn.commit()


def go(conn, mailer, when=FRIDAY_10AM, **kw):
    naps: list[float] = []
    stats = send.run(conn, mailer=mailer, now=lambda: when, sleep=naps.append, **kw)
    return stats, naps


def status(conn, draft_id) -> str:
    return conn.execute("SELECT status FROM drafts WHERE id=%s", (draft_id,)).fetchone()["status"]


def test_off_by_default_sends_nothing(conn):
    lead(conn, 1)
    mailer = FakeMailer()
    stats, _ = go(conn, mailer)
    assert stats.stopped == "off" and mailer.sent == []


def test_sends_validated_drafts_to_verified_emails_only(conn):
    ok = lead(conn, 1)
    flagged = lead(conn, 2, status="needs_review")
    catch_all = lead(conn, 3, verification="unverifiable")
    unchecked = lead(conn, 4, verification="unknown")
    older = lead(conn, 5, created="now() - interval '2 days'")  # written before it was on
    retargeted = lead(conn, 6)
    conn.execute("UPDATE drafts SET to_email='someone@else.test' WHERE id=%s", (retargeted,))
    opted_out = lead(conn, 7)
    conn.execute("UPDATE contacts SET suppressed=true WHERE value='mike@shop7.test'")
    not_primary = lead(conn, 8)
    conn.execute("UPDATE people SET is_primary=false WHERE company_id="
                 "(SELECT company_id FROM drafts WHERE id=%s)", (not_primary,))
    turn_on(conn)

    mailer = FakeMailer()
    stats, _ = go(conn, mailer, max_sends=10)
    assert mailer.sent == [("mike@shop1.test", "subject 1", "Hi Mike,\nJoe")]
    assert stats.sent == 1 and stats.stopped == "nothing waiting"
    d = conn.execute("SELECT * FROM drafts WHERE id=%s", (ok,)).fetchone()
    assert (d["status"], d["sent_to"], d["sent_from"], d["sent_by"], d["sent_auto"]) == \
        ("sent", "mike@shop1.test", "joe@vanhaus.test", "joe", True)
    assert d["provider_message_id"] == "m1" and d["sending_at"] is None
    for other, expected in [(flagged, "needs_review"), (catch_all, "draft"), (unchecked, "draft"),
                            (older, "draft"), (retargeted, "draft"), (opted_out, "draft"),
                            (not_primary, "draft")]:
        assert status(conn, other) == expected
    assert conn.execute("SELECT running_at FROM auto_send").fetchone()["running_at"] is None

    # Nothing goes twice, and the same address at another company is never emailed again.
    dupe = lead(conn, 9)
    conn.execute("UPDATE contacts SET value='mike@shop1.test' WHERE value='mike@shop9.test'")
    conn.commit()
    stats, _ = go(conn, mailer, max_sends=10)
    assert stats.sent == 0 and len(mailer.sent) == 1 and status(conn, dupe) == "draft"


def test_sends_with_the_mailbox_signature(conn):
    lead(conn, 1)
    edited = lead(conn, 2)
    conn.execute("UPDATE drafts SET body='Hi Mike,\nJoe', signature=NULL WHERE id=%s", (edited,))
    turn_on(conn)
    conn.execute("UPDATE mail_senders SET signature='Joe C.' WHERE username='joe'")
    conn.commit()
    mailer = FakeMailer()
    go(conn, mailer, max_sends=10)
    assert sorted(t for _, _, t in mailer.sent) == ["Hi Mike,\nJoe", "Hi Mike,\nJoe C."]
    sigs = {r["signature"] for r in conn.execute("SELECT signature FROM drafts")}
    assert sigs == {"Joe C.", None}  # stored as sent


def test_daily_cap_counts_everything_sent_from_the_mailbox_today(conn):
    first, second, third = lead(conn, 1), lead(conn, 2), lead(conn, 3)
    turn_on(conn, daily_cap=2, gap_seconds=30)
    # Joe already sent one by hand earlier today (and one yesterday, which doesn't count).
    for n, when in [(4, FRIDAY_10AM.replace(hour=14, minute=5)),
                    (5, FRIDAY_10AM.replace(day=10))]:
        d = lead(conn, n)
        conn.execute("UPDATE drafts SET status='sent', sent_at=%s, sent_from='joe@vanhaus.test',"
                     " sent_to=%s WHERE id=%s", (when, f"mike@shop{n}.test", d))
    conn.commit()
    mailer = FakeMailer()
    stats, _ = go(conn, mailer, max_sends=10)
    assert stats.sent == 1 and stats.stopped == "daily cap of 2 reached"
    assert [status(conn, d) for d in (first, second, third)] == ["sent", "draft", "draft"]


def test_waits_between_emails_and_stops_after_two_a_run(conn):
    for n in (1, 2, 3):
        lead(conn, n)
    turn_on(conn)
    mailer = FakeMailer()
    stats, naps = go(conn, mailer)
    assert stats.sent == 2 and len(mailer.sent) == 2
    assert len(naps) == 1 and 110 < naps[0] <= 120   # the gap before the second email
    # The next run starts right after: it waits out the gap first too.
    stats, naps = go(conn, mailer)
    assert len(naps) >= 1 and stats.sent >= 1


def test_only_during_business_hours(conn):
    d = lead(conn, 1)
    turn_on(conn)
    mailer = FakeMailer()
    stats, _ = go(conn, mailer, when=FRIDAY_8PM)
    assert stats.stopped == "outside sending hours" and mailer.sent == []
    assert status(conn, d) == "draft"
    assert conn.execute("SELECT last_run_at FROM auto_send").fetchone()["last_run_at"] is not None


def test_a_failure_pauses_sending_until_someone_resumes(conn):
    first, second = lead(conn, 1), lead(conn, 2)
    turn_on(conn)
    stats, _ = go(conn, FakeMailer(fail=MailError("Zoho wouldn't renew access (invalid_code).")))
    assert stats.sent == 0 and stats.stopped == "paused"
    row = conn.execute("SELECT * FROM auto_send").fetchone()
    assert "invalid_code" in row["paused_reason"] and row["running_at"] is None
    d = conn.execute("SELECT * FROM drafts WHERE id=%s", (first,)).fetchone()
    assert d["status"] == "draft" and d["sending_at"] is None and "invalid_code" in d["send_error"]

    mailer = FakeMailer()
    stats, _ = go(conn, mailer)
    assert stats.stopped == "paused" and mailer.sent == []

    conn.execute("UPDATE auto_send SET paused_reason=NULL, paused_at=NULL")  # Resume in Settings
    conn.commit()
    stats, _ = go(conn, mailer)
    assert stats.sent == 2 and status(conn, first) == status(conn, second) == "sent"


def test_refused_email_goes_back_for_review(conn):
    d = lead(conn, 1)
    turn_on(conn)
    go(conn, FakeMailer(fail=MailRejected("Zoho didn't send the email: Invalid recipient")))
    row = conn.execute("SELECT * FROM drafts WHERE id=%s", (d,)).fetchone()
    assert row["status"] == "needs_review" and "Invalid recipient" in row["review_notes"]
    assert "shop1.test" in conn.execute("SELECT paused_reason FROM auto_send").fetchone()[
        "paused_reason"]


@pytest.mark.parametrize("failure", [MailUnknown("Zoho Mail didn't answer (ReadTimeout)."),
                                     ValueError("boom")])
def test_unknown_outcome_is_never_sent_again_automatically(conn, failure):
    d = lead(conn, 1)
    turn_on(conn)
    stats, _ = go(conn, FakeMailer(fail=failure))
    assert stats.stopped == "paused"
    assert "Not sure whether" in conn.execute(
        "SELECT paused_reason FROM auto_send").fetchone()["paused_reason"]
    conn.execute("UPDATE auto_send SET paused_reason=NULL")
    conn.commit()
    mailer = FakeMailer()
    stats, _ = go(conn, mailer)
    assert mailer.sent == [] and stats.stopped == "nothing waiting" and status(conn, d) == "draft"


def test_one_worker_sends_at_a_time(conn):
    lead(conn, 1)
    turn_on(conn)
    conn.execute("UPDATE auto_send SET running_at=now()")
    conn.commit()
    mailer = FakeMailer()
    stats, _ = go(conn, mailer)
    assert stats.stopped == "another worker is sending" and mailer.sent == []
    conn.execute("UPDATE auto_send SET running_at=now() - interval '20 minutes'")  # it crashed
    conn.commit()
    stats, _ = go(conn, mailer)
    assert stats.sent == 1


def test_no_secret_on_this_worker_sends_nothing(conn, monkeypatch):
    lead(conn, 1)
    turn_on(conn)
    monkeypatch.delenv("MAIL_SECRET", raising=False)
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    from foreman.config import get_settings

    get_settings.cache_clear()
    stats = send.run(conn, now=lambda: FRIDAY_10AM)
    assert stats.sent == 0 and "MAIL_SECRET" in stats.stopped
    assert conn.execute("SELECT last_run_at FROM auto_send").fetchone()["last_run_at"] is None


def test_blocked_domains_are_never_queued_or_ingested(conn):
    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    draft_id = lead(conn, 1)
    assert [q["draft_id"] for q in send.queue(conn, long_ago)] == [draft_id]
    conn.execute("INSERT INTO blocked_domains (domain) VALUES ('shop1.test')")
    assert send.queue(conn, long_ago) == []
    assert conn.execute("SELECT is_blocked_domain('Bob@Mail.RSEEnergyGroup.com') AS b"
                        ).fetchone()["b"] is True
    stats = ingest(conn, [CompanyIn(website="https://www.rseenergygroup.com/", name="RSE")])
    assert stats.inserted == 0 and stats.skipped == 1


class FakeVerifier:
    def __init__(self, answers: dict[str, str]):
        self.answers, self.seen = answers, []

    def verify(self, email):
        from foreman.clients.millionverifier import Verification, map_result

        self.seen.append(email)
        raw = self.answers.get(email, "ok")
        if raw == "boom":
            raise RuntimeError("timeout")
        return Verification(email, map_result(raw), raw, raw == "catch_all")


def test_recheck_runs_once_when_asked_and_updates_the_queue(conn):
    from foreman.stages import recheck

    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    lead(conn, 1)
    lead(conn, 2)
    lead(conn, 3, verification="unverifiable")
    emails = {t["domain"]: t["value"] for t in recheck.targets(conn)}
    assert len(emails) == 3 and len(send.queue(conn, long_ago)) == 2
    verifier = FakeVerifier({emails["shop1.test"]: "invalid", emails["shop3.test"]: "ok",
                             emails["shop2.test"]: "boom"})
    assert recheck.run(conn, verifier) is None and verifier.seen == []  # nobody asked

    conn.execute("UPDATE auto_send SET recheck_requested_at = now()")
    conn.commit()
    stats = recheck.run(conn, verifier)
    assert (stats.checked, stats.changed, stats.failed) == (2, 2, 1)
    assert sorted(q["domain"] for q in send.queue(conn, long_ago)) == ["shop2.test", "shop3.test"]
    row = conn.execute("SELECT recheck_done_at, recheck_summary FROM auto_send").fetchone()
    assert row["recheck_done_at"]
    assert row["recheck_summary"].startswith("2 checked: 1 verified, 1 invalid")
    assert recheck.run(conn, verifier) is None  # done until someone asks again


def test_a_lead_marked_as_contacted_is_never_queued(conn):
    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    lead(conn, 1)
    assert len(send.queue(conn, long_ago)) == 1
    conn.execute("UPDATE companies SET contacted_at = now(), contacted_by = 'joe'")
    assert send.queue(conn, long_ago) == []


# ---------------------------------------------------------------- drafts queued by hand

def queue_up(conn, *draft_ids, by="joe") -> None:
    for d in draft_ids:
        conn.execute("UPDATE drafts SET queued_at=clock_timestamp(), queued_by=%s WHERE id=%s",
                     (by, d))
    conn.commit()


def drain(conn, mailer, start=FRIDAY_10AM, budget=send.QUEUE_RUN_SECONDS):
    """Run the queue with a fake clock that sleeping moves forward."""
    from datetime import timedelta

    clock = [0.0]
    stats = send.send_queued(conn, mailer=mailer,
                             now=lambda: start + timedelta(seconds=clock[0]),
                             sleep=lambda s: clock.__setitem__(0, clock[0] + s),
                             monotonic=lambda: clock[0], budget_seconds=budget)
    return stats, clock[0]


def test_queued_drafts_go_out_five_minutes_apart_without_verification(conn):
    turn_on(conn, enabled=False)  # automatic sending can be off: these were picked by hand
    a = lead(conn, 1, verification="unknown")
    b = lead(conn, 2, verification="unverifiable")
    c = lead(conn, 3, status="approved")
    untouched = lead(conn, 4)
    queue_up(conn, b, a, c)

    mailer = FakeMailer()
    stats, elapsed = drain(conn, mailer)
    assert [m[0] for m in mailer.sent] == ["mike@shop2.test", "mike@shop1.test", "mike@shop3.test"]
    assert (stats.sent, stats.stopped) == (3, "nothing queued") and elapsed == 600
    rows = conn.execute("SELECT id, status, sent_at, sent_by, sent_auto, queued_at FROM drafts"
                        " WHERE id = ANY(%s) ORDER BY sent_at", ([a, b, c],)).fetchall()
    assert [r["id"] for r in rows] == [b, a, c]
    assert all(r["status"] == "sent" and r["sent_by"] == "joe" and r["sent_auto"] is False
               and r["queued_at"] is None for r in rows)
    gaps = [(rows[i + 1]["sent_at"] - rows[i]["sent_at"]).total_seconds() for i in range(2)]
    assert gaps == [300, 300]
    assert status(conn, untouched) == "draft"
    assert conn.execute("SELECT queue_running_at FROM auto_send").fetchone()[
        "queue_running_at"] is None


def test_queue_stops_at_the_run_budget_and_the_next_run_carries_on(conn):
    turn_on(conn)
    ids = [lead(conn, n) for n in range(1, 5)]
    queue_up(conn, *ids)
    mailer = FakeMailer()
    stats, _ = drain(conn, mailer, budget=700)  # room for sends at 0, 300 and 600
    assert stats.sent == 3 and "next run" in stats.stopped
    later = FRIDAY_10AM.replace(minute=30)
    stats, _ = drain(conn, mailer, start=later)
    assert stats.sent == 1 and len(mailer.sent) == 4


def test_queue_waits_for_the_gap_after_any_email_from_the_mailbox(conn):
    turn_on(conn)
    done = lead(conn, 1)
    conn.execute("UPDATE drafts SET status='sent', sent_at=%s, sent_from='joe@vanhaus.test',"
                 " sent_to='mike@shop1.test' WHERE id=%s",
                 (FRIDAY_10AM.replace(minute=58, hour=14), done))
    queue_up(conn, lead(conn, 2))
    mailer = FakeMailer()
    stats, elapsed = drain(conn, mailer)
    assert stats.sent == 1 and elapsed == 180  # sent by hand two minutes earlier


def test_queue_only_inside_sending_hours(conn):
    turn_on(conn)
    queue_up(conn, lead(conn, 1))
    mailer = FakeMailer()
    stats, _ = drain(conn, mailer, start=FRIDAY_8PM)
    assert stats.sent == 0 and stats.stopped == "outside sending hours"
    assert conn.execute("SELECT count(*) AS n FROM drafts WHERE queued_at IS NOT NULL"
                        ).fetchone()["n"] == 1


def test_queue_takes_out_what_must_not_be_sent(conn):
    turn_on(conn)
    review = lead(conn, 1, status="needs_review")
    opted_out = lead(conn, 2)
    conn.execute("UPDATE contacts SET suppressed=true WHERE value='mike@shop2.test'")
    blocked = lead(conn, 3)
    conn.execute("INSERT INTO blocked_domains (domain) VALUES ('shop3.test')")
    emailed = lead(conn, 4)
    conn.execute("UPDATE drafts SET sent_to='mike@shop4.test' WHERE id=%s", (lead(conn, 5),))
    contacted = lead(conn, 6)
    conn.execute("UPDATE companies SET contacted_at=now() WHERE domain='shop6.test'")
    stranger = lead(conn, 7)
    ok = lead(conn, 8)
    queue_up(conn, review, opted_out, blocked, emailed, contacted)
    queue_up(conn, stranger, by="nobody")
    queue_up(conn, ok)

    mailer = FakeMailer()
    stats, _ = drain(conn, mailer)
    assert [m[0] for m in mailer.sent] == ["mike@shop8.test"]
    assert (stats.sent, stats.skipped) == (1, 6)
    errors = {r["id"]: r["send_error"] for r in conn.execute(
        "SELECT id, send_error FROM drafts WHERE id = ANY(%s)",
        ([review, opted_out, blocked, emailed, contacted, stranger],)).fetchall()}
    assert all(e and e.startswith("It was taken out of the queue") for e in errors.values())
    assert "isn't connected" in errors[stranger]


def test_queue_refused_email_is_taken_out_and_the_rest_continue(conn):
    turn_on(conn)
    queue_up(conn, lead(conn, 1))

    class Refuses(FakeMailer):
        def send(self, sender, to, subject, text):
            if to == "mike@shop1.test":
                raise MailRejected("mailbox full")
            return super().send(sender, to, subject, text)

    mailer = Refuses()
    stats, _ = drain(conn, mailer)
    assert stats.skipped == 1 and stats.sent == 0
    row = conn.execute("SELECT queued_at, sending_at, send_error, status FROM drafts").fetchone()
    assert row["queued_at"] is None and row["sending_at"] is None
    assert "mailbox full" in row["send_error"] and row["status"] == "draft"


def test_queue_keeps_drafts_when_zoho_cant_be_reached(conn):
    turn_on(conn)
    queue_up(conn, lead(conn, 1))
    stats, _ = drain(conn, FakeMailer(fail=MailError("token expired")))
    assert stats.sent == 0 and "token expired" in stats.stopped
    row = conn.execute("SELECT queued_at, sending_at FROM drafts").fetchone()
    assert row["queued_at"] is not None and row["sending_at"] is None


def test_queue_uses_the_gap_picked_in_the_dashboard(conn):
    turn_on(conn, queue_gap_seconds=180)
    queue_up(conn, lead(conn, 1), lead(conn, 2), lead(conn, 3))
    stats, elapsed = drain(conn, FakeMailer())
    assert stats.sent == 3 and elapsed == 360
    conn.execute("UPDATE auto_send SET queue_gap_seconds=5")  # never closer than a minute
    queue_up(conn, lead(conn, 4))
    stats, elapsed = drain(conn, FakeMailer(), start=FRIDAY_10AM.replace(minute=6))
    assert stats.sent == 1 and elapsed == 60
