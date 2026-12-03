"""Draft stage: grounding checks, word limits, personal-detail filter, regenerate-once flow."""

from __future__ import annotations

import dataclasses

import pytest

from foreman.clients.drafter import Call, CheckOut, DraftOut
from foreman.clients.llm import PageExtraction
from foreman.stages import draft
from foreman.stages.draft import (
    Evidence,
    Outreach,
    Recipient,
    check_problems,
    greeting_name,
    validate,
    word_count,
)
from foreman.stages.extract import analyze_page
from foreman.util.personal import is_personal, personal_terms

from .conftest import llm_json

CFG = Outreach(
    sender_name="Joe Example", sender_title="Partner", company_name="VanHaus",
    offer="We set up quoting, scheduling and follow-up for small trade shops.",
    call_to_action="a free 20-minute discovery call",
    signature="Joe Example\nPartner, VanHaus",
    banned_phrases=("I came across", "game-changer", "I was impressed", "was impressed"),
)
RCPT = Recipient(
    company_id=1, company_name="Ridgeway Heating & Cooling", trade="HVAC",
    town="Morris County, NJ", person_id=7, full_name="Mike Kowalski", first_name="Mike",
    role="President", contact_id=9, email="mike.kowalski@ridgewayhvac.test",
)


@pytest.fixture
def fx():
    data = llm_json("drafts.json")
    evidence = [Evidence(e["id"], e["kind"], e["snippet"], e["url"]) for e in data["evidence"]]
    drafts = {k: DraftOut.model_validate(v) for k, v in data.items() if k != "evidence"}
    return evidence, drafts


def test_grounded_draft_passes(fx):
    evidence, drafts = fx
    assert validate(drafts["grounded"], evidence, RCPT, CFG) == []
    assert CFG.min_words <= word_count(drafts["grounded"].body) <= CFG.max_words


def test_every_cited_id_is_real_and_every_number_is_in_cited_evidence(fx):
    evidence, drafts = fx
    d = drafts["grounded"]
    ids = {e.id for e in evidence}
    assert set(d.evidence_ids_used) <= ids
    cited = " ".join(e.snippet for e in evidence if e.id in d.evidence_ids_used)
    for num in draft.NUMBER_RE.findall(d.subject + d.body):
        assert num in cited + CFG.call_to_action


def test_invented_number_is_caught(fx):
    evidence, drafts = fx
    problems = validate(drafts["invented_number"], evidence, RCPT, CFG)
    assert '"1995" is not in any cited evidence' in problems


def test_personal_detail_is_caught(fx):
    evidence, drafts = fx
    problems = validate(drafts["personal_detail"], evidence, RCPT, CFG)
    assert any(p.startswith("personal details are not allowed") for p in problems)


def test_word_limit(fx):
    evidence, drafts = fx
    problems = validate(drafts["too_long"], evidence, RCPT, CFG)
    assert any(p.startswith("body is ") and "80-120" in p for p in problems)


def test_unknown_evidence_id(fx):
    evidence, drafts = fx
    problems = validate(drafts["unknown_evidence_id"], evidence, RCPT, CFG)
    assert "evidence_ids_used includes ids that were not provided: [999]" in problems


def test_hype_and_exclamations(fx):
    evidence, drafts = fx
    problems = validate(drafts["hype"], evidence, RCPT, CFG)
    assert 'banned phrase: "I came across"' in problems
    assert 'banned phrase: "game-changer"' in problems
    assert "no exclamation marks" in problems


def test_links_and_contact_details_not_allowed(fx):
    evidence, drafts = fx
    d = drafts["grounded"].model_copy(
        update={"body": drafts["grounded"].body + "\nhttps://vanhaus.dev"})
    assert "no links, email addresses or phone numbers in the draft" in validate(
        d, evidence, RCPT, CFG)


@pytest.mark.parametrize(
    ("text", "personal"),
    [
        ("Family-owned since 1985", False),
        ("A second-generation father and son business", False),
        ("Mike and his wife Lisa live in Denville with their two kids", True),
        ("He is recovering from surgery", True),
        ("Follow Mike on Instagram", True),
        ("on call 24/7 for emergency furnace repair", False),
    ],
)
def test_personal_filter(text, personal):
    assert is_personal(text) is personal, personal_terms(text)


def test_greeting_name_skips_initials():
    assert greeting_name("J. Scott Needham") == "Scott"
    assert greeting_name("Mike Kowalski") == "Mike"


def test_check_problems():
    assert check_problems(CheckOut(unsupported_claims=[], personal_details=[],
                                   fake_familiarity=[], grounded=True)) == []
    got = check_problems(CheckOut(unsupported_claims=["serving since 1995"], personal_details=[],
                                  fake_familiarity=["as a longtime customer"], grounded=False))
    assert got == ["unsupported claim: serving since 1995",
                   "fake familiarity: as a longtime customer"]


TEMPLATE_CFG = dataclasses.replace(CFG, sender_name="<Joe's full name>",
                                   signature="<Joe's full name>\nPartner, VanHaus")


def test_placeholders_detected():
    assert TEMPLATE_CFG.placeholders() == ["<Joe's full name>"]
    assert CFG.placeholders() == []
    assert draft.load_outreach().placeholders() == []  # shipped config is filled in


def test_personal_facts_dropped_at_extraction():
    html = ("<html><body><p>Family-owned since 1985.</p>"
            "<p>Mike and his wife Lisa have two kids.</p>"
            "<p>We install boilers across Morris County.</p></body></html>")
    out = PageExtraction(
        people=[], emails=[], phones=[], company_name="", ambiguous=False, notes="",
        company_facts=[
            {"kind": "founded", "quote": "Family-owned since 1985."},
            {"kind": "specialty", "quote": "Mike and his wife Lisa have two kids."},
            {"kind": "service_area", "quote": "We install boilers across Morris County."},
            {"kind": "award", "quote": "Best HVAC company in New Jersey 2024"},  # not on page
            {"kind": "slogan", "quote": "Family-owned since 1985."},  # unknown kind
        ],
    )
    f = analyze_page(html, "https://x.test/", out, "x.test")
    assert [(x.kind, x.quote) for x in f.facts] == [
        ("founded", "Family-owned since 1985."),
        ("service_area", "We install boilers across Morris County."),
    ]


# ------------------------------------------------- regenerate once, then needs_review

class FakeDrafter:
    def __init__(self, drafts: list[DraftOut], grounded: bool = True):
        self.drafts = list(drafts)
        self.grounded = grounded
        self.draft_calls = 0
        self.check_calls = 0
        self.users: list[str] = []

    def draft(self, *, system, user):
        self.draft_calls += 1
        self.users.append(user)
        return Call(self.drafts.pop(0), "claude-sonnet-5-5", 1500, 300)

    def check(self, *, user):
        self.check_calls += 1
        out = CheckOut(unsupported_claims=[] if self.grounded else ["made-up claim"],
                       personal_details=[], fake_familiarity=[], grounded=self.grounded)
        return Call(out, "claude-haiku-5-5", 800, 80)


class NoConnCtx:
    conn = None
    options: dict = {}


def test_bad_first_draft_regenerated_with_feedback(fx):
    evidence, drafts = fx
    fake = FakeDrafter([drafts["invented_number"], drafts["grounded"]])
    result = draft.generate(NoConnCtx(), fake, RCPT, evidence, CFG)
    assert result.status == "draft" and result.attempts == 2
    assert fake.draft_calls == 2 and fake.check_calls == 1  # check only runs on a clean draft
    assert '"1995" is not in any cited evidence' in fake.users[1]  # feedback passed back


def test_two_failures_mark_needs_review(fx):
    evidence, drafts = fx
    fake = FakeDrafter([drafts["too_long"], drafts["personal_detail"]])
    result = draft.generate(NoConnCtx(), fake, RCPT, evidence, CFG)
    assert result.status == "needs_review" and result.attempts == 2
    assert any("personal details" in n for n in result.notes)


def test_grounding_check_failure_marks_needs_review(fx):
    evidence, drafts = fx
    fake = FakeDrafter([drafts["grounded"], drafts["grounded"]], grounded=False)
    result = draft.generate(NoConnCtx(), fake, RCPT, evidence, CFG)
    assert result.status == "needs_review"
    assert result.notes == ["unsupported claim: made-up claim"]


def test_placeholder_config_forces_review(fx):
    evidence, drafts = fx
    fake = FakeDrafter([drafts["grounded"]])
    result = draft.generate(NoConnCtx(), fake, RCPT, evidence, TEMPLATE_CFG)
    assert result.status == "needs_review"
    assert any("placeholders" in n for n in result.notes)
