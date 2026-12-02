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
