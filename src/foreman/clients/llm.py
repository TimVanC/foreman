"""Structured extraction with Claude: Haiku by default, Sonnet for ambiguous pages."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import anthropic
from pydantic import BaseModel

from foreman.config import get_settings

log = logging.getLogger(__name__)

PROMPT_VERSION = "extract_v4"


class PersonOut(BaseModel):
    full_name: str
    role: str
    evidence: str
    confidence: float
    is_decision_maker: bool | None = None


class ContactOut(BaseModel):
    value: str
    belongs_to: str


FACT_KINDS = (
    "founded", "years_in_business", "service", "service_area", "license", "certification",
    "review", "review_reply", "award", "team_size", "specialty",
)


class FactOut(BaseModel):
    kind: str
    quote: str


class PageExtraction(BaseModel):
    people: list[PersonOut]
    emails: list[ContactOut]
    phones: list[ContactOut]
    company_name: str
    ambiguous: bool
    notes: str
    company_facts: list[FactOut] = []  # added in extract_v3; older cached outputs lack it


@dataclass
class LLMResult:
    output: PageExtraction
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class Extractor(Protocol):
    def extract(self, *, page_text: str, url: str, company: str, model: str) -> LLMResult: ...


class ExtractionRefused(RuntimeError):
    pass


@lru_cache(maxsize=4)
def load_prompt(version: str = PROMPT_VERSION, prompts_dir: Path | None = None) -> str:
    prompts_dir = prompts_dir or get_settings().prompts_dir
    return (prompts_dir / f"{version}.md").read_text(encoding="utf-8")


def build_user_message(*, page_text: str, url: str, company: str) -> str:
    return (
        f"Company (from our records, may be incomplete): {company or 'unknown'}\n"
        f"Page URL: {url}\n\n"
        f"<page_text>\n{page_text}\n</page_text>"
    )


class ClaudeExtractor:
    def __init__(self, api_key: str | None = None, prompt_version: str = PROMPT_VERSION):
        settings = get_settings()
        key = api_key or settings.anthropic_api_key
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        self.client = anthropic.Anthropic(api_key=key, max_retries=4)
        self.system = load_prompt(prompt_version)

    def extract(self, *, page_text: str, url: str, company: str, model: str) -> LLMResult:
        response = self.client.messages.parse(
            model=model,
            max_tokens=16000,  # Haiku 5.5 thinks by default; thinking counts toward this
            system=self.system,
            messages=[
                {
                    "role": "user",
                    "content": build_user_message(page_text=page_text, url=url, company=company),
                }
            ],
            output_format=PageExtraction,
        )
        if response.stop_reason == "refusal":
            raise ExtractionRefused(f"{model} declined {url}")
        if response.parsed_output is None:
            raise ValueError(f"{model} returned no parsable output for {url}")
        return LLMResult(
            output=response.parsed_output,
            model=model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
