"""Raw HTML cache on local disk, keyed by sha256 of the content."""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

from foreman.config import get_settings


def html_hash(html: str) -> str:
    return hashlib.sha256(html.encode("utf-8", "replace")).hexdigest()


def _root() -> Path:
    return get_settings().data_dir / "html"


def save(html: str) -> tuple[str, str]:
    """Store HTML; returns (hash, storage_key). Idempotent."""
    digest = html_hash(html)
    key = f"{digest[:2]}/{digest}.html.gz"
    path = _root() / key
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(gzip.compress(html.encode("utf-8", "replace")))
        tmp.replace(path)
    return digest, key


def load(storage_key: str) -> str:
    return gzip.decompress((_root() / storage_key).read_bytes()).decode("utf-8", "replace")


def exists(storage_key: str | None) -> bool:
    return bool(storage_key) and (_root() / storage_key).exists()
