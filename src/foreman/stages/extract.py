"""Stage 3: people, emails and phones from cached pages.

Deterministic extraction (regex, mailto, tel, Cloudflare emails) runs first. Claude then
names the people and their roles. Anything the model says is checked against the page
text, so a hallucinated name or email never reaches the database.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field

from psycopg.types.json import Jsonb

from foreman import repo, storage, usage
from foreman.clients.llm import (
    FACT_KINDS,
    PROMPT_VERSION,
    Extractor,
    LLMResult,
    PageExtraction,
)
from foreman.context import Context
from foreman.util.contacts import extract_emails, extract_phones, is_role_inbox, normalize_phone
from foreman.util.domains import FREEMAIL_DOMAINS
from foreman.util.html import normalize_ws, page_text
from foreman.util.names import ascii_fold, clean_token, name_key, split_name
from foreman.util.personal import is_personal

log = logging.getLogger(__name__)

UNVERIFIED_EVIDENCE_PENALTY = 0.5


@dataclass
class PersonFinding:
    full_name: str
    role: str
    evidence: str
    confidence: float
    is_decision_maker: bool | None


@dataclass
class ContactFinding:
    value: str
    owner: str | None  # full name of the person it belongs to, None = company level
    is_role_inbox: bool = False


@dataclass
class FactFinding:
    kind: str
    quote: str


@dataclass
class PageFindings:
    url: str
    people: list[PersonFinding] = field(default_factory=list)
    emails: list[ContactFinding] = field(default_factory=list)
    phones: list[ContactFinding] = field(default_factory=list)
    facts: list[FactFinding] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)  # names rejected by validation
    dropped_facts: list[str] = field(default_factory=list)


def _name_on_page(full_name: str, norm_text: str) -> bool:
    if normalize_ws(full_name) in norm_text:
        return True
    n = split_name(full_name)
    tokens = [clean_token(n.first), clean_token(n.last)] if n else [clean_token(full_name)]
    # letters-and-spaces version of the page, so "O'Brien" matches "obrien"
    words = " " + re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", "", ascii_fold(norm_text))) + " "
    return all(t and f" {t} " in words for t in tokens)


def _evidence_on_page(evidence: str, norm_text: str) -> bool:
    ev = normalize_ws(evidence).strip("\"'“”. ")
    return bool(ev) and ev in norm_text


def analyze_page(html: str, url: str, extraction: PageExtraction | None,
                 company_domain: str) -> PageFindings:
    """Combine regex contacts with the model's output, validated against the page."""
    text = page_text(html)
    norm = normalize_ws(text)
    findings = PageFindings(url=url)

    if extraction is not None:
        for p in extraction.people:
            name = p.full_name.strip()
            if not name or not _name_on_page(name, norm):
                findings.dropped.append(name)
                continue
            conf = max(0.0, min(1.0, float(p.confidence)))
            if not _evidence_on_page(p.evidence, norm):
                conf *= UNVERIFIED_EVIDENCE_PENALTY
            findings.people.append(
                PersonFinding(name, p.role.strip(), p.evidence.strip(), round(conf, 3),
                              p.is_decision_maker)
            )

    if extraction is not None:
        seen: set[str] = set()
        for fact in extraction.company_facts:
            quote = fact.quote.strip().strip("\"'“”")
            kind = fact.kind.strip().lower()
            key = normalize_ws(quote)
            if (kind not in FACT_KINDS or not _evidence_on_page(quote, norm)
                    or is_personal(quote) or key in seen):
                findings.dropped_facts.append(quote)
                continue
            seen.add(key)
            findings.facts.append(FactFinding(kind, quote))

    known = {name_key(p.full_name): p.full_name for p in findings.people}

    def owner_of(belongs_to: str) -> str | None:
        return known.get(name_key(belongs_to)) if belongs_to else None

    # Emails: only those actually on the page, attributed by the model when it can.
    attributed = {}
    if extraction is not None:
        attributed = {e.value.strip().lower(): owner_of(e.belongs_to) for e in extraction.emails}
    for email in extract_emails(html):
        domain = email.rsplit("@", 1)[-1]
        owner = attributed.get(email)
        own_domain = domain == company_domain or domain.endswith("." + company_domain)
        if not (own_domain or domain in FREEMAIL_DOMAINS or owner):
            continue  # web designer, manufacturer, etc.
        findings.emails.append(ContactFinding(email, owner, is_role_inbox(email)))

    phone_owner = {}
    if extraction is not None:
        for ph in extraction.phones:
            norm_ph = normalize_phone(ph.value)
            if norm_ph:
                phone_owner[norm_ph] = owner_of(ph.belongs_to)
    for phone in extract_phones(html):
        findings.phones.append(ContactFinding(phone, phone_owner.get(phone)))
    return findings


def _cached_extraction(ctx: Context, html_hash: str, model: str) -> PageExtraction | None:
    row = ctx.conn.execute(
        "SELECT output FROM extractions WHERE html_hash=%s AND prompt_version=%s AND model=%s",
        (html_hash, PROMPT_VERSION, model),
    ).fetchone()
    return PageExtraction.model_validate(row["output"]) if row else None


def _call(ctx: Context, llm: Extractor, company: dict, page: dict, text: str,
          model: str) -> PageExtraction | None:
    cached = _cached_extraction(ctx, page["html_hash"], model)
    if cached is not None:
        return cached
    usage.check_claude_budget(ctx.conn, ctx.settings.claude_monthly_budget_usd)
    try:
        result: LLMResult = llm.extract(page_text=text, url=page["url"],
                                        company=company.get("name") or company["domain"],
                                        model=model)
    except Exception as exc:  # one bad page should not fail the company
        log.warning("extraction failed on %s with %s: %s", page["url"], model, exc)
        return None
    usage.record(ctx.conn, "anthropic",
                 usage.anthropic_cost(result.model, result.input_tokens, result.output_tokens),
                 company_id=company["id"], detail=f"{model} {page['url']}",
                 units=result.input_tokens + result.output_tokens)
    ctx.conn.execute(
        "INSERT INTO extractions (html_hash, prompt_version, model, output) VALUES (%s,%s,%s,%s)"
        " ON CONFLICT DO NOTHING",
        (page["html_hash"], PROMPT_VERSION, model, Jsonb(result.output.model_dump())),
    )
    return result.output


def extract_with_escalation(ctx: Context, llm: Extractor | None, company: dict, page: dict,
                            text: str) -> PageExtraction | None:
    if llm is None or len(text) < 40:
        return None
    out = _call(ctx, llm, company, page, text, ctx.settings.extract_model)
    # Sonnet costs ~20x Haiku: only for failures, or ambiguity about people actually named.
    if out is None or (out.ambiguous and out.people):
        better = _call(ctx, llm, company, page, text, ctx.settings.escalate_model)
        out = better or out
    return out


def save_findings(ctx: Context, company_id: int, f: PageFindings) -> None:
    conn = ctx.conn
    person_ids: dict[str, int] = {}
    for p in f.people:
        pid = repo.upsert_person(conn, company_id, p.full_name, role=p.role or None,
                                 confidence=p.confidence, evidence=p.evidence or None,
                                 is_decision_maker=p.is_decision_maker)
        person_ids[p.full_name] = pid
        repo.add_source(conn, "person", pid, "role", f.url, p.evidence)
    for e in f.emails:
        pid = person_ids.get(e.owner) if e.owner else None
        cid = repo.upsert_contact(conn, company_id, "email", e.value, "scraped",
                                  person_id=pid, is_role_inbox=e.is_role_inbox)
        repo.add_source(conn, "contact", cid, "email", f.url, e.value)
    for ph in f.phones:
        pid = person_ids.get(ph.owner) if ph.owner else None
        cid = repo.upsert_contact(conn, company_id, "phone", ph.value, "scraped", person_id=pid)
        repo.add_source(conn, "contact", cid, "phone", f.url, ph.value)
    for fact in f.facts:
        digest = hashlib.sha1(normalize_ws(fact.quote).encode()).hexdigest()[:10]
        repo.add_source(conn, "company", company_id, f"fact:{fact.kind}:{digest}", f.url,
                        fact.quote)


def run(ctx: Context, company: dict, llm: Extractor | None = None) -> int:
    """Extract every cached page of one company. Returns number of people found."""
    llm = llm if llm is not None else ctx.client("llm")
    if llm is None:
        log.warning("ANTHROPIC_API_KEY not set: regex-only extraction for %s", company["domain"])
    pages = ctx.conn.execute(
        "SELECT * FROM pages WHERE company_id=%s AND storage_key IS NOT NULL"
        " AND http_status < 400 ORDER BY id",
        (company["id"],),
    ).fetchall()
    people = 0
    for page in pages:
        if not storage.exists(page["storage_key"]):
            continue
        html = storage.load(page["storage_key"])
        text = page_text(html)
        extraction = extract_with_escalation(ctx, llm, company, page, text)
        findings = analyze_page(html, page["url"], extraction, company["domain"])
        save_findings(ctx, company["id"], findings)
        people += len(findings.people)
        ctx.conn.commit()
    return people
