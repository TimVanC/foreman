"""Stage 9: a short, grounded cold-email draft for Joe to review. Sending is separate
(the dashboard, or stages/send.py when automatic sending is on).

Flow per company:
1. Eligible? Primary contact at or above min_confidence, still a decision maker, with a best
   email that is not invalid or suppressed. Otherwise skip, with the reason noted.
2. Evidence: the company's stored facts and the person's role and record sources, minus
   anything personal. Each snippet keeps its `sources` id.
3. Sonnet drafts {subject, opener, body, evidence_ids_used}.
4. Validation: deterministic checks (word count, cited ids, numbers, names, banned and
   personal phrases, no links) plus a Haiku grounding check. On failure, regenerate once
   with the problems listed; if it still fails, store it as needs_review with the reasons.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from foreman import usage
from foreman.clients.drafter import (
    DRAFT_PROMPT_VERSION,
    Call,
    CheckOut,
    Drafter,
    DraftOut,
)
from foreman.clients.llm import load_prompt
from foreman.config import ROOT
from foreman.context import Context
from foreman.db import Conn, add_note
from foreman.util.personal import is_personal, personal_terms

log = logging.getLogger(__name__)

OUTREACH_PATH = ROOT / "config" / "outreach.yaml"
MAX_EVIDENCE = 20
DONE_STATUSES = ("approved", "sent")  # never regenerated without --force
EXPORTABLE = ("draft", "approved")
PLACEHOLDER_RE = re.compile(r"<[^<>]+>")
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
LINK_RE = re.compile(r"https?://|www\.|\b[\w.+-]+@[\w-]+\.[\w.]+|\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}")


# ---------------------------------------------------------------- config

@dataclass(frozen=True)
class Outreach:
    sender_name: str
    sender_title: str
    company_name: str
    offer: str
    call_to_action: str
    signature: str
    min_confidence: float = 0.6
    min_words: int = 80
    max_words: int = 120
    banned_phrases: tuple[str, ...] = ()

    def placeholders(self) -> list[str]:
        fields = [self.sender_name, self.sender_title, self.company_name, self.offer,
                  self.call_to_action, self.signature]
        return sorted({m for f in fields for m in PLACEHOLDER_RE.findall(f)})


OUTREACH_FIELDS = ("sender_name", "sender_title", "company_name", "offer", "call_to_action",
                   "signature", "min_confidence", "body_words", "banned_phrases")


def outreach_dict(path: Path = OUTREACH_PATH) -> dict:
    """The pitch from the YAML file, in the shape the dashboard saves it."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {k: data[k] for k in OUTREACH_FIELDS if k in data}


def load_outreach(path: Path = OUTREACH_PATH, conn: Conn | None = None) -> Outreach:
    """The pitch: what is saved in the dashboard's Settings, else config/outreach.yaml."""
    data = outreach_dict(path)
    if conn is not None:
        from foreman import settings_store

        saved = settings_store.get_value(conn, settings_store.OUTREACH)
        if isinstance(saved, dict):
            data.update({k: v for k, v in saved.items() if k in OUTREACH_FIELDS and v is not None})
    words = data.get("body_words") or {}
    return Outreach(
        sender_name=str(data.get("sender_name", "")).strip(),
        sender_title=str(data.get("sender_title", "")).strip(),
        company_name=str(data.get("company_name", "")).strip(),
        offer=str(data.get("offer", "")).strip(),
        call_to_action=str(data.get("call_to_action", "")).strip(),
        signature=str(data.get("signature", "")).strip(),
        min_confidence=float(data.get("min_confidence", 0.6)),
        min_words=int(words.get("min", 80)),
        max_words=int(words.get("max", 120)),
        banned_phrases=tuple(str(p) for p in data.get("banned_phrases") or ()),
    )


@lru_cache(maxsize=2)
def draft_system(min_words: int, max_words: int) -> str:
    return (load_prompt(DRAFT_PROMPT_VERSION)
            .replace("{min_words}", str(min_words)).replace("{max_words}", str(max_words)))


# ---------------------------------------------------------------- inputs

@dataclass(frozen=True)
class Evidence:
    id: int
    kind: str
    snippet: str
    url: str | None


@dataclass
class Recipient:
    company_id: int
    company_name: str
    trade: str | None
    town: str | None
    person_id: int
    full_name: str
    first_name: str
    role: str | None
    contact_id: int
    email: str


def eligibility(conn: Conn, company: dict, cfg: Outreach) -> tuple[Recipient | None, str]:
    """(recipient, "") when a draft should be written, else (None, reason)."""
    person = conn.execute(
        "SELECT * FROM people WHERE company_id=%s AND is_primary", (company["id"],)
    ).fetchone()
    if person is None:
        return None, "no primary contact"
    if person["is_decision_maker"] is False:
        return None, "primary contact is not a current decision maker"
    if person["decision_maker_score"] < cfg.min_confidence:
        return None, f"confidence {person['decision_maker_score']:.2f} < {cfg.min_confidence}"
    email = conn.execute(
        "SELECT * FROM contacts WHERE company_id=%s AND type='email' AND is_best"
        " AND NOT suppressed AND verification_status <> 'invalid'",
        (company["id"],),
    ).fetchone()
    if email is None:
        return None, "no usable email"
    return Recipient(
        company_id=company["id"],
        company_name=company.get("name") or company["domain"],
        trade=company.get("trade"),
        town=_town(conn, company),
        person_id=person["id"],
        full_name=person["full_name"],
        first_name=greeting_name(person["full_name"]),
        role=person["role"],
        contact_id=email["id"],
        email=email["value"],
    ), ""


def greeting_name(full_name: str) -> str:
    """'J. Scott Needham' -> 'Scott'; 'Mike Kowalski' -> 'Mike'."""
    tokens = [t.strip(".,") for t in full_name.split()]
    for t in tokens:
        if len(t) > 1 and t.lower() not in {"mr", "mrs", "ms", "dr"}:
            return t
    return tokens[0] if tokens else full_name


def _town(conn: Conn, company: dict) -> str | None:
    county = company.get("county")
    return county or None


def gather_evidence(conn: Conn, company_id: int, person_id: int) -> list[Evidence]:
    rows = conn.execute(
        """
        SELECT id, field, snippet, source_url FROM sources
         WHERE snippet IS NOT NULL AND (
               (entity_type='company' AND entity_id=%s AND field LIKE 'fact:%%')
            OR (entity_type='person' AND entity_id=%s
                AND (field='role' OR field LIKE 'record:%%')))
         ORDER BY CASE WHEN entity_type='person' THEN 0 ELSE 1 END, id
        """,
        (company_id, person_id),
    ).fetchall()
    out: list[Evidence] = []
    seen: set[str] = set()
    for r in rows:
        text = (r["snippet"] or "").strip()
        key = re.sub(r"\s+", " ", text.lower())
        if not text or key in seen or is_personal(text):
            continue
        seen.add(key)
        kind = r["field"].split(":")[1] if r["field"].startswith("fact:") else r["field"]
        out.append(Evidence(r["id"], kind, text, r["source_url"]))
    return out[:MAX_EVIDENCE]


def build_user_message(rcpt: Recipient, evidence: list[Evidence], cfg: Outreach,
                       feedback: list[str] | None = None) -> str:
    payload = {
        "recipient": {
            "name": rcpt.full_name, "first_name": rcpt.first_name, "role": rcpt.role,
            "company": rcpt.company_name, "trade": rcpt.trade, "town": rcpt.town,
        },
        "sender": {
            "name": cfg.sender_name, "title": cfg.sender_title,
            "company": cfg.company_name, "offer": cfg.offer,
        },
        "call_to_action": cfg.call_to_action,
        "evidence": [{"id": e.id, "kind": e.kind, "snippet": e.snippet, "source": e.url}
                     for e in evidence],
    }
    msg = f"<draft_inputs>\n{json.dumps(payload, indent=1)}\n</draft_inputs>"
    if feedback:
        msg += ("\n\nYour previous draft failed these checks. Write a new draft that fixes "
                "them:\n- " + "\n- ".join(feedback))
    return msg


# ---------------------------------------------------------------- validation

def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'’-]+", text))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def validate(d: DraftOut, evidence: list[Evidence], rcpt: Recipient, cfg: Outreach) -> list[str]:
    """Deterministic checks. Returns problems; empty means it passed."""
    problems: list[str] = []
    by_id = {e.id: e for e in evidence}
    text = f"{d.subject}\n{d.body}"

    n = word_count(d.body)
    if not cfg.min_words <= n <= cfg.max_words:
        problems.append(f"body is {n} words; it must be {cfg.min_words}-{cfg.max_words}")

    if not d.evidence_ids_used:
        problems.append("no evidence_ids_used: the opener must rest on a snippet")
    unknown = [i for i in d.evidence_ids_used if i not in by_id]
    if unknown:
        problems.append(f"evidence_ids_used includes ids that were not provided: {unknown}")

    cited = " ".join(by_id[i].snippet for i in d.evidence_ids_used if i in by_id)
    allowed_numbers = " ".join([cited, cfg.call_to_action, cfg.offer])
    for num in sorted(set(NUMBER_RE.findall(text))):
        if num.replace(",", "") not in allowed_numbers.replace(",", ""):
            problems.append(f'"{num}" is not in any cited evidence')

    if _norm(d.opener) not in _norm(d.body):
        problems.append("the opener must appear in the body")
    first_line = d.body.strip().splitlines()[0] if d.body.strip() else ""
    if rcpt.first_name.lower() not in first_line.lower():
        problems.append(f"the body must start with a greeting to {rcpt.first_name}")

    for phrase in cfg.banned_phrases:
        if phrase.lower() in text.lower():
            problems.append(f'banned phrase: "{phrase}"')
    terms = personal_terms(text)
    if terms:
        problems.append(f"personal details are not allowed: {', '.join(terms)}")
    if LINK_RE.search(text):
        problems.append("no links, email addresses or phone numbers in the draft")
    if "!" in text:
        problems.append("no exclamation marks")
    return problems


def check_problems(check: CheckOut) -> list[str]:
    out = [f"unsupported claim: {c}" for c in check.unsupported_claims]
    out += [f"personal detail: {c}" for c in check.personal_details]
    out += [f"fake familiarity: {c}" for c in check.fake_familiarity]
    if not check.grounded and not out:
        out.append("grounding check failed without details")
    return out


def check_message(d: DraftOut, evidence: list[Evidence], rcpt: Recipient, cfg: Outreach) -> str:
    payload = {
        "evidence": [{"id": e.id, "snippet": e.snippet} for e in evidence],
        "sender_facts": {"name": cfg.sender_name, "company": cfg.company_name,
                         "offer": cfg.offer, "call_to_action": cfg.call_to_action},
        "recipient": {"name": rcpt.full_name, "role": rcpt.role, "company": rcpt.company_name},
        "draft": {"subject": d.subject, "body": d.body},
    }
    return f"<check_inputs>\n{json.dumps(payload, indent=1)}\n</check_inputs>"


# ---------------------------------------------------------------- generation

@dataclass
class DraftResult:
    draft: DraftOut
    status: str
    notes: list[str] = field(default_factory=list)
    attempts: int = 1
    model: str = ""


def _check_budget(ctx: Context) -> None:
    if ctx.conn is not None:
        usage.check_claude_budget(ctx.conn, ctx.settings.claude_monthly_budget_usd)


def _record(ctx: Context, call: Call, company_id: int, what: str) -> None:
    usage.record(ctx.conn, "anthropic",
                 usage.anthropic_cost(call.model, call.input_tokens, call.output_tokens),
                 company_id=company_id, detail=f"{call.model} {what}",
                 units=call.input_tokens + call.output_tokens)


def generate(ctx: Context, drafter: Drafter, rcpt: Recipient, evidence: list[Evidence],
             cfg: Outreach) -> DraftResult:
    system = draft_system(cfg.min_words, cfg.max_words)
    feedback: list[str] | None = None
    result: DraftResult | None = None
    for attempt in (1, 2):
        _check_budget(ctx)
        call = drafter.draft(system=system, user=build_user_message(rcpt, evidence, cfg, feedback))
        _record(ctx, call, rcpt.company_id, "draft")
        d: DraftOut = call.output  # type: ignore[assignment]
        problems = validate(d, evidence, rcpt, cfg)
        if not problems:
            _check_budget(ctx)
            check = drafter.check(user=check_message(d, evidence, rcpt, cfg))
            _record(ctx, check, rcpt.company_id, "draft check")
            problems = check_problems(check.output)  # type: ignore[arg-type]
        result = DraftResult(d, "draft" if not problems else "needs_review", problems, attempt,
                             call.model)
        if not problems:
            break
        feedback = problems
    assert result is not None
    placeholders = cfg.placeholders()
    if placeholders:
        result.status = "needs_review"
        result.notes.append("config/outreach.yaml still has placeholders: "
                            + ", ".join(placeholders))
    return result


def current_draft(conn: Conn, company_id: int) -> dict | None:
    return conn.execute(
        "SELECT * FROM drafts WHERE company_id=%s ORDER BY id DESC LIMIT 1", (company_id,)
    ).fetchone()


def run(ctx: Context, company: dict, drafter: Drafter | None = None) -> str:
    """Returns what happened: drafted, needs_review, or skipped: <reason>."""
    conn = ctx.conn
    regenerate = bool(ctx.options.get("regenerate_drafts"))
    force = bool(ctx.options.get("force"))
    existing = current_draft(conn, company["id"])
    if existing is not None:
        if existing["status"] in DONE_STATUSES and not force:
            return f"skipped: current draft is {existing['status']}"
        if existing.get("edited_at") and not force:
            return "skipped: current draft was edited by hand"
        if not regenerate and _still_primary(conn, existing.get("person_id")):
            return "skipped: already drafted"
    cfg = load_outreach(ctx.options.get("outreach_path") or OUTREACH_PATH, conn)
    rcpt, reason = eligibility(conn, company, cfg)
    if rcpt is None:
        if existing is not None and existing["status"] in ("draft", "needs_review") \
                and not _still_primary(conn, existing.get("person_id")):
            # The old draft is addressed to someone who is no longer the main contact.
            conn.execute(
                "UPDATE drafts SET status='needs_review', review_notes=%s, updated_at=now()"
                " WHERE id=%s",
                ("The main contact changed after this draft was written; check who it is "
                 f"addressed to. ({reason})", existing["id"]))
        add_note(conn, company["id"], "draft", f"skipped: {reason}")
        conn.commit()
        return f"skipped: {reason}"
    evidence = gather_evidence(conn, company["id"], rcpt.person_id)
    if not evidence:
        add_note(conn, company["id"], "draft", "skipped: no evidence to personalize from")
        conn.commit()
        return "skipped: no evidence"
    drafter = drafter if drafter is not None else ctx.client("drafter")
    if drafter is None:
        add_note(conn, company["id"], "draft", "skipped: ANTHROPIC_API_KEY not set")
        conn.commit()
        return "skipped: no API key"
    result = generate(ctx, drafter, rcpt, evidence, cfg)
    valid_ids = [i for i in result.draft.evidence_ids_used if i in {e.id for e in evidence}]
    conn.execute(
        """
        INSERT INTO drafts (company_id, person_id, contact_id, subject, opener, body,
                            evidence_ids, prompt_version, model, status, review_notes, attempts,
                            signature)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (rcpt.company_id, rcpt.person_id, rcpt.contact_id, result.draft.subject.strip(),
         result.draft.opener.strip(), result.draft.body.strip(), valid_ids,
         DRAFT_PROMPT_VERSION, result.model, result.status,
         "\n".join(result.notes) or None, result.attempts, cfg.signature),
    )
    conn.commit()
    return result.status


def _still_primary(conn: Conn, person_id: int | None) -> bool:
    """False when the draft was written to someone who is no longer the main contact (or
    whose person row was replaced by a re-extraction), so it should be rewritten."""
    if person_id is None:
        return False
    row = conn.execute("SELECT is_primary FROM people WHERE id=%s", (person_id,)).fetchone()
    return bool(row and row["is_primary"])


def full_body(body: str, signature: str | None) -> str:
    """Body as Joe sends it: the model's text plus the signature stored with the draft."""
    return f"{body.rstrip()}\n{signature or ''}".strip()
