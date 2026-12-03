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


def test_business_sessions_use_tenant_models_and_recycle_by_role(tmp_path, monkeypatch):
    from app.api import main
    from tests.fakes import FakeControlWorker

    configs = {
        'alice': ('USER', 'personal'),
        'bob': ('GLOBAL_DEFAULT', 'default'),
    }

    class BusinessClient:
        def identity(self, token):
            return {'ownerId': token}

        def current_user(self, token):
            return {'id': token, 'role': 'ADMIN' if token == 'admin' else 'USER'}

        def tools(self, token):
            return []

        def resolve_ai_model_config(self, owner_id, *, internal_token):
            assert internal_token == 'internal-test'
            if owner_id not in configs:
                return {"configured": False, "source": "NONE"}
            source, model = configs[owner_id]
            return {
                "configured": True,
                "source": source,
                "provider": "Example",
                "baseUrl": "https://models.example/v1",
                "model": model,
                "apiKey": f"synthetic-{model}",
                "maxTokens": 1024,
            }

    commands = []

    def build_command(**kwargs):
        commands.append(kwargs)
        return [], {}

    class Worker(FakeControlWorker):
        def __init__(self, *, session_id, **kwargs):
            super().__init__(session_id)

    monkeypatch.setattr(main, 'build_worker_command', build_command)
    monkeypatch.setattr(main, 'ControlWorker', Worker)
    app = create_app(
        state_dir=tmp_path / 'state',
        integration={key: str(tmp_path) for key in ('runtime_root', 'harness_root', 'plugin_worktree', 'mock_requests')},
        official_trial={'enabled': True, 'owner': 'server-owner',
                        'allowed_origins': ('http://127.0.0.1:8101',), 'allowed_hosts': ('testserver',)},
        official_test_client_hosts=('testclient',),
        official_only=True,
        local_direct_enabled=True,
        business_client=BusinessClient(),
        require_business_auth=True,
        internal_service_token='internal-test',
        trial_budget_manager=TrialBudgetManager(tmp_path / 'ledger.json', bootstrap=True),
    )
    headers = {owner: {'X-StudyPilot-Business-Token': owner} for owner in ('alice', 'bob', 'admin')}
    with TestClient(app, headers={'Origin': 'http://127.0.0.1:8101'}) as client:
        settings = client.get('/agent/v1/settings/key', headers=headers['bob']).json()
        assert (settings['configured'], settings['source'], settings['providerName'], settings['model']) == (
            True, 'GLOBAL_DEFAULT', 'Example', 'default',
        )
        assert settings['runtimeSource']['endpoint'] is None
        assert 'synthetic-default' not in str(settings)
        assert client.get('/agent/v1/settings/key', headers=headers['alice']).json()['source'] == 'USER'
        empty = client.get('/agent/v1/settings/key', headers=headers['admin']).json()
        assert (empty['configured'], empty['source']) == (False, 'NONE')
        assert client.post('/agent/v1/sessions', json={'mode': 'deepseek-official'}, headers=headers['admin']).status_code == 401
        created = []
        for owner in ('alice', 'bob'):
            response = client.post('/agent/v1/sessions', json={'mode': 'deepseek-official'}, headers=headers[owner])
            assert response.status_code == 200, response.text
            created.append(response.json()['session']['sessionId'])
        alice, bob = created
        assert [command['api_key'] for command in commands] == ['synthetic-personal', 'synthetic-default']
        assert [command['provider_config']['model'] for command in commands] == ['personal', 'default']
        listing = client.get('/agent/v1/sessions', headers=headers['alice']).json()
        assert [session['sessionId'] for session in listing['sessions']] == [alice]
        assert client.get('/agent/v1/sessions').status_code == 401
        assert client.post(f'/agent/v1/sessions/{alice}/resume', headers=headers['bob'], json={}).status_code == 403
        assert client.get(f'/agent/v1/sessions/{alice}/attachments/file', headers=headers['bob']).status_code == 403
        assert client.post('/agent/v1/settings/recycle').status_code == 401
        assert client.post('/agent/v1/settings/recycle', headers=headers['admin']).json()['recycled'] == 0
        assert client.post('/agent/v1/settings/recycle', json={'all': True}, headers=headers['alice']).json()['recycled'] == 1
        assert set(app.state.workers) == {bob}
        configs['alice'] = ('GLOBAL_DEFAULT', 'updated')
        resumed = client.post(f'/agent/v1/sessions/{alice}/resume', headers=headers['alice'], json={})
        assert resumed.status_code == 200, resumed.text
        assert commands[-1]['provider_config']['model'] == 'updated'
        bridge = client.get('/internal/runtime/active-model-config', params={'ownerId': 'alice'},
                            headers={'X-Internal-Service-Token': 'internal-test'})
        assert bridge.json()['model'] == 'updated'
        assert bridge.json()['source'] == 'GLOBAL_DEFAULT'
        assert client.post('/agent/v1/settings/recycle', headers=headers['admin'], json={'all': True}).json()['recycled'] == 2
        assert not app.state.workers
