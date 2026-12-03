"""Tests for the internal active-model-config bridge in agent-service."""
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.runtime.trial_budget import TrialBudgetManager
from tests.api.test_official_security import ORIGIN, TOKEN, trial_config
from tests.fakes import FakeControlWorker

INTERNAL_TOKEN = "bridge-internal-token-123"


def _client(tmp_path, *, internal_token: str | None = INTERNAL_TOKEN) -> TestClient:
    app = create_app(
        state_dir=tmp_path / "state",
        worker_factory=FakeControlWorker,
        official_trial=trial_config(),
        official_only=True,
        local_direct_enabled=True,
        official_test_client_hosts=("testclient",),
        trial_budget_manager=TrialBudgetManager(tmp_path / "budget.json", bootstrap=True),
        internal_service_token=internal_token,
    )
    return TestClient(app, headers={"Origin": ORIGIN, "Authorization": f"Bearer {TOKEN}"})


def test_internal_bridge_disabled_without_token(tmp_path) -> None:
    with _client(tmp_path, internal_token="") as client:
        resp = client.get(
            "/internal/runtime/active-model-config",
            headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
        )
        assert resp.status_code == 404


def test_internal_bridge_requires_valid_token(tmp_path) -> None:
    with _client(tmp_path) as client:
        assert client.get("/internal/runtime/active-model-config").status_code == 401
        assert (
            client.get(
                "/internal/runtime/active-model-config",
                headers={"X-Internal-Service-Token": "wrong"},
            ).status_code
            == 401
        )


def test_internal_bridge_tracks_active_provider_and_key_lifecycle(tmp_path) -> None:
    with _client(tmp_path) as client:
        initial = client.get(
            "/internal/runtime/active-model-config",
            headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
        )
        assert initial.status_code == 200
        assert initial.headers.get("cache-control") == "no-store"
        assert initial.json()["configured"] is False
        assert initial.json()["apiKey"] is None

        save_resp = client.post(
            "/agent/v1/settings/providers",
            json={
                "name": "magpie",
                "baseUrl": "https://provider.example.invalid/v1",
                "activeModel": "group/mix-plus",
                "models": [
                    {
                        "id": "group/mix-plus",
                        "reasoningEffort": "low",
                        "contextWindow": 128000,
                        "maxTokens": 4096,
                    }
                ],
                "apiKey": "sk-test-12345678",
                "activate": True,
            },
        )
        assert save_resp.status_code == 200
        pid = save_resp.json()["provider"]["id"]

        configured = client.get(
            "/internal/runtime/active-model-config",
            headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
        )
        assert configured.status_code == 200
        assert configured.json() == {
            "configured": True,
            "providerId": pid,
            "provider": "magpie",
            "baseUrl": "https://provider.example.invalid/v1",
            "model": "group/mix-plus",
            "apiKey": "sk-test-12345678",
            "reasoningEffort": "low",
            "contextWindow": 128000,
            "maxTokens": 4096,
        }

        # Switching to another unconfigured custom profile reports configured=False
        second_resp = client.post(
            "/agent/v1/settings/providers",
            json={
                "name": "openrouter",
                "baseUrl": "https://openrouter.ai/api/v1",
                "activeModel": "openai/gpt-4o",
                "activate": True,
            },
        )
        assert second_resp.status_code == 200
        switched = client.get(
            "/internal/runtime/active-model-config",
            headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
        )
        assert switched.status_code == 200
        assert switched.json()["configured"] is False
        assert switched.json()["apiKey"] is None
        assert switched.json()["provider"] == "openrouter"
        assert switched.json()["model"] == "openai/gpt-4o"

        # Switch back, then clear key
        assert client.post(f"/agent/v1/settings/providers/{pid}/activate").status_code == 200
        clear_resp = client.post(
            "/agent/v1/settings/providers",
            json={
                "id": pid,
                "name": "magpie",
                "baseUrl": "https://provider.example.invalid/v1",
                "activeModel": "group/mix-plus",
                "clearKey": True,
                "activate": True,
            },
        )
        assert clear_resp.status_code == 200
        cleared = client.get(
            "/internal/runtime/active-model-config",
            headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
        )
        assert cleared.status_code == 200
        assert cleared.json()["configured"] is False
        assert cleared.json()["apiKey"] is None
