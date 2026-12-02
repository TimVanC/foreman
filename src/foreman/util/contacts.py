"""Deterministic email and phone extraction from HTML."""

from __future__ import annotations

import re
from urllib.parse import unquote

from selectolax.lexbor import LexborHTMLParser as HTMLParser

EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}(?![\w-])")
# US numbers: (973) 555-0142, 973-555-0142, 973.555.0142, +1 973 555 0142
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]?([2-9]\d{2})[\s.-]?(\d{4})(?!\d)"
)

ROLE_LOCALPARTS = {
    "info", "office", "contact", "sales", "service", "support", "admin", "hello", "help",
    "billing", "accounts", "accounting", "dispatch", "estimates", "estimate", "jobs",
    "careers", "hr", "team", "mail", "inquiries", "inquiry", "customerservice", "webmaster",
    "noreply", "no-reply", "booking", "schedule", "scheduling", "service-request", "quotes",
    "contactus", "contact-us", "customercare", "appointments", "appointment", "request",
    "requests", "frontdesk", "reception", "main", "orders", "marketing", "questions",
    "servicerequest", "repairs", "hvac", "plumbing", "heating", "cooling", "general",
}
_ASSET_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")
_PLACEHOLDER_DOMAINS = {"example.com", "domain.com", "email.com", "yourdomain.com", "sentry.io"}


def decode_cfemail(encoded: str) -> str:
    """Decode Cloudflare's email obfuscation (data-cfemail / #email-protection-...)."""
    try:
        key = int(encoded[:2], 16)
        return "".join(
            chr(int(encoded[i : i + 2], 16) ^ key) for i in range(2, len(encoded), 2)
        )
    except ValueError:
        return ""


# Words that mark a shared inbox wherever they appear in the local part
# ("clientservice", "service.dept", "officemanager"). Long enough not to hit real names.
ROLE_WORDS = (
    "office", "service", "contact", "support", "billing", "client", "customer", "dispatch",
    "estimat", "schedul", "booking", "inquir", "career", "account", "reception", "frontdesk",
    "noreply", "no-reply", "webmaster", "marketing", "appointment", "request", "quote",
)


def is_role_inbox(email: str) -> bool:
    local = email.split("@", 1)[0].lower().rstrip("0123456789")
    if local in ROLE_LOCALPARTS:
        return True
    if any(word in local for word in ROLE_WORDS):
        return True
    # info.nj@, sales-team@: any separated part that is itself a role word
    return any(part in ROLE_LOCALPARTS for part in re.split(r"[._+-]", local) if part)


def _valid_email(email: str) -> bool:
    email = email.lower()
    if email.endswith(_ASSET_SUFFIXES):
        return False
    domain = email.rsplit("@", 1)[-1]
    if domain in _PLACEHOLDER_DOMAINS:
        return False
    local = email.split("@", 1)[0]
    # hashed tracking ids (e.g. sentry/wix) are long hex strings
    return not (len(local) >= 24 and re.fullmatch(r"[0-9a-f]+", local))


def extract_emails(html: str) -> list[str]:
    found: list[str] = []
    tree = HTMLParser(html)
    for node in tree.css("a[href^='mailto:'], a[href^='MAILTO:']"):
        addr = unquote(node.attributes.get("href", "")[7:]).split("?", 1)[0]
        found.extend(a.strip() for a in addr.split(","))
    for node in tree.css("[data-cfemail]"):
        found.append(decode_cfemail(node.attributes.get("data-cfemail") or ""))
    for node in tree.css("a[href*='email-protection#']"):
        found.append(decode_cfemail((node.attributes.get("href") or "").split("#", 1)[-1]))
    text = tree.body.text(separator=" ") if tree.body else html
    found.extend(EMAIL_RE.findall(text))
    out: list[str] = []
    for email in found:
        email = email.strip().strip(".").lower()
        if email and EMAIL_RE.fullmatch(email) and _valid_email(email) and email not in out:
            out.append(email)
    return out


def normalize_phone(raw: str) -> str | None:
    m = PHONE_RE.search(raw or "")
    if not m:
        return None
    return f"({m.group(1)}) {m.group(2)}-{m.group(3)}"


def extract_phones(html: str) -> list[str]:
    tree = HTMLParser(html)
    raw: list[str] = [
        (node.attributes.get("href") or "")[4:] for node in tree.css("a[href^='tel:']")
    ]
    for node in tree.css("script, style, noscript"):
        node.decompose()
    text = tree.body.text(separator=" ") if tree.body else ""
    raw.extend(m.group(0) for m in PHONE_RE.finditer(text))
    out: list[str] = []
    for r in raw:
        p = normalize_phone(r)
        if p and p not in out:
            out.append(p)
    return out
