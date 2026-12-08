"""End-to-end pipeline against a real Postgres, with fake network clients.

Runs only when TEST_DATABASE_URL is set (in the environment or .env). Everything happens
in a throwaway schema that is dropped afterwards, so it is safe on the production branch.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.rows import dict_row

from foreman import db
from foreman.clients.llm import LLMResult, PageExtraction
from foreman.clients.millionverifier import Verification
from foreman.config import ROOT
from foreman.context import Context
from foreman.fetch import FetchResult
from foreman.stages import export
from foreman.stages.input import CompanyIn, ingest
from foreman.worker import RunStats, process

from .conftest import html, llm_json

load_dotenv(ROOT / ".env")
# Direct endpoint, not the pooler: the test sets search_path for its session, which
# PgBouncer's transaction mode would not keep.
URL = (os.environ.get("TEST_DATABASE_URL") or "").replace("-pooler.", ".") or None
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

SITE = "https://ridgewayhvac.test"


class FakeFetcher:
    pages = {
        f"{SITE}/": html("ridgeway_home.html"),
        f"{SITE}/about-us": html("ridgeway_about.html"),
        f"{SITE}/our-team": html("ridgeway_team.html"),
        f"{SITE}/sitemap.xml": html("sitemap.xml"),
        "https://www.bbb.org/us/nj/rockaway/profile/heating-and-air-conditioning/"
        "ridgeway-heating-cooling-0221-90012345": html("bbb_profile.html"),
    }

    def get(self, url):
        body = self.pages.get(url) or self.pages.get(url.rstrip("/"))
        ctype = "application/xml" if url.endswith(".xml") else "text/html"
        return FetchResult(url=url, status=200 if body else 404, html=body or "",
                           content_type=ctype)

    def allowed(self, url):
        return True

    def sitemaps(self, url):
        return []

    def close(self):
        pass


class FakeLLM:
    calls = 0

    def extract(self, *, page_text, url, company, model):
        FakeLLM.calls += 1
        if url.endswith("/about-us"):
            out = PageExtraction.model_validate(llm_json("ridgeway_about.json"))
        elif url.endswith("/our-team"):
            out = PageExtraction(
                people=[
                    {"full_name": "Mike Kowalski", "role": "President & Master HVACR Contractor",
                     "evidence": "President & Master HVACR Contractor", "confidence": 0.95,
                     "is_decision_maker": True},
                    {"full_name": "Linda Park", "role": "Office Manager",
                     "evidence": "Office Manager", "confidence": 0.95,
                     "is_decision_maker": False},
                ],
                emails=[{"value": "linda@ridgewayhvac.test", "belongs_to": "Linda Park"}],
                phones=[], company_name="", ambiguous=False, notes="")
        else:
            out = PageExtraction(people=[], emails=[], phones=[], company_name="",
                                 ambiguous=False, notes="")
        return LLMResult(output=out, model=model, input_tokens=1000, output_tokens=200)


class FakeDrafterDB:
    """Writes a draft citing the first evidence id it was given."""

    def __init__(self):
        self.calls = 0

    def draft(self, *, system, user):
        import json as _json
        import re as _re

        from foreman.clients.drafter import Call, DraftOut

        self.calls += 1
        payload = _json.loads(_re.search(r"<draft_inputs>\n(.*)\n</draft_inputs>", user, _re.S)[1])
        first = payload["evidence"][0]["id"]
        words = " ".join(["word"] * 85)
        body = f"Hi Mike,\n\nSaw your estimate note. {words}\n\nThanks,"
        return Call(DraftOut(subject="estimates", opener="Saw your estimate note.", body=body,
                             evidence_ids_used=[first]), "claude-sonnet-5-5", 100, 50)

    def check(self, *, user):
        from foreman.clients.drafter import Call, CheckOut

        return Call(CheckOut(unsupported_claims=[], personal_details=[], fake_familiarity=[],
                             grounded=True), "claude-haiku-5-5", 10, 5)


class FakeVerifier:
    def __init__(self):
        self.seen = []

    def verify(self, email):
        self.seen.append(email)
        ok = email == "mike.kowalski@ridgewayhvac.test"
        return Verification(email, "valid" if ok else "invalid", "ok" if ok else "invalid", False)


@pytest.fixture
def conn(monkeypatch, tmp_path):
    schema = f"foreman_test_{uuid.uuid4().hex[:8]}"
    c = psycopg.connect(URL, row_factory=dict_row, prepare_threshold=None)
    c.execute(f"CREATE SCHEMA {schema}")
    c.execute(f"SET search_path TO {schema}")
    c.commit()
    monkeypatch.setenv("FOREMAN_DATA_DIR", str(tmp_path))
    from foreman.config import get_settings

    get_settings.cache_clear()
    db.migrate(c)
    yield c
    c.rollback()
    c.execute(f"DROP SCHEMA {schema} CASCADE")
    c.commit()
    c.close()
    get_settings.cache_clear()


def test_full_pipeline(conn, monkeypatch):
    from foreman.stages import email_infer

    monkeypatch.setattr(email_infer, "dns_mx", lambda d: ["aspmx.l.google.com"])
    ingest(conn, [CompanyIn(website=SITE, name="Ridgeway Heating & Cooling", trade="HVAC",
                            county="Morris County, NJ", state="NJ")])

    company = db.claim_next(conn, max_attempts=3)
    assert company["status"] == "crawling" and company["attempts"] == 1
    assert db.claim_next(conn, max_attempts=3) is None  # nothing else pending

    ctx = Context(conn=conn, fetcher=FakeFetcher())
    verifier = FakeVerifier()
    ctx.set_client("llm", FakeLLM())
    ctx.set_client("verifier", verifier)
    ctx.set_client("hunter", None)
    drafter = FakeDrafterDB()
    ctx.set_client("drafter", drafter)
    stats = RunStats()
    process(ctx, company, stats)
    assert stats.errors == []
    assert db.get_company(conn, company["id"])["status"] == "done"

    people = {p["full_name"]: p for p in conn.execute("SELECT * FROM people").fetchall()}
    assert "Robert Kowalski" not in people
    mike = people["Mike Kowalski"]
    assert mike["is_primary"]
    assert people["Michael Kowalski"]["role"] == "President"  # from the BBB profile

    # The scraped owner email was verified first and the search stopped there.
    assert verifier.seen[0] == "mike.kowalski@ridgewayhvac.test"
    best = conn.execute("SELECT * FROM contacts WHERE is_best AND type='email'").fetchone()
    assert best["value"] == "mike.kowalski@ridgewayhvac.test"
    assert best["verification_status"] == "valid"

    # Every person and contact has provenance.
    orphans = conn.execute(
        """SELECT count(*) n FROM contacts c WHERE NOT EXISTS (
             SELECT 1 FROM sources s WHERE s.entity_type='contact' AND s.entity_id=c.id)"""
    ).fetchone()["n"]
    assert orphans == 0

    rows = export.rows(conn, export.ExportFilters())
    assert rows[0]["owner_name"] == "Mike Kowalski"
    assert rows[0]["best_email"] == "mike.kowalski@ridgewayhvac.test"
    assert rows[0]["phone"] == "(973) 555-0177"
    assert "about-us" in rows[0]["source_urls"]

    # Stage 9: one draft, citing only this company's evidence. It passes every check, so it
    # is ready for review and goes into the export.
    d = conn.execute("SELECT * FROM drafts").fetchone()
    ev_ids = {r["id"] for r in conn.execute(
        "SELECT id FROM sources WHERE (entity_type='company' AND entity_id=%s)"
        " OR (entity_type='person' AND entity_id IN (SELECT id FROM people WHERE company_id=%s))",
        (company["id"], company["id"]))}
    assert d["person_id"] == mike["id"] and set(d["evidence_ids"]) <= ev_ids
    assert d["status"] == "draft", d["review_notes"]
    assert rows[0]["subject"] == "estimates" and rows[0]["draft_status"] == "draft"
    assert rows[0]["body"].endswith("Joe Chiusano\nPartner, Business Development, VanHaus")
    assert drafter.calls == 1

    # Suppression: the contact disappears from the export and stays suppressed on re-run.
    conn.execute("UPDATE contacts SET suppressed=true WHERE value=%s", (best["value"],))
    conn.commit()
    FakeLLM.calls = 0
    process(ctx, db.get_company(conn, company["id"]), stats, start="extract")
    assert FakeLLM.calls == 0  # extraction served from the cache
    again = export.rows(conn, export.ExportFilters())
    assert again[0]["best_email"] != "mike.kowalski@ridgewayhvac.test"
    assert conn.execute("SELECT suppressed FROM contacts WHERE value=%s",
                        (best["value"],)).fetchone()["suppressed"]


def test_rerun_extract_refuses_without_cache(conn, monkeypatch, tmp_path):
    from foreman import storage

    ingest(conn, [CompanyIn(website=SITE, name="Ridgeway", trade="HVAC", state="NJ")])
    company = db.claim_next(conn, max_attempts=3)
    conn.execute(
        "INSERT INTO pages (company_id, url, page_type, http_status, html_hash, storage_key)"
        " VALUES (%s, %s, 'about', 200, 'abc', 'ab/abc.html.gz')", (company["id"], SITE))
    conn.execute(
        "INSERT INTO people (company_id, full_name, role, confidence) VALUES (%s, 'Mike Kowalski',"
        " 'President', 0.9)", (company["id"],))
    conn.commit()
    assert not storage.exists("ab/abc.html.gz")
    stats = RunStats()
    process(Context(conn=conn, fetcher=FakeFetcher()), db.get_company(conn, company["id"]),
            stats, start="extract")
    assert "cached HTML is not on this machine" in stats.errors[0]
    assert conn.execute("SELECT count(*) n FROM people").fetchone()["n"] == 1  # untouched
    assert db.get_company(conn, company["id"])["status"] == "crawling"  # status not changed


def test_current_owner_page_beats_history_page(conn):
    from foreman import repo

    ingest(conn, [CompanyIn(website=SITE, name="Argent", trade="HVAC", state="NJ")])
    cid = conn.execute("SELECT id FROM companies").fetchone()["id"]
    # history page first: founder, not marked as running it today
    repo.upsert_person(conn, cid, "Nicolas Argenziano", role="Founder", confidence=0.95,
                       evidence="established Argent in 1988", is_decision_maker=False)
    # home page: the owner you talk to today, lower confidence
    pid = repo.upsert_person(conn, cid, "Nicolas Argenziano", role="Owner", confidence=0.9,
                             evidence="you'll speak directly with the owner, Nicolas",
                             is_decision_maker=True)
    row = conn.execute("SELECT * FROM people WHERE id=%s", (pid,)).fetchone()
    assert row["is_decision_maker"] is True and row["role"] == "Owner"
    # a later history mention does not demote him again
    repo.upsert_person(conn, cid, "Nicolas Argenziano", role="Founder", confidence=0.99,
                       evidence="founded in 1988", is_decision_maker=False)
    row = conn.execute("SELECT * FROM people WHERE id=%s", (pid,)).fetchone()
    assert row["is_decision_maker"] is True and row["role"] == "Owner"


def test_dashboard_search_queues_companies(conn, monkeypatch):
    """A search saved by the dashboard is run per county through Places, and the companies
    it finds are queued with the trade label and a link back to the search."""
    from contextlib import contextmanager

    from foreman.clients import places
    from foreman.stages import search

    @contextmanager
    def same_conn():
        yield conn
        conn.commit()

    monkeypatch.setattr(search.db, "connection", same_conn)
    queries = []

    def fake_search(query, max_results=60, api_key=None):
        queries.append(query)
        county = query.split(" in ")[1].split(",")[0].split()[0].lower()
        found = [places.Place(place_id=f"p-{county}", name=f"{county} plumbing",
                              website=f"https://{county}plumbing.test/", phone="(973) 555-0100"),
                 places.Place(place_id="p-shared", name="Shared Plumbing",
                              website="https://sharedplumbing.test/", phone=None)]
        return found, 1

    monkeypatch.setattr(places, "search", fake_search)
    conn.execute("INSERT INTO searches (trade, query, state, counties, created_by)"
                 " VALUES ('Plumbing', 'plumbers', 'NJ', %s, 'tim')",
                 (["Morris County", "Sussex County"],))
    conn.commit()

    assert search.run_queued() == 1
    assert queries == ["plumbers in Morris County, NJ", "plumbers in Sussex County, NJ"]
    s = conn.execute("SELECT * FROM searches").fetchone()
    assert (s["status"], s["found"], s["added"], s["known"]) == ("done", 4, 3, 1)
    rows = conn.execute("SELECT domain, trade, county, state, status, search_id FROM companies"
                        " ORDER BY domain").fetchall()
    assert [r["domain"] for r in rows] == ["morrisplumbing.test", "sharedplumbing.test",
                                           "sussexplumbing.test"]
    assert all(r["trade"] == "Plumbing" and r["state"] == "NJ" and r["status"] == "pending"
               and r["search_id"] == s["id"] for r in rows)
    assert search.run_queued() == 0  # nothing left to run


def test_named_president_beats_namesake_and_bare_first_names_are_not_owners(conn):
    from foreman import repo
    from foreman.stages import score

    ingest(conn, [CompanyIn(website="https://stashluk.test", name="Stashluk", trade="Plumbing",
                            state="NJ"),
                  CompanyIn(website="https://tinyroofing.test", name="Tiny Roofing",
                            trade="Roofing", state="NJ")])
    ids = {r["domain"]: r["id"] for r in conn.execute("SELECT id, domain FROM companies")}
    cid = ids["stashluk.test"]
    luis = repo.upsert_person(conn, cid, "Luis Francisco", role="President", confidence=0.95,
                              evidence="Luis Francisco serves as President",
                              is_decision_maker=True)
    mary = repo.upsert_person(conn, cid, "Mary Stashluk Huettenmoser", role="Licensed Plumber",
                              confidence=0.35, evidence="NJ Plumbing License 10381",
                              is_decision_maker=None)
    for i in range(10):  # her license line is in the footer of every page
        repo.add_source(conn, "person", mary, "full_name", f"https://stashluk.test/p{i}", "x")
    repo.add_source(conn, "person", luis, "full_name", "https://stashluk.test/about", "x")
    people = score.score_people(conn, cid)
    assert [p["full_name"] for p in people if p["is_primary"]] == ["Luis Francisco"]

    tid = ids["tinyroofing.test"]
    repo.upsert_person(conn, tid, "Boris", role=None, confidence=0.3, evidence="Ask for Boris",
                       is_decision_maker=None)
    people = score.score_people(conn, tid)
    assert not any(p["is_primary"] for p in people)  # a bare first name isn't an owner


def test_claude_budget_pauses_and_requeues(conn, monkeypatch):
    """At the monthly Claude cap, no more Claude calls are made: the company goes back to
    the queue unharmed instead of failing, and picks up again under a higher cap."""
    import dataclasses

    monkeypatch.setenv("FOREMAN_CLAUDE_MONTHLY_BUDGET", "10")
    ingest(conn, [CompanyIn(website=SITE, name="Ridgeway", trade="HVAC", state="NJ")])
    conn.execute("INSERT INTO api_usage (provider, units, cost_usd) VALUES ('anthropic', 1, 10)")
    conn.execute("INSERT INTO api_usage (provider, units, cost_usd, created_at)"
                 " VALUES ('anthropic', 1, 50, now() - interval '40 days')")  # last month
    conn.commit()
    company = db.claim_next(conn, max_attempts=3)
    ctx = Context(conn=conn, fetcher=FakeFetcher())
    ctx.set_client("llm", FakeLLM())
    FakeLLM.calls = 0
    stats = RunStats()
    process(ctx, company, stats)
    assert stats.budget_paused and stats.failed == 0 and FakeLLM.calls == 0
    row = db.get_company(conn, company["id"])
    assert row["status"] == "pending" and row["attempts"] == 0 and row["locked_at"] is None

    ctx.settings = dataclasses.replace(ctx.settings, claude_monthly_budget_usd=20)
    ctx.set_client("verifier", FakeVerifier())
    ctx.set_client("hunter", None)
    ctx.set_client("drafter", FakeDrafterDB())
    from foreman.stages import email_infer
    monkeypatch.setattr(email_infer, "dns_mx", lambda d: ["aspmx.l.google.com"])
    process(ctx, db.claim_next(conn, max_attempts=3), RunStats())
    assert FakeLLM.calls > 0
    assert db.get_company(conn, company["id"])["status"] == "done"


def test_hunter_budget_skips_lookup(conn):
    """Over the monthly Hunter cap, the lookup is skipped (with a note) and the company
    carries on; under it, Hunter is called."""
    import dataclasses

    from foreman import repo
    from foreman.stages import fallback

    class FakeHunter:
        calls = 0

        def find(self, domain, first, last):
            FakeHunter.calls += 1
            return None

    ingest(conn, [CompanyIn(website=SITE, name="Ridgeway", trade="HVAC", state="NJ")])
    cid = conn.execute("SELECT id FROM companies").fetchone()["id"]
    repo.upsert_person(conn, cid, "Mike Kowalski", role="President", confidence=0.95,
                       evidence="President", is_decision_maker=True)
    conn.execute("INSERT INTO api_usage (provider, units, cost_usd) VALUES ('hunter', 1, 10)")
    conn.commit()
    ctx = Context(conn=conn)
    assert fallback.run(ctx, db.get_company(conn, cid), hunter=FakeHunter()) is False
    assert FakeHunter.calls == 0
    assert "at the $10.00 cap" in db.get_company(conn, cid)["notes"]["hunter"]

    ctx.settings = dataclasses.replace(ctx.settings, hunter_monthly_budget_usd=0)  # no cap
    assert fallback.run(ctx, db.get_company(conn, cid), hunter=FakeHunter()) is True
    assert FakeHunter.calls == 1


def test_hand_edited_draft_is_not_rewritten(conn):
    from foreman.stages import draft

    ingest(conn, [CompanyIn(website=SITE, name="Ridgeway", trade="HVAC", state="NJ")])
    cid = conn.execute("SELECT id FROM companies").fetchone()["id"]
    conn.execute(
        "INSERT INTO drafts (company_id, subject, opener, body, prompt_version, model, edited_at,"
        " edited_by, to_email) VALUES (%s, 's', 'o', 'Joe wrote this', 'v', 'm', now(), 'joe',"
        " 'mike@ridgewayhvac.test')", (cid,))
    conn.commit()
    ctx = Context(conn=conn, options={"regenerate_drafts": True})
    assert draft.run(ctx, db.get_company(conn, cid), drafter=FakeDrafterDB()) \
        == "skipped: current draft was edited by hand"
    assert conn.execute("SELECT count(*) n FROM drafts").fetchone()["n"] == 1
