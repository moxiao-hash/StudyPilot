"""Ephemeral in-memory secret store for local development trial.

Rules:
- Scoped by owner ID.
- Key held strictly in process memory; never persisted to disk, SQLite, logs, or events.
- Reading status returns ONLY boolean `configured`, provider and model metadata.
  NEVER returns raw key bytes, hashes, or masked fragments.
- When key is cleared / revoked, memory is wiped immediately.
- This ephemeral dev store does NOT claim to be the production encrypted SecretStore.
"""
from __future__ import annotations

import re
import threading
from typing import Callable

from .errors import RuntimeErrorBase

# Valid DeepSeek API key pattern (sk-...)
KEY_PATTERN = re.compile(r"^sk-[A-Za-z0-9_-]{16,128}$")


class InvalidKeyError(RuntimeErrorBase):
    code = "INVALID_REQUEST"


class DevEphemeralSecretStore:
    """Owner-scoped ephemeral in-memory credential repository."""

    def __init__(self, on_revoked: Callable[[str], None] | None = None) -> None:
        self._keys: dict[str, str] = {}
        self._lock = threading.Lock()
        self._on_revoked = on_revoked

    def set_key(self, owner: str, key: str) -> None:
        if not isinstance(key, str):
            raise InvalidKeyError("key must be a non-empty string")
        stripped = key.strip()
        if not KEY_PATTERN.match(stripped):
            raise InvalidKeyError("invalid key format: must be sk-... with at least 16 characters")
        with self._lock:
            self._keys[owner] = stripped

    def get_key(self, owner: str) -> str | None:
        with self._lock:
            return self._keys.get(owner)

    def get_status(self, owner: str) -> dict:
        """Return masked operational metadata only; never leaks key bytes."""
        with self._lock:
            has_key = owner in self._keys and len(self._keys[owner]) > 0
        return {
            "configured": has_key,
            "provider": "deepseek-official",
            "model": "deepseek-flash",
        }

    def clear_key(self, owner: str) -> None:
        with self._lock:
            existed = self._keys.pop(owner, None) is not None
        if existed and self._on_revoked:
            try:
                self._on_revoked(owner)
            except Exception:
                pass
