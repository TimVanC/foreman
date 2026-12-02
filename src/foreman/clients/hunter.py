"""Hunter Email Finder. Last resort: only called when no verified owner email exists."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from foreman.config import get_settings

FINDER_URL = "https://api.hunter.io/v2/email-finder"


@dataclass
class HunterResult:
    email: str
    score: int | None
    sources: list[str]


class Hunter:
    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None):
        self.api_key = api_key or get_settings().hunter_api_key
        if not self.api_key:
            raise RuntimeError("HUNTER_API_KEY is not set")
        self.client = client or httpx.Client(timeout=30)

    def find(self, domain: str, first_name: str, last_name: str) -> HunterResult | None:
        resp = self.client.get(
            FINDER_URL,
            params={
                "domain": domain,
                "first_name": first_name,
                "last_name": last_name,
                "api_key": self.api_key,
            },
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json().get("data") or {}
        if not data.get("email"):
            return None
        return HunterResult(
            email=data["email"].lower(),
            score=data.get("score"),
            sources=[s.get("uri") for s in data.get("sources", []) if s.get("uri")],
        )
