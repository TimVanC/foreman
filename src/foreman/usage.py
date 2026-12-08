"""Log paid API calls so cost per company can be measured."""

from __future__ import annotations

import logging

import psycopg

log = logging.getLogger(__name__)

# USD per 1M tokens (input, output). The Haiku 5.5 rate applies to prompts up to 100K tokens.
ANTHROPIC_PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
# Approximate list prices per call; adjust to your plan.
PLACES_TEXT_SEARCH_USD = 0.032
MILLIONVERIFIER_USD = 0.0007
HUNTER_FINDER_USD = 0.049


class BudgetExceeded(RuntimeError):
    """This month's Claude spend has reached the cap. Work waits for next month."""


def month_spend(conn: psycopg.Connection, provider: str) -> float:
    row = conn.execute(
        "SELECT coalesce(sum(cost_usd), 0) AS usd FROM api_usage"
        " WHERE provider=%s AND created_at >= date_trunc('month', now())",
        (provider,),
    ).fetchone()
    return float(row["usd"] if isinstance(row, dict) else row[0])


def over_budget(conn: psycopg.Connection | None, provider: str, budget_usd: float) -> str | None:
    """A message if this calendar month's spend with `provider` has reached the cap, else
    None. A budget of 0 or less means no cap."""
    if conn is None or budget_usd <= 0:
        return None
    spent = month_spend(conn, provider)
    if spent >= budget_usd:
        return f"{provider} spend this month is ${spent:.2f}, at the ${budget_usd:.2f} cap"
    return None


def check_claude_budget(conn: psycopg.Connection | None, budget_usd: float) -> None:
    """Raise BudgetExceeded once this calendar month's Claude spend reaches the cap."""
    msg = over_budget(conn, "anthropic", budget_usd)
    if msg:
        raise BudgetExceeded(msg)


def anthropic_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    inp, out = ANTHROPIC_PRICES.get(model, (2.0, 10.0))
    return (input_tokens * inp + output_tokens * out) / 1_000_000


def record(
    conn: psycopg.Connection | None,
    provider: str,
    cost_usd: float,
    *,
    company_id: int | None = None,
    detail: str | None = None,
    units: float = 1,
) -> None:
    if conn is None:
        return
    try:
        conn.execute(
            "INSERT INTO api_usage (company_id, provider, detail, units, cost_usd)"
            " VALUES (%s, %s, %s, %s, %s)",
            (company_id, provider, detail, units, round(cost_usd, 5)),
        )
    except psycopg.Error:  # bookkeeping must never break a run
        log.warning("could not record api usage", exc_info=True)
