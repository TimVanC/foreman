"""Detect personal-life details, which Foreman never stores as facts or puts in emails.

Business history stays allowed: "family-owned since 1985" and "father and son team" describe
the company. Spouses, children, health, homes, hobbies and personal social media do not.
"""

from __future__ import annotations

import re

PERSONAL_PATTERNS = [
    r"\b(wife|husband|spouse|fianc[ée]e?|girlfriend|boyfriend|partner in life)\b",
    r"\b(kids?|children|grandkids?|grandchildren|grandson|granddaughter|newborn|baby)\b",
    r"\b(his|her|their|my) (son|daughter|mom|mother|dad|father|parents?|sister|brother)\b",
    r"\b(cancer|illness|ill|sick|surgery|hospital|diagnos\w+|recover(?:y|ing)|passed away|"
    r"funeral|obituary|memorial service|chemo)\b",
    r"\b(divorce[d]?|married|wedding|honeymoon|anniversary of (his|her) )\b",
    r"\b(home address|lives in|his house|her house|their house|vacation|birthday|"
    r"hobb(?:y|ies)|golf game|fishing trips?)\b",
    r"\b(instagram|facebook|tiktok|twitter|x\.com|linkedin)\b",
    r"\b(church|religio\w+|politic\w+)\b",
]
PERSONAL_RE = re.compile("|".join(PERSONAL_PATTERNS), re.I)

# Business phrasing that would otherwise trip the family patterns.
BUSINESS_FAMILY_RE = re.compile(
    r"\b(family[- ]owned|family[- ]run|family business|(father|mother) (and|&) sons?|"
    r"(father|mother)[- ](son|daughter) (team|business|company)|second[- ]generation|"
    r"third[- ]generation|generations?)\b",
    re.I,
)


def personal_terms(text: str) -> list[str]:
    """Personal-detail phrases found in text, after allowing business family phrasing."""
    cleaned = BUSINESS_FAMILY_RE.sub(" ", text or "")
    return sorted({m.group(0).lower() for m in PERSONAL_RE.finditer(cleaned)})


def is_personal(text: str) -> bool:
    return bool(personal_terms(text))
