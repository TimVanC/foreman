"""Per-worker context: DB connection, settings, and lazily built API clients."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from foreman.config import Settings, get_settings
from foreman.db import Conn
from foreman.fetch import Fetcher


@dataclass
class Context:
    conn: Conn
    settings: Settings = field(default_factory=get_settings)
    fetcher: Fetcher | None = None
    options: dict[str, Any] = field(default_factory=dict)  # e.g. regenerate_drafts, force
    _clients: dict[str, Any] = field(default_factory=dict)

    def get_fetcher(self) -> Fetcher:
        if self.fetcher is None:
            self.fetcher = Fetcher()
        return self.fetcher

    def client(self, name: str) -> Any | None:
        """'llm' | 'drafter' | 'verifier' | 'hunter'. None when its API key is not configured."""
        if name in self._clients:
            return self._clients[name]
        client = None
        s = self.settings
        if name == "llm" and s.anthropic_api_key:
            from foreman.clients.llm import ClaudeExtractor

            client = ClaudeExtractor()
        elif name == "verifier" and s.millionverifier_api_key:
            from foreman.clients.millionverifier import MillionVerifier

            client = MillionVerifier()
        elif name == "drafter" and s.anthropic_api_key:
            from foreman.clients.drafter import ClaudeDrafter

            client = ClaudeDrafter()
        elif name == "hunter" and s.hunter_api_key:
            from foreman.clients.hunter import Hunter

            client = Hunter()
        self._clients[name] = client
        return client

    def set_client(self, name: str, client: Any) -> None:
        """Inject a client (tests, or a shared instance across workers)."""
        self._clients[name] = client
