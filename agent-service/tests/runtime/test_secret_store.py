"""Unit tests for DevEphemeralSecretStore (TDD RED).

Rules:
- Key held strictly in process memory, never written to disk, SQLite, or logs.
- Status returns masked metadata only (configured: bool), never raw bytes or key fragments.
- Clearing key wipes memory and notifies active session hooks.
"""
from __future__ import annotations

import pytest

from app.runtime.secret_store import DevEphemeralSecretStore, InvalidKeyError


def test_secret_store_set_and_get():
    store = DevEphemeralSecretStore()
    assert store.get_key("owner-1") is None
    assert store.get_status("owner-1") == {
        "configured": False,
        "provider": "deepseek-official",
        "model": "deepseek-flash",
    }

    store.set_key("owner-1", "sk-1234567890abcdef1234567890abcdef")
    assert store.get_key("owner-1") == "sk-1234567890abcdef1234567890abcdef"

    # Status must NEVER echo the key or key fragments
    status = store.get_status("owner-1")
    assert status["configured"] is True
    assert status["provider"] == "deepseek-official"
    assert status["model"] == "deepseek-flash"
    assert "key" not in status
    assert "sk-" not in str(status)


def test_secret_store_clear():
    store = DevEphemeralSecretStore()
    store.set_key("owner-1", "sk-valid-key-here-1234567890123456")
    assert store.get_status("owner-1")["configured"] is True

    store.clear_key("owner-1")
    assert store.get_key("owner-1") is None
    assert store.get_status("owner-1")["configured"] is False


def test_invalid_key_rejected():
    store = DevEphemeralSecretStore()
    with pytest.raises(InvalidKeyError):
        store.set_key("owner-1", "")
    with pytest.raises(InvalidKeyError):
        store.set_key("owner-1", "   ")
    with pytest.raises(InvalidKeyError):
        store.set_key("owner-1", "short")
