"""RED tests for session business identity binding (M2-Z2).

Ensures:
- Session binding takes opaque token, resolves real principal from Java client
- OwnerId is strictly derived from Java response, never trusted from client
- Session isolation across users (A vs B)
- Owner mismatch on reuse rejected
- Token lives only in memory, never persisted
- Logout/close unbinds completely
"""
import pytest
from unittest.mock import MagicMock

from app.runtime.business_binding import (
    BusinessBindingManager,
    SessionBusinessBinding,
    BusinessBindingError,
    BusinessBindingOwnerMismatch,
)


from app.integration.business_client import ALLOWED_BUSINESS_TOOLS

def _setup_mock_client():
    client = MagicMock()
    client.identity.return_value = {
        "ownerId": "principal-alice",
        "allowedTools": list(ALLOWED_BUSINESS_TOOLS),
    }
    client.tools.return_value = [
        {"name": t, "description": f"desc {t}", "parameters": {}, "effect": "READ"}
        for t in ALLOWED_BUSINESS_TOOLS
    ]
    return client


def test_business_binding_resolves_owner_from_java_client():
    client = _setup_mock_client()

    mgr = BusinessBindingManager(client=client)
    binding = mgr.bind(session_id="sess-01", token="tok-alice-123")

    assert binding.session_id == "sess-01"
    assert binding.owner_id == "principal-alice"
    assert binding.token == "tok-alice-123"
    client.identity.assert_called_once_with("tok-alice-123")
    client.tools.assert_called_once_with("tok-alice-123")

    # get_binding retrieves from memory
    retrieved = mgr.get("sess-01")
    assert retrieved is binding


def test_business_binding_rejects_owner_mismatch():
    client = _setup_mock_client()
    client.identity.return_value = {
        "ownerId": "principal-bob",
        "allowedTools": list(ALLOWED_BUSINESS_TOOLS),
    }

    mgr = BusinessBindingManager(client=client)
    # Session already belongs to alice
    with pytest.raises(BusinessBindingOwnerMismatch):
        mgr.bind(session_id="sess-01", token="tok-bob-456", expected_owner="principal-alice")


def test_business_binding_unbind_and_clear():
    client = _setup_mock_client()

    mgr = BusinessBindingManager(client=client)
    mgr.bind(session_id="sess-01", token="tok-alice")
    mgr.bind(session_id="sess-02", token="tok-alice")

    assert mgr.get("sess-01") is not None
    mgr.unbind("sess-01")
    assert mgr.get("sess-01") is None
    assert mgr.get("sess-02") is not None

    mgr.clear_all()
    assert mgr.get("sess-02") is None


def test_business_binding_memory_only_not_in_state():
    client = _setup_mock_client()

    mgr = BusinessBindingManager(client=client)
    mgr.bind(session_id="sess-01", token="secret-token-xyz")

    # Ensure no file persistence attributes or methods exist
    assert not hasattr(mgr, "save")
    assert not hasattr(mgr, "file_path")
    assert "secret-token-xyz" not in str(mgr.__dict__.get("state_file", ""))
