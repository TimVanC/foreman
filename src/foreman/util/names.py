"""Split and normalize person names for email patterns and dedupe."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "sir"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "phd", "md", "pe", "cpa", "esq"}
_PARTICLES = {"de", "del", "della", "di", "da", "van", "von", "der", "den", "la", "le", "st"}


@dataclass(frozen=True)
class Name:
    full: str
    first: str
    last: str


def ascii_fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def clean_token(token: str) -> str:
    """Lowercase ASCII letters only: "O'Brien" -> "obrien", "José" -> "jose"."""
    return re.sub(r"[^a-z]", "", ascii_fold(token).lower())


def split_name(full_name: str) -> Name | None:
    """Best-effort first/last split. Returns None when there is no usable first+last."""
    text = re.sub(r"\(.*?\)|\".*?\"", " ", full_name or "")  # drop nicknames in () or ""
    text = re.sub(r"[,]", " ", text)
    tokens = [t for t in text.split() if t]
    tokens = [t for t in tokens if clean_token(t.rstrip(".")) not in HONORIFICS]
    while tokens and clean_token(tokens[-1].rstrip(".")) in SUFFIXES:
        tokens.pop()
    # drop middle initials like "J." but keep single-letter first names only if alone
    if len(tokens) > 2:
        tokens = [tokens[0]] + [t for t in tokens[1:-1] if len(t.rstrip(".")) > 1] + [tokens[-1]]
    if len(tokens) < 2:
        return None
    first = tokens[0]
    # keep particles with the last name: "Van Houten", "De La Cruz"
    last_tokens = [tokens[-1]]
    i = len(tokens) - 2
    while i > 0 and clean_token(tokens[i]) in _PARTICLES:
        last_tokens.insert(0, tokens[i])
        i -= 1
    last = " ".join(last_tokens)
    if not clean_token(first) or not clean_token(last):
        return None
    return Name(full=" ".join(tokens), first=first, last=last)


def name_key(full_name: str) -> str:
    """Comparison key: 'Mike  O'Brien Jr.' -> 'mike obrien'."""
    n = split_name(full_name)
    if n is None:
        return clean_token(full_name)
    return f"{clean_token(n.first)} {clean_token(n.last)}"


# Common short forms, so "Mike Kowalski" on the site and "Michael Kowalski" on a BBB or
# license record are recognised as one person.
NICKNAMES = {
    "mike": "michael", "mick": "michael", "tom": "thomas", "tommy": "thomas",
    "bob": "robert", "rob": "robert", "bobby": "robert", "bill": "william", "will": "william",
    "billy": "william", "jim": "james", "jimmy": "james", "joe": "joseph", "joey": "joseph",
    "dave": "david", "dan": "daniel", "danny": "daniel", "chris": "christopher",
    "steve": "steven", "stephen": "steven", "tony": "anthony", "matt": "matthew",
    "nick": "nicholas", "rich": "richard", "rick": "richard", "dick": "richard",
    "ed": "edward", "eddie": "edward", "jeff": "jeffrey", "ken": "kenneth", "pat": "patrick",
    "sam": "samuel", "ron": "ronald", "don": "donald", "greg": "gregory", "andy": "andrew",
    "drew": "andrew", "larry": "lawrence", "jon": "jonathan", "johnny": "john",
    "jack": "john", "liz": "elizabeth", "beth": "elizabeth", "kathy": "katherine",
    "kate": "katherine", "sue": "susan", "jen": "jennifer", "jenny": "jennifer",
    "pete": "peter", "vinny": "vincent", "vince": "vincent", "sal": "salvatore",
    "frank": "francis", "fran": "francis", "al": "albert", "gene": "eugene",
}


def person_key(full_name: str) -> str:
    """name_key with nicknames folded: 'Mike Kowalski' and 'Michael Kowalski' match."""
    key = name_key(full_name)
    first, _, last = key.partition(" ")
    return f"{NICKNAMES.get(first, first)} {last}".strip()
