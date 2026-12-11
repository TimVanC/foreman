"""Automatic sending: sending hours, reading the dashboard's sealed secrets, the Zoho client."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from foreman.clients.zoho import MailError, MailRejected, MailUnknown, ZohoMail, open_sealed
from foreman.stages.send import day_start, in_window, signature_for

CFG = {"timezone": "America/New_York", "start_hour": 9, "end_hour": 17, "weekdays_only": True}

# Sealed by dashboard/lib/zoho.ts seal() with this secret (AES-256-GCM, fixed IV for the test).
SECRET = "0123456789abcdef0123456789abcdef-test-secret"
SEALED = "v1.AQIDBAUGBwgJCgsM.LVjmh7evQqaGKxCZB13PqyL1V0+fMTuMvP3LLumtOjzHjkZl3GKfi4cP"
SENDER = {"username": "joe", "data_center": "com", "from_address": "joe@vanhaus.test",
          "account_id": "123", "client_id": "1000.ABC", "client_secret_enc": SEALED,
          "refresh_token_enc": SEALED}


@pytest.mark.parametrize(("when", "expected"), [
    ("2026-12-11T14:00:00+00:00", True),    # Friday 9:00 in New York
    ("2026-12-11T13:59:00+00:00", False),   # 8:59
    ("2026-12-11T21:59:00+00:00", True),    # 16:59
    ("2026-12-11T22:00:00+00:00", False),   # 17:00
    ("2026-12-12T16:00:00+00:00", False),   # Saturday
    ("2026-07-06T13:00:00+00:00", True),    # summer time: 9:00 EDT on a Monday
])
def test_sending_hours_are_local_business_hours(when, expected):
    assert in_window(CFG, datetime.fromisoformat(when)) is expected


def test_weekends_allowed_when_configured():
    saturday = datetime(2026, 12, 12, 16, 0, tzinfo=UTC)
    assert in_window({**CFG, "weekdays_only": False}, saturday)


def test_day_starts_at_local_midnight():
    start = day_start(CFG, datetime(2026, 12, 12, 2, 30, tzinfo=UTC))  # still Friday evening in NY
    assert start.astimezone(UTC) == datetime(2026, 12, 11, 5, 0, tzinfo=UTC)


def test_reads_what_the_dashboard_sealed():
    assert open_sealed(SEALED, SECRET) == "1000.refresh-token.example"


def test_wrong_or_missing_secret_is_a_clear_error():
    with pytest.raises(MailError, match="doesn't match"):
        open_sealed(SEALED, "x" * 40)
    with pytest.raises(MailError, match="32\\+ characters"):
        open_sealed(SEALED, "short")
    with pytest.raises(MailError, match="unreadable"):
        open_sealed("not-sealed", SECRET)


def _mail(handler) -> ZohoMail:
    return ZohoMail(SECRET, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_send_renews_access_once_and_posts_plain_text():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "accounts.zoho.com":
            assert b"refresh_token=1000.refresh-token.example" in request.content
            return httpx.Response(200, json={"access_token": "tok"})
        return httpx.Response(200, json={"status": {"code": 200}, "data": {"messageId": 987}})

    mail = _mail(handler)
    assert mail.send(SENDER, "mike@ridgeway.test", "estimates", "Hi Mike,") == "987"
    assert mail.send(SENDER, "ann@other.test", "s", "b") == "987"
    posts = [r for r in seen if r.url.host == "mail.zoho.com"]
    assert len(seen) == 3 and len(posts) == 2  # one token request for both sends
    assert posts[0].url.path == "/api/accounts/123/messages"
    assert posts[0].headers["Authorization"] == "Zoho-oauthtoken tok"
    assert json.loads(posts[0].content) == {
        "fromAddress": "joe@vanhaus.test", "toAddress": "mike@ridgeway.test",
        "subject": "estimates", "content": "Hi Mike,", "mailFormat": "plaintext"}


def test_failures_say_whether_anything_could_have_been_sent():
    def revoked(request):
        return httpx.Response(200, json={"error": "invalid_code"})

    with pytest.raises(MailError, match="invalid_code") as e:
        _mail(revoked).send(SENDER, "a@b.test", "s", "b")
    assert not isinstance(e.value, (MailRejected, MailUnknown))

    def answer(status, body):
        def handler(request):
            if request.url.host == "accounts.zoho.com":
                return httpx.Response(200, json={"access_token": "tok"})
            return httpx.Response(status, json=body)
        return handler

    refused = {"status": {"code": 400}, "data": {"moreInfo": "Invalid recipient"}}
    with pytest.raises(MailRejected, match="Invalid recipient"):
        _mail(answer(400, refused)).send(SENDER, "a@b.test", "s", "b")
    with pytest.raises(MailUnknown):
        _mail(answer(502, {})).send(SENDER, "a@b.test", "s", "b")

    def timeout(request):
        if request.url.host == "accounts.zoho.com":
            return httpx.Response(200, json={"access_token": "tok"})
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(MailUnknown):
        _mail(timeout).send(SENDER, "a@b.test", "s", "b")


def test_mailbox_signature_replaces_the_default_unless_the_body_was_edited():
    assert signature_for("Joe\nVanHaus", {"signature": "Tim\nFounder"}) == "Tim\nFounder"
    assert signature_for("Joe\nVanHaus", {"signature": None}) == "Joe\nVanHaus"
    assert signature_for("Joe\nVanHaus", {"signature": "  "}) == "Joe\nVanHaus"
    assert signature_for(None, {"signature": "Tim"}) is None  # hand-edited body keeps its own


def test_from_line_carries_the_senders_name():
    from foreman.clients.zoho import from_header

    assert from_header({"from_address": "joe@vanhaus.test"}) == "joe@vanhaus.test"
    assert from_header({"from_address": "joe@vanhaus.test", "display_name": ' Joe  "C" <x> '}) \
        == '"Joe C x" <joe@vanhaus.test>'


def test_html_is_posted_when_given():
    posts = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "accounts.zoho.com":
            return httpx.Response(200, json={"access_token": "tok"})
        posts.append(json.loads(request.content))
        return httpx.Response(200, json={"status": {"code": 200}, "data": {"messageId": 1}})

    _mail(handler).send(SENDER, "mike@ridgeway.test", "s", "Hi Mike,", html="<p>Hi Mike,</p>")
    assert posts[0]["content"] == "<p>Hi Mike,</p>" and posts[0]["mailFormat"] == "html"


def test_logo_email_puts_the_logo_between_body_and_signature():
    from foreman.email_html import LOGO_SRC, logo_email

    html = logo_email(
        "Hi Mike,\n\nSaw you do <tile> & stone.\nWorth a chat?",
        'Joe Chiusano\nCo-Founder\nVanHaus\n\nNot the right fit? Reply "unsubscribe".')
    assert html is not None
    assert ('<p style="margin:0 0 14px 0;">Saw you do &lt;tile&gt; &amp; stone.<br>Worth a chat?</p>'
            in html)
    body, logo, name, small = (html.index("Hi Mike,"), html.index(LOGO_SRC),
                               html.index("<strong"), html.index("Not the right fit?"))
    assert body < logo < name < small
    assert ">Joe Chiusano</strong>" in html and "Reply &quot;unsubscribe&quot;." in html
    assert "<a " not in html  # no links: the logo is an image only


def test_logo_email_needs_a_separate_signature():
    from foreman.email_html import logo_email

    assert logo_email("Hi Mike,\n\nJoe", None) is None
    assert logo_email("Hi Mike,", "  \n") is None
