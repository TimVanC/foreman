"""Stage 8: rank decision makers, mark the primary person and the best contact."""

from __future__ import annotations

import re
from dataclasses import dataclass

from foreman.context import Context
from foreman.db import Conn
from foreman.util.names import person_key

# First match wins. Weight = how likely this role is the person who buys for the business.
ROLE_WEIGHTS: list[tuple[re.Pattern[str], float]] = [
    (re.compile(p, re.I), w)
    for p, w in [
        (r"\b(co-?owner|owner|proprietor|founder|co-?founder)\b", 1.0),
        (r"\b(president|ceo|chief executive|principal)\b", 0.95),
        (r"\b(managing (member|partner)|partner)\b", 0.9),
        (r"\b(license holder|licensee|qualifier|master (plumber|electrician|hvacr?))\b", 0.75),
        (r"\b(vice president|vp|coo|general manager|gm)\b", 0.7),
        (r"\b(operations|service) manager\b", 0.5),
        (r"\bmanager\b", 0.4),
        (r"\b(office|admin|bookkeep|dispatch|coordinator|receptionist|assistant)", 0.2),
        (r"\b(technician|tech|installer|apprentice|journeyman|estimator|crew|foreman)\b", 0.1),
    ]
]
UNKNOWN_ROLE_WEIGHT = 0.3
CORROBORATION_BONUS = 0.1
MAX_CORROBORATING_PAGES = 2  # a name in a footer on every page isn't 10x the evidence
DECISION_MAKER_MIN = 0.45

# Email ranking for "best email": lower tuple sorts first.
STATUS_ORDER = {"valid": 0, "risky": 1, "unknown": 2, "unverifiable": 3, "invalid": 9}
ORIGIN_ORDER = {"scraped": 0, "records": 1, "hunter": 2, "pattern": 3, "places": 4}


def role_weight(role: str | None) -> float:
    if not role:
        return UNKNOWN_ROLE_WEIGHT
    for pattern, weight in ROLE_WEIGHTS:
        if pattern.search(role):
            return weight
    return UNKNOWN_ROLE_WEIGHT


NOT_DECISION_MAKER_CAP = 0.3
PRIMARY_MIN = 0.3  # below this (e.g. a first name with no role) nobody is the main contact
NAMESAKE_WEIGHT = 0.85  # the company is named after them: very likely the owner
NAMESAKE_MIN_CONFIDENCE = 0.75

# Words that follow initials in a company domain: "jmfplumbing", "rpoustinc".
_TRADE_WORDS = ("plumb", "heat", "hvac", "air", "cool", "electric", "mechanical", "roof",
                "service", "contract", "construct", "home", "inc", "llc", "co", "and", "sons")
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}
_HISTORICAL_ROLE = re.compile(r"found|establish|retired|former|\blate\b|deceased|original|past",
                              re.I)


def is_namesake(full_name: str, domain: str | None, company_name: str | None) -> bool:
    """True when the company is named after this person: their surname is in the domain or
    company name ("rpoustinc.com" for Ryan Poust), or the domain starts with their initials
    and a trade word ("jmfplumbing.com" for John M. Faber)."""
    parts = [w for w in re.split(r"[^a-z]+", full_name.lower()) if w and w not in _SUFFIXES]
    if len(parts) < 2:
        return False
    first, last = parts[0], parts[-1]
    label = (domain or "").lower().split(".")[0].replace("-", "")
    words = set(re.split(r"[^a-z]+", (company_name or "").lower()))
    if len(last) >= 4 and (last in label or last in words or f"{last}s" in words):
        return True
    m = re.match(rf"{first[0]}[a-z]?{last[0]}(?:{'|'.join(_TRADE_WORDS)})", label)
    return m is not None


def person_score(role: str | None, confidence: float, n_sources: int,
                 is_decision_maker: bool | None = None, namesake: bool = False) -> float:
    """is_decision_maker=False (e.g. a founder who retired decades ago) caps the role weight;
    None (records sources, older extractions) leaves it alone. A namesake is scored as a
    likely owner unless the page called them a former or retired owner."""
    weight = role_weight(role)
    if namesake and not _historical(role, is_decision_maker):
        weight = max(weight, NAMESAKE_WEIGHT)
        confidence = max(confidence, NAMESAKE_MIN_CONFIDENCE)
        is_decision_maker = None if is_decision_maker is False else is_decision_maker
    bonus = CORROBORATION_BONUS * min(MAX_CORROBORATING_PAGES, max(0, n_sources - 1))
    score = min(1.0, weight * max(0.0, min(1.0, confidence)) + bonus)
    if is_decision_maker is False:
        # Being mentioned on many pages never turns a retired founder into a lead.
        score = min(score, NOT_DECISION_MAKER_CAP)
    return round(score, 3)


def _historical(role: str | None, is_decision_maker: bool | None) -> bool:
    """The page says this person no longer runs the company: marked not a decision maker
    while holding a founder/former title, or an owner-level title (an owner who isn't the
    decision maker is a past owner, e.g. "Ralph Poust Jr. who owned and operated...")."""
    if is_decision_maker is not False:
        return False
    return bool(_HISTORICAL_ROLE.search(role or "")) or role_weight(role) >= 0.9


@dataclass
class EmailChoice:
    contact_id: int
    sort_key: tuple


def email_sort_key(c: dict) -> tuple:
    return (
        STATUS_ORDER.get(c["verification_status"], 5),
        ORIGIN_ORDER.get(c["origin"], 5),
        c.get("pattern_rank") or 0,
        c["id"],
    )


def score_people(conn: Conn, company_id: int) -> list[dict]:
    """Recompute decision_maker_score and is_primary. Returns people, best first.

    Corroboration counts distinct source URLs for the same person, plus other rows that
    are the same person under a slightly different spelling (e.g. from a license record)."""
    people = conn.execute(
        """
        SELECT p.*, (SELECT count(DISTINCT s.source_url) FROM sources s
                      WHERE s.entity_type='person' AND s.entity_id=p.id) AS n_sources
          FROM people p WHERE p.company_id=%s
        """,
        (company_id,),
    ).fetchall()
    company = conn.execute("SELECT domain, name FROM companies WHERE id=%s",
                           (company_id,)).fetchone() or {}
    by_key: dict[str, int] = {}
    for p in people:
        p["key"] = person_key(p["full_name"])
        by_key[p["key"]] = by_key.get(p["key"], 0) + p["n_sources"]
    # Someone the page says runs the company today outranks a namesake the page doesn't
    # (Stashluk: "Luis Francisco serves as President" beats Mary Stashluk, Licensed Plumber).
    someone_runs_it = any(p.get("is_decision_maker") is True for p in people)
    for p in people:
        namesake = is_namesake(p["full_name"], company.get("domain"), company.get("name")) and (
            not someone_runs_it or p.get("is_decision_maker") is True)
        if (namesake and p.get("is_decision_maker") is False
                and not _historical(p["role"], False)):
            # The page didn't say they left; the company carries their name. Treat the model's
            # "not a decision maker" as unknown, so they can be the primary contact.
            p["is_decision_maker"] = None
        # sources for every spelling of this person count as corroboration
        p["decision_maker_score"] = person_score(p["role"], p["confidence"], by_key[p["key"]],
                                                 p.get("is_decision_maker"), namesake)
    people.sort(key=lambda p: (-p["decision_maker_score"], p["id"]))
    seen: set[str] = set()
    for p in people:
        p["duplicate"] = p["key"] in seen  # e.g. "Michael" record behind "Mike" from the site
        seen.add(p["key"])
        p["is_primary"] = False
    eligible = [p for p in people if not p["duplicate"] and p.get("is_decision_maker") is not False
                and p["decision_maker_score"] >= PRIMARY_MIN]
    if eligible:
        eligible[0]["is_primary"] = True  # a retired or deceased founder is never primary
    for p in people:
        conn.execute(
            "UPDATE people SET decision_maker_score=%s, is_primary=%s, updated_at=now()"
            " WHERE id=%s",
            (p["decision_maker_score"], p["is_primary"], p["id"]),
        )
    return people


def decision_makers(people: list[dict], limit: int = 2) -> list[dict]:
    people = [p for p in people
              if not p.get("duplicate") and p.get("is_decision_maker") is not False]
    picked = [p for p in people if p["decision_maker_score"] >= DECISION_MAKER_MIN]
    if not picked and people:
        picked = people[:1]  # best guess beats nothing; confidence shows the doubt
    return picked[:limit]


def pick_best(conn: Conn, company_id: int, people: list[dict]) -> dict:
    """Mark is_best on one email and one phone. Suppressed contacts are never picked."""
    contacts = conn.execute(
        "SELECT * FROM contacts WHERE company_id=%s AND NOT suppressed", (company_id,)
    ).fetchall()
    conn.execute("UPDATE contacts SET is_best=false WHERE company_id=%s", (company_id,))
    best: dict = {"email": None, "phone": None}
    ranked_people = [p["id"] for p in decision_makers(people)]

    emails = [c for c in contacts if c["type"] == "email" and c["verification_status"] != "invalid"
              and not c["is_role_inbox"]]
    for pid in ranked_people:
        mine = [c for c in emails if c["person_id"] == pid]
        if mine:
            best["email"] = min(mine, key=email_sort_key)
            break
    if best["email"] is None:
        # A non-role inbox at the company (mike@) is often the owner on a tiny site.
        personal = [c for c in emails if c["person_id"] is None and c["origin"] == "scraped"]
        if personal:
            best["email"] = min(personal, key=email_sort_key)

    phones = [c for c in contacts if c["type"] == "phone"]
    for pid in ranked_people:
        mine = [c for c in phones if c["person_id"] == pid]
        if mine:
            best["phone"] = mine[0]
            break
    if best["phone"] is None and phones:
        best["phone"] = min(phones, key=lambda c: (ORIGIN_ORDER.get(c["origin"], 5), c["id"]))

    for c in best.values():
        if c is not None:
            conn.execute("UPDATE contacts SET is_best=true WHERE id=%s", (c["id"],))
    return best


def run(ctx: Context, company: dict) -> dict:
    people = score_people(ctx.conn, company["id"])
    best = pick_best(ctx.conn, company["id"], people)
    ctx.conn.commit()
    return best
