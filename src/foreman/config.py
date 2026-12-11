"""Settings read from the environment (.env locally, Railway variables in production)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    anthropic_api_key: str = ""
    google_places_api_key: str = ""
    millionverifier_api_key: str = ""
    hunter_api_key: str = ""
    mail_secret: str = ""  # the dashboard's MAIL_SECRET (or SESSION_SECRET); needed to send
    user_agent: str = "ForemanBot/0.1 (+https://vanhaus.dev/foreman)"
    data_dir: Path = ROOT / "data"
    max_pages: int = 10
    host_delay_seconds: float = 1.5
    extract_model: str = "claude-haiku-5-5"
    escalate_model: str = "claude-sonnet-5-5"
    max_attempts: int = 3
    claude_monthly_budget_usd: float = 10.0
    hunter_monthly_budget_usd: float = 10.0
    record_sources: tuple[str, ...] = field(default_factory=lambda: ("bbb",))
    prompts_dir: Path = ROOT / "prompts"
    migrations_dir: Path = ROOT / "migrations"

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            env_names = ", ".join(n.upper() for n in missing)
            raise RuntimeError(f"Missing configuration: {env_names}. Set it in .env.")


# Values saved in the dashboard's Settings, loaded by settings_store.apply() at the start
# of a run. They win over environment variables.
_OVERRIDES: dict[str, Any] = {}


def set_overrides(values: dict[str, Any]) -> None:
    _OVERRIDES.clear()
    _OVERRIDES.update(values)
    get_settings.cache_clear()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Environment settings with any dashboard overrides applied."""
    base = env_settings()
    return replace(base, **_OVERRIDES) if _OVERRIDES else base


def env_settings() -> Settings:
    """Settings from the environment (.env locally, Railway variables in production)."""
    load_dotenv(ROOT / ".env")
    data_dir = Path(_env("FOREMAN_DATA_DIR", "data"))
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir
    sources = _env("FOREMAN_ENABLED_RECORD_SOURCES", "bbb")
    return Settings(
        database_url=_env("DATABASE_URL"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        google_places_api_key=_env("GOOGLE_PLACES_API_KEY"),
        millionverifier_api_key=_env("MILLIONVERIFIER_API_KEY"),
        hunter_api_key=_env("HUNTER_API_KEY"),
        mail_secret=_env("MAIL_SECRET") or _env("SESSION_SECRET"),
        user_agent=_env("FOREMAN_USER_AGENT", Settings.user_agent),
        data_dir=data_dir,
        max_pages=int(_env("FOREMAN_MAX_PAGES", "10")),
        host_delay_seconds=float(_env("FOREMAN_HOST_DELAY_SECONDS", "1.5")),
        extract_model=_env("FOREMAN_EXTRACT_MODEL", "claude-haiku-5-5"),
        escalate_model=_env("FOREMAN_ESCALATE_MODEL", "claude-sonnet-5-5"),
        max_attempts=int(_env("FOREMAN_MAX_ATTEMPTS", "3")),
        claude_monthly_budget_usd=float(_env("FOREMAN_CLAUDE_MONTHLY_BUDGET", "10")),
        hunter_monthly_budget_usd=float(_env("FOREMAN_HUNTER_MONTHLY_BUDGET", "10")),
        record_sources=tuple(s.strip() for s in sources.split(",") if s.strip()),
    )
