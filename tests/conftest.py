from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.rows import dict_row

from foreman import db
from foreman.config import ROOT, get_settings

FIXTURES = Path(__file__).parent / "fixtures"

load_dotenv(ROOT / ".env")
# Database tests run only when TEST_DATABASE_URL is set. Direct endpoint, not the pooler: the
# tests set search_path for their session, which PgBouncer's transaction mode would not keep.
TEST_DB_URL = (os.environ.get("TEST_DATABASE_URL") or "").replace("-pooler.", ".") or None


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


@pytest.fixture
def conn(monkeypatch, tmp_path):
    """A connection to a throwaway schema with every migration applied; dropped afterwards."""
    schema = f"foreman_test_{uuid.uuid4().hex[:8]}"
    c = psycopg.connect(TEST_DB_URL, row_factory=dict_row, prepare_threshold=None)
    c.execute(f"CREATE SCHEMA {schema}")
    c.execute(f"SET search_path TO {schema}")
    c.commit()
    monkeypatch.setenv("FOREMAN_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    db.migrate(c)
    yield c
    c.rollback()
    c.execute(f"DROP SCHEMA {schema} CASCADE")
    c.commit()
    c.close()
    get_settings.cache_clear()
