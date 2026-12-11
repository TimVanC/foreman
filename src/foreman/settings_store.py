"""Settings edited in the dashboard, stored in `app_settings` (migration 008).

At the start of a run the worker calls `apply(conn)`: API keys and spend caps saved in the
dashboard override the environment variables; anything not saved there keeps using the
environment. API keys are sealed by the dashboard with MAIL_SECRET (or SESSION_SECRET), the
same key the Zoho connection uses, so the worker needs that variable to read them.
"""

from __future__ import annotations

import logging
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from foreman import config
from foreman.clients.zoho import MailError, open_sealed
from foreman.db import Conn

log = logging.getLogger(__name__)

# app_settings key -> (Settings field, environment variable)
SECRETS = {
    "api.anthropic": ("anthropic_api_key", "ANTHROPIC_API_KEY"),
    "api.google_places": ("google_places_api_key", "GOOGLE_PLACES_API_KEY"),
    "api.millionverifier": ("millionverifier_api_key", "MILLIONVERIFIER_API_KEY"),
    "api.hunter": ("hunter_api_key", "HUNTER_API_KEY"),
}
NUMBERS = {
    "budget.claude_monthly_usd": ("claude_monthly_budget_usd", "FOREMAN_CLAUDE_MONTHLY_BUDGET"),
    "budget.hunter_monthly_usd": ("hunter_monthly_budget_usd", "FOREMAN_HUNTER_MONTHLY_BUDGET"),
}
OUTREACH = "outreach"
WORKER_REPORT = "worker.env"  # what the worker found in its own environment (names only)


def get_value(conn: Conn, key: str) -> Any | None:
    """A plain (non-secret) setting, or None when it isn't saved."""
    row = conn.execute("SELECT value FROM app_settings WHERE key=%s AND NOT secret",
                       (key,)).fetchone()
    return None if row is None else row["value"]


def overrides(conn: Conn, secret: str) -> tuple[dict[str, Any], list[str]]:
    """(Settings fields to override, keys that could not be decrypted)."""
    out: dict[str, Any] = {}
    unreadable: list[str] = []
    rows = conn.execute(
        "SELECT key, value, value_enc FROM app_settings WHERE key = ANY(%s)",
        (list(SECRETS) + list(NUMBERS),)).fetchall()
    for r in rows:
        if r["key"] in SECRETS and r["value_enc"]:
            try:
                out[SECRETS[r["key"]][0]] = open_sealed(r["value_enc"], secret)
            except MailError:
                unreadable.append(r["key"])
        elif r["key"] in NUMBERS and r["value"] is not None:
            try:
                out[NUMBERS[r["key"]][0]] = float(r["value"])
            except (TypeError, ValueError):
                log.warning("setting %s is not a number: %r", r["key"], r["value"])
    return out, unreadable


def seed_outreach(conn: Conn) -> bool:
    """First run after migration 008: copy config/outreach.yaml into the dashboard's pitch
    setting, so Settings shows the pitch in use. Later edits happen in the dashboard."""
    if get_value(conn, OUTREACH) is not None:
        return False
    from foreman.stages.draft import OUTREACH_PATH, outreach_dict

    conn.execute(
        "INSERT INTO app_settings (key, value, updated_by) VALUES (%s, %s, 'worker')"
        " ON CONFLICT (key) DO NOTHING",
        (OUTREACH, Jsonb(outreach_dict(OUTREACH_PATH))))
    return True


def apply(conn: Conn) -> dict[str, Any]:
    """Load the dashboard's settings into this process. Returns the fields overridden.
    Never fails a run: on a database without migration 008 it does nothing."""
    base = config.env_settings()
    try:
        found, unreadable = overrides(conn, base.mail_secret)
        seed_outreach(conn)
        env_names = [env for _, env in (*SECRETS.values(), *NUMBERS.values())
                     if config._env(env)]
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_by, updated_at)"
            " VALUES (%s, %s, 'worker', now())"
            " ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()",
            (WORKER_REPORT, Jsonb({"env": env_names, "mail_secret": bool(base.mail_secret),
                                   "unreadable": unreadable})))
        conn.commit()
    except psycopg.errors.UndefinedTable:
        conn.rollback()
        return {}
    for key in unreadable:
        log.warning("can't read %s saved in Settings (MAIL_SECRET doesn't match the "
                    "dashboard's); using %s instead", key, SECRETS[key][1])
    config.set_overrides(found)
    if found:
        log.info("settings from the dashboard: %s", ", ".join(sorted(found)))
    return found
