"""Settings saved in the dashboard: API keys, spend caps and the pitch reach the worker."""

from __future__ import annotations

import pytest
from psycopg.types.json import Jsonb

from foreman import config, settings_store
from foreman.config import get_settings
from foreman.context import Context
from foreman.stages import draft

from .conftest import TEST_DB_URL
from .test_send import SEALED, SECRET  # sealed by the dashboard's seal() with SECRET

pytestmark = pytest.mark.skipif(not TEST_DB_URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "GOOGLE_PLACES_API_KEY", "MILLIONVERIFIER_API_KEY",
                 "HUNTER_API_KEY", "FOREMAN_CLAUDE_MONTHLY_BUDGET", "SESSION_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HUNTER_API_KEY", "from-railway")
    monkeypatch.setenv("MAIL_SECRET", SECRET)
    config.set_overrides({})
    yield
    config.set_overrides({})


def save(conn, key, *, value=None, sealed=None):
    conn.execute(
        "INSERT INTO app_settings (key, secret, value, value_enc, hint)"
        " VALUES (%s, %s, %s, %s, %s)",
        (key, sealed is not None, None if value is None else Jsonb(value), sealed,
         "mple" if sealed else None))
    conn.commit()


def test_dashboard_values_win_and_the_rest_fall_back_to_the_environment(conn):
    save(conn, "api.anthropic", sealed=SEALED)
    save(conn, "budget.claude_monthly_usd", value=25)
    found = settings_store.apply(conn)
    assert set(found) == {"anthropic_api_key", "claude_monthly_budget_usd"}
    s = get_settings()
    assert s.anthropic_api_key == "1000.refresh-token.example"
    assert s.claude_monthly_budget_usd == 25.0
    assert s.hunter_api_key == "from-railway"           # not saved in Settings
    assert s.hunter_monthly_budget_usd == 10.0
    assert Context(conn=conn).settings.anthropic_api_key == "1000.refresh-token.example"

    report = settings_store.get_value(conn, "worker.env")
    assert report == {"env": ["HUNTER_API_KEY"], "mail_secret": True, "unreadable": []}


def test_a_key_the_worker_cant_decrypt_falls_back_and_is_reported(conn, monkeypatch):
    save(conn, "api.hunter", sealed=SEALED)
    monkeypatch.setenv("MAIL_SECRET", "y" * 40)
    settings_store.apply(conn)
    assert get_settings().hunter_api_key == "from-railway"
    assert settings_store.get_value(conn, "worker.env")["unreadable"] == ["api.hunter"]


def test_pitch_is_seeded_from_the_file_once_then_read_from_settings(conn):
    settings_store.apply(conn)
    seeded = settings_store.get_value(conn, "outreach")
    assert seeded == draft.outreach_dict()
    assert draft.load_outreach(conn=conn) == draft.load_outreach()

    conn.execute("UPDATE app_settings SET value = value || %s WHERE key='outreach'",
                 (Jsonb({"call_to_action": "a 15-minute call", "body_words": {"min": 60, "max": 90},
                         "banned_phrases": []}),))
    conn.commit()
    cfg = draft.load_outreach(conn=conn)
    assert cfg.call_to_action == "a 15-minute call"
    assert (cfg.min_words, cfg.max_words, cfg.banned_phrases) == (60, 90, ())
    assert cfg.sender_name == draft.load_outreach().sender_name

    settings_store.apply(conn)  # a later run doesn't overwrite the edit
    assert draft.load_outreach(conn=conn).call_to_action == "a 15-minute call"


def test_dashboard_role_can_write_keys_but_not_read_them(conn):
    """Column grants: the dashboard role sees the hint, never the sealed value."""
    import psycopg

    role = conn.execute("SELECT 1 FROM pg_roles WHERE rolname='foreman_dashboard'").fetchone()
    if role is None:
        pytest.skip("no foreman_dashboard role in this database")
    schema = conn.execute("SELECT current_schema() AS s").fetchone()["s"]
    conn.execute(f"GRANT USAGE ON SCHEMA {schema} TO foreman_dashboard")
    conn.execute("SET ROLE foreman_dashboard")
    try:
        # What dashboard/lib/settings.ts does: update, else insert (an upsert would need
        # SELECT on value_enc, which the role deliberately lacks).
        updated = conn.execute(
            "UPDATE app_settings SET value_enc=%s, hint='…mple', updated_by='joe',"
            " updated_at=now() WHERE key='api.hunter' RETURNING key", (SEALED,)).fetchall()
        assert updated == []
        conn.execute(
            "INSERT INTO app_settings (key, secret, value_enc, hint, updated_by)"
            " VALUES ('api.hunter', true, %s, '…mple', 'joe')", (SEALED,))
        assert conn.execute(
            "UPDATE app_settings SET value_enc=%s WHERE key='api.hunter' RETURNING key",
            (SEALED,)).fetchall() == [{"key": "api.hunter"}]
        conn.execute("INSERT INTO settings_log (key, action, changed_by)"
                     " VALUES ('api.hunter', 'set', 'joe')")
        assert conn.execute("SELECT key, hint FROM app_settings").fetchone()["hint"] == "…mple"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT value_enc FROM app_settings")
    finally:
        conn.rollback()
        conn.execute("RESET ROLE")
        conn.commit()
