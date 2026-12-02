"""Pluggable public-records sources. Add a state or board by adding a module + registry entry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from foreman.context import Context


@dataclass
class RecordFinding:
    full_name: str
    role: str
    source_url: str
    snippet: str
    confidence: float


class RecordSource(Protocol):
    name: str

    def applies(self, company: dict) -> bool: ...

    def lookup(self, ctx: Context, company: dict) -> list[RecordFinding]: ...


REGISTRY: dict[str, Callable[[], RecordSource]] = {}


def register(name: str):
    def wrap(factory: Callable[[], RecordSource]):
        REGISTRY[name] = factory
        return factory

    return wrap
