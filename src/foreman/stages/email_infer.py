"""Stage 5: classify the mail host and generate likely owner email addresses."""

from __future__ import annotations

import logging
from collections.abc import Callable

import dns.exception
import dns.resolver

from foreman import repo
from foreman.context import Context
from foreman.stages import score
from foreman.util.names import clean_token, split_name

log = logging.getLogger(__name__)

# name -> template. {f}=first, {l}=last, {fi}/{li}=initials. Generation order = rank.
PATTERNS: dict[str, str] = {
    "first": "{f}",
    "first.last": "{f}.{l}",
    "flast": "{fi}{l}",
    "firstlast": "{f}{l}",
    # detected from scraped emails only, never generated blind:
    "first_last": "{f}_{l}",
    "firstl": "{f}{li}",
    "f.last": "{fi}.{l}",
    "last": "{l}",
    "lastf": "{l}{fi}",
    "last.first": "{l}.{f}",
}
DEFAULT_CANDIDATES = ("first", "first.last", "flast", "firstlast")

MxLookup = Callable[[str], list[str]]


def dns_mx(domain: str) -> list[str]:
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=8)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers,
            dns.exception.Timeout):
        return []
    return [str(r.exchange).rstrip(".").lower() for r in answers]


def classify_mx(hosts: list[str]) -> str:
    """google | microsoft | custom | none"""
    if not hosts:
        return "none"
    joined = " ".join(hosts)
    if "google.com" in joined or "googlemail.com" in joined:
        return "google"
    if "outlook.com" in joined or "microsoft" in joined:
        return "microsoft"
    return "custom"


def _parts(first: str, last: str) -> dict[str, str]:
    f, last_clean = clean_token(first), clean_token(last)
    return {"f": f, "l": last_clean, "fi": f[:1], "li": last_clean[:1]}


def render(pattern: str, first: str, last: str, domain: str) -> str | None:
    parts = _parts(first, last)
    if not parts["f"] or not parts["l"]:
        return None
    return PATTERNS[pattern].format(**parts) + "@" + domain


def detect_pattern(email: str, first: str, last: str) -> str | None:
    """Which named pattern produced this address for this person, if any."""
    local = email.split("@", 1)[0].lower()
    parts = _parts(first, last)
    if not parts["f"] or not parts["l"]:
        return None
    for name, template in PATTERNS.items():
        if template.format(**parts) == local:
            return name
    return None


def candidates(first: str, last: str, domain: str,
               preferred: str | None = None) -> list[tuple[str, str, int]]:
    """[(email, pattern, rank)] with the company's known pattern first, if any."""
    order = list(DEFAULT_CANDIDATES)
    if preferred:
        order = [preferred] + [p for p in order if p != preferred]
    out, seen = [], set()
    for name in order:
        email = render(name, first, last, domain)
        if email and email not in seen:
            seen.add(email)
            out.append((email, name, len(out) + 1))
    return out


def company_pattern(people: list[dict], emails: list[dict], domain: str) -> str | None:
    """Learn the company's address format from any scraped personal email at its domain."""
    for e in emails:
        if e["origin"] != "scraped" or not e["value"].endswith("@" + domain):
            continue
        for p in people:
            if p["first_name"] and p["last_name"]:
                found = detect_pattern(e["value"], p["first_name"], p["last_name"])
                # "first@" alone also matches "first" pattern for any same-first-name person
                if found and (e["person_id"] in (None, p["id"])):
                    return found
    return None


def run(ctx: Context, company: dict, mx_lookup: MxLookup = dns_mx) -> int:
    """Returns number of candidate emails written."""
    conn, domain = ctx.conn, company["domain"]
    provider = classify_mx(mx_lookup(domain))
    conn.execute("UPDATE companies SET email_provider=%s, updated_at=now() WHERE id=%s",
                 (provider, company["id"]))
    if provider == "none":
        conn.commit()
        return 0  # no mail server: nothing at this domain can receive email

    people = score.score_people(conn, company["id"])
    emails = repo.contacts_for(conn, company["id"], "email")
    preferred = company_pattern(people, emails, domain)
    written = 0
    for person in score.decision_makers(people):
        has_own = any(
            e["person_id"] == person["id"] and e["origin"] != "pattern"
            and e["value"].endswith("@" + domain)
            for e in emails
        )
        name = split_name(person["full_name"])
        if has_own or name is None:
            continue
        for email, pattern, rank in candidates(name.first, name.last, domain, preferred):
            cid = repo.upsert_contact(conn, company["id"], "email", email, "pattern",
                                      person_id=person["id"], pattern=pattern, pattern_rank=rank)
            why = f"pattern {pattern} (rank {rank})"
            if preferred:
                why += f"; company format learned from scraped email ({preferred})"
            repo.add_source(conn, "contact", cid, "email", None, why)
            written += 1
    conn.commit()
    return written
