from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.integration.business_client import BusinessAuthError
from app.runtime.trial_budget import TrialBudgetManager


class _FakeBusinessClient:
    def identity(self, token: str) -> dict:
        if token == "valid-session-token":
            return {"ownerId": "user-123", "allowedTools": []}
        raise BusinessAuthError("invalid session")


def _make_client(tmp_path: Path) -> TestClient:
    app = create_app(
        state_dir=tmp_path / "agent-state",
        integration={
            "runtime_root": str(tmp_path / "runtime"),
            "harness_root": str(tmp_path / "harness"),
            "plugin_worktree": str(tmp_path / "plugin"),
            "mock_requests": "",
        },
        official_trial={
            "enabled": True,
            "owner": "studypilot-prod-owner",
            "allowed_origins": ("http://127.0.0.1:8101",),
            "allowed_hosts": ("testserver",),
        },
        official_test_client_hosts=("testclient", "testserver"),
        trial_budget_manager=TrialBudgetManager(file_path=tmp_path / "ledger.json", bootstrap=True),
        official_only=True,
        local_direct_enabled=True,
        business_client=_FakeBusinessClient(),
        require_business_auth=True,
    )
    return TestClient(app)


def test_providers_endpoint_requires_valid_business_session(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    headers = {"Origin": "http://127.0.0.1:8101", "Host": "testserver"}

    # Missing token -> 401
    r_missing = client.get("/agent/v1/settings/providers", headers=headers)
    assert r_missing.status_code == 401

    # Invalid token -> 401
    r_bad = client.get(
        "/agent/v1/settings/providers",
        headers={**headers, "X-StudyPilot-Business-Token": "wrong-token"},
    )
    assert r_bad.status_code == 401

    # Valid token -> 200
    r_ok = client.get(
        "/agent/v1/settings/providers",
        headers={**headers, "X-StudyPilot-Business-Token": "valid-session-token"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["providers"] == []
