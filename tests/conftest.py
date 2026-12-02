from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def html(name: str) -> str:
    return (FIXTURES / "html" / name).read_text(encoding="utf-8")


def llm_json(name: str) -> dict:
    return json.loads((FIXTURES / "llm" / name).read_text(encoding="utf-8"))


@pytest.fixture
def fixture_html():
    return html


@pytest.fixture
def fixture_llm():
    return llm_json
