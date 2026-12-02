"""Normalize websites to a registrable domain, the dedupe key for companies."""

from __future__ import annotations

from urllib.parse import urlparse

import tldextract

# Offline: use the bundled public-suffix snapshot rather than fetching it at runtime.
_extract = tldextract.TLDExtract(suffix_list_urls=())

# Hosts that are never the company's own site.
NON_COMPANY_HOSTS = {
    "facebook.com", "instagram.com", "linkedin.com", "yelp.com", "google.com",
    "business.site", "angi.com", "homeadvisor.com", "thumbtack.com", "bbb.org",
    "nextdoor.com", "houzz.com", "x.com", "twitter.com", "youtube.com",
}

FREEMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "aol.com", "hotmail.com", "outlook.com",
    "live.com", "msn.com", "icloud.com", "me.com", "comcast.net", "verizon.net",
    "optonline.net", "att.net", "ymail.com", "protonmail.com",
}


def normalize_url(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    return raw


def domain_of(raw: str) -> str:
    """'https://www.AcmeHVAC.com/about' -> 'acmehvac.com'. Empty string if unparseable."""
    url = normalize_url(raw)
    if not url:
        return ""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if not host:
        return ""
    parts = _extract(host)
    if not parts.domain or not parts.suffix:
        return host
    return f"{parts.domain}.{parts.suffix}"


def is_company_domain(domain: str) -> bool:
    return bool(domain) and domain not in NON_COMPANY_HOSTS and domain not in FREEMAIL_DOMAINS


def same_site(url: str, domain: str) -> bool:
    return domain_of(url) == domain
