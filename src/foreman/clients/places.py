"""Google Places API (New) Text Search for trade + county discovery."""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from foreman.config import get_settings

URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.websiteUri",
        "places.nationalPhoneNumber",
        "places.businessStatus",
        "nextPageToken",
    ]
)


PAGE_SIZE = 20
MAX_PAGES = 3


@dataclass
class Place:
    place_id: str
    name: str
    website: str | None
    phone: str | None


def search(query: str, *, max_results: int = 60, api_key: str | None = None,
           client: httpx.Client | None = None) -> tuple[list[Place], int]:
    """Returns (places, number_of_requests_made). Text Search caps at 60 results."""
    key = api_key or get_settings().google_places_api_key
    if not key:
        raise RuntimeError("GOOGLE_PLACES_API_KEY is not set")
    http = client or httpx.Client(timeout=30)
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELDS}
    places: list[Place] = []
    seen: set[str] = set()
    token: str | None = None
    requests = 0
    # Text Search returns at most 60 results in pages of 20, so never more than 3 requests.
    # Google sometimes keeps handing back a page token with an empty page; each of those
    # requests is billed, so stop as soon as a page adds nothing new.
    max_pages = min(MAX_PAGES, -(-max_results // PAGE_SIZE))
    while requests < max_pages and len(places) < max_results:
        body: dict = {"textQuery": query, "pageSize": PAGE_SIZE, "regionCode": "US"}
        if token:
            body["pageToken"] = token
        resp = http.post(URL, json=body, headers=headers)
        requests += 1
        resp.raise_for_status()
        data = resp.json()
        added = 0
        for p in data.get("places", []):
            if p["id"] in seen or p.get("businessStatus") not in (None, "OPERATIONAL"):
                continue
            seen.add(p["id"])
            added += 1
            places.append(
                Place(
                    place_id=p["id"],
                    name=(p.get("displayName") or {}).get("text", ""),
                    website=p.get("websiteUri"),
                    phone=p.get("nationalPhoneNumber"),
                )
            )
        token = data.get("nextPageToken")
        if not token or added == 0:
            break
        if client is None:
            time.sleep(1.5)  # next page token needs a moment to become valid
    return places[:max_results], requests
