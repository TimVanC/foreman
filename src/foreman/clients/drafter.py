"""Claude calls for email drafts: Sonnet writes, Haiku checks grounding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import anthropic
from pydantic import BaseModel

from foreman.clients.llm import load_prompt
from foreman.config import get_settings

DRAFT_PROMPT_VERSION = "draft_email_v1"
CHECK_PROMPT_VERSION = "draft_check_v1"
DRAFT_MODEL = "claude-sonnet-5-5"
CHECK_MODEL = "claude-haiku-5-5"


class DraftOut(BaseModel):
    subject: str
    opener: str
    body: str
    evidence_ids_used: list[int]


class CheckOut(BaseModel):
    unsupported_claims: list[str]
    personal_details: list[str]
    fake_familiarity: list[str]
    grounded: bool


@dataclass
class Call:
    output: BaseModel
    model: str
    input_tokens: int
    output_tokens: int


class Drafter(Protocol):
    def draft(self, *, system: str, user: str) -> Call: ...

    def check(self, *, user: str) -> Call: ...


class DraftRefused(RuntimeError):
    pass


class ClaudeDrafter:
    def __init__(self, api_key: str | None = None):
        key = api_key or get_settings().anthropic_api_key
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        self.client = anthropic.Anthropic(api_key=key, max_retries=4)
        self.check_system = load_prompt(CHECK_PROMPT_VERSION)

    def draft(self, *, system: str, user: str) -> Call:
        # Server-side fallback: if Sonnet declines, the API retries on a fallback model.
        response = self.client.beta.messages.parse(
            model=DRAFT_MODEL,
            max_tokens=8000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=DraftOut,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise DraftRefused(f"no draft returned (stop_reason={response.stop_reason})")
        return Call(response.parsed_output, response.model, response.usage.input_tokens,
                    response.usage.output_tokens)

    def check(self, *, user: str) -> Call:
        response = self.client.messages.parse(
            model=CHECK_MODEL,
            max_tokens=8000,
            system=self.check_system,
            messages=[{"role": "user", "content": user}],
            output_format=CheckOut,
        )
        if response.parsed_output is None:
            raise RuntimeError(f"grounding check returned nothing ({response.stop_reason})")
        return Call(response.parsed_output, response.model, response.usage.input_tokens,
                    response.usage.output_tokens)
