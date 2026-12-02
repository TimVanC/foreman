"""MillionVerifier single-email API. No DIY SMTP checks (cloud hosts block port 25)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from foreman.config import get_settings

URL = "https://api.millionverifier.com/api/v3/"

# MillionVerifier result -> our verification_status. catch_all is never "valid".
STATUS_MAP = {
    "ok": "valid",
    "catch_all": "unverifiable",
    "unknown": "unknown",
    "invalid": "invalid",
    "disposable": "invalid",
}


@dataclass
class Verification:
    email: str
    status: str  # valid | invalid | unverifiable | unknown | risky
    raw: str
    is_catch_all: bool


def map_result(result: str, quality: str | None = None) -> str:
    status = STATUS_MAP.get((result or "").lower(), "unknown")
    if status == "valid" and (quality or "").lower() == "risky":
        return "risky"
    return status


class MillionVerifier:
    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None):
        self.api_key = api_key or get_settings().millionverifier_api_key
        if not self.api_key:
            raise RuntimeError("MILLIONVERIFIER_API_KEY is not set")
        self.client = client or httpx.Client(timeout=30)

    def verify(self, email: str) -> Verification:
        resp = self.client.get(URL, params={"api": self.api_key, "email": email, "timeout": 20})
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"MillionVerifier error: {data['error']}")
        result = data.get("result", "unknown")
        return Verification(
            email=email,
            status=map_result(result, data.get("quality")),
            raw=result,
            is_catch_all=result == "catch_all",
        )
