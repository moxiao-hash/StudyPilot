"""Server assembly provenance, independent of UI mode and H01 model events."""
import json
import io
from types import SimpleNamespace
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.integration.worker import ControlWorker
from app.runtime.trial_budget import TrialBudgetManager
from tests.api.test_official_security import trial_config, TOKEN, ORIGIN, KEY
from tests.fakes import FakeControlWorker


@contextmanager
def service(tmp_path, *, factory=FakeControlWorker, integration=None, official_only=False):
    app = create_app(state_dir=tmp_path / "state", integration=integration,
                     worker_factory=factory, official_trial=trial_config(), official_only=official_only,
                     official_test_client_hosts=("testclient",),
                     trial_budget_manager=TrialBudgetManager(tmp_path / "budget.json", bootstrap=True))
    with TestClient(app, headers={"Origin": ORIGIN, "Authorization": f"Bearer {TOKEN}"}) as client:
        yield client


def create(client, **body):
    assert client.post('/agent/v1/settings/key', json={'key': KEY}).status_code == 200
    response = client.post('/agent/v1/sessions', json={'mode': 'deepseek-official', **body})
    assert response.status_code == 200, response.text
    return response.json()['session']


def test_official_only_rejects_default_mock_and_old_offline_session(tmp_path):
    with service(tmp_path) as client:
        response = client.post('/agent/v1/sessions', json={'identity': {'issuer': 'studypilot-java', 'subjectRef': 'dev'}})
        sid = response.json()['session']['sessionId']
    with service(tmp_path, official_only=True) as client:
        response = client.post('/agent/v1/sessions', json={'identity': {'issuer': 'studypilot-java', 'subjectRef': 'dev'}})
        assert response.status_code == 403
        assert not client.app.state.workers
        for operation in ('resume', 'prompt', 'stop', 'close'):
            assert client.post(f'/agent/v1/sessions/{sid}/{operation}', json={}).status_code == 403
        assert client.get(f'/agent/v1/sessions/{sid}/snapshot').status_code == 403


def test_worker_factory_is_engineering_even_with_key_and_forged_metadata(tmp_path):
    with service(tmp_path) as client:
        session = create(client, runtimeSource={'transport': 'official', 'status': 'request-confirmed'})
        source = session['runtimeSource']
        assert source == {'transport': 'fake-wire', 'provider': 'deepseek-official',
                          'model': 'deepseek-flash', 'protocol': 'chat-completions', 'endpoint': None,
                          'sessionId': session['sessionId'], 'configVersion': session['configVersion'],
                          'status': 'engineering-test', 'attempts': 0}
        sid = session['sessionId']
        client.app.state.manager.append_event(sid, 'fake-completion', 'TURN_FINISHED', {'endReason': 'COMPLETED'})
        assert client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['runtimeSource'] == source
        assert client.post(f'/agent/v1/sessions/{sid}/resume', json={}).json()['session']['runtimeSource'] == source
        settings = client.get('/agent/v1/settings/key').json()['runtimeSource']
        assert settings['sessionId'] is None and settings['configVersion'] is None
        assert settings['status'] == 'engineering-test'
        assert 'runtimeBinding' in client.app.state.manager.get(sid).extra


def test_settings_official_requires_actual_assembly_and_never_session_success(tmp_path):
    integration = {'runtime_root': str(tmp_path / 'rt'), 'harness_root': '/unused',
                   'plugin_worktree': '/unused', 'mock_requests': ''}
    with service(tmp_path, factory=None, integration=integration) as client:
        source = client.get('/agent/v1/settings/key').json()['runtimeSource']
        assert source['transport'] == 'official' and source['status'] == 'awaiting-key'
        assert source['endpoint'] == 'https://api.deepseek.com'
        assert client.post('/agent/v1/sessions', json={'mode': 'deepseek-official'}).status_code == 401
        assert client.post('/agent/v1/settings/key', json={'key': KEY}).json()['runtimeSource']['status'] == 'configured'
        assert client.delete('/agent/v1/settings/key').json()['runtimeSource']['status'] == 'awaiting-key'


def test_unconfigured_and_unsafe_endpoint_do_not_expose_credentials(tmp_path):
    with service(tmp_path, factory=None, integration={}) as client:
        assert client.get('/agent/v1/settings/key').json()['runtimeSource']['transport'] == 'unavailable'
    with service(tmp_path / 'other', factory=None, integration={'base_url': 'https://user:secret@evil.invalid/?key=secret'}) as client:
        response = client.get('/agent/v1/settings/key')
        assert 'secret' not in response.text
        assert response.json()['runtimeSource']['transport'] == 'unavailable'


def test_resume_rejects_changed_assembly_and_legacy_provenance(tmp_path):
    with service(tmp_path) as client:
        session = create(client)
        sid = session['sessionId']
    integration = {'runtime_root': str(tmp_path / 'rt'), 'harness_root': '/unused',
                   'plugin_worktree': '/unused', 'mock_requests': '/unused'}
    with service(tmp_path, factory=None, integration=integration) as client:
        client.post('/agent/v1/settings/key', json={'key': KEY})
        rejected = client.post(f'/agent/v1/sessions/{sid}/resume', json={})
        assert rejected.status_code == 409
        assert 'runtime' in rejected.text.lower()
        assert client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['runtimeSource']['transport'] == 'fake-wire'
        rec = client.app.state.manager.get(sid)
        rec.extra.pop('runtimeBinding')
        rec.extra['runtimeSource'] = {'transport': 'official', 'status': 'request-confirmed'}
        client.app.state.manager._write_state(rec)
        assert client.post(f'/agent/v1/sessions/{sid}/resume', json={}).status_code == 409
        source = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['runtimeSource']
        assert source['transport'] == 'unavailable' and source['status'] == 'request-failed'


def test_offline_native_binding_is_mock_without_network_or_key(tmp_path, monkeypatch):
    monkeypatch.setattr(ControlWorker, 'start', lambda self: {})
    monkeypatch.setattr(ControlWorker, 'call', lambda *args, **kwargs: {})
    monkeypatch.setattr(ControlWorker, 'is_alive', lambda self: False)
    monkeypatch.setattr('app.api.main.build_worker_command', lambda **kwargs: (['unused'], {}))
    integration = {'runtime_root': str(tmp_path / 'rt'), 'harness_root': '/unused',
                   'plugin_worktree': '/unused', 'mock_requests': '/unused'}
    with service(tmp_path, factory=None, integration=integration) as client:
        response = client.post('/agent/v1/sessions', json={'identity': {'issuer': 'studypilot-java', 'subjectRef': 'dev'}})
        assert response.status_code == 200
        assert response.json()['session']['runtimeSource']['transport'] == 'offline-mock'
        assert response.json()['session']['runtimeSource']['status'] == 'mock'


@pytest.mark.parametrize('http_status', [200, 401, 429])
def test_official_request_evidence_requires_bound_attempt_response_and_settlement(tmp_path, monkeypatch, http_status):
    """Simulates guard RPC only; no official network or real credentials."""
    monkeypatch.setattr(ControlWorker, 'start', lambda self: {})
    monkeypatch.setattr(ControlWorker, 'call', lambda *args, **kwargs: {})
    monkeypatch.setattr(ControlWorker, 'is_alive', lambda self: False)
    monkeypatch.setattr('app.api.main.build_worker_command', lambda **kwargs: (['unused'], {}))
    integration = {'runtime_root': str(tmp_path / 'rt'), 'harness_root': '/unused',
                   'plugin_worktree': '/unused', 'mock_requests': ''}
    with service(tmp_path, factory=None, integration=integration) as client:
        session = create(client)
        sid = session['sessionId']
        worker = client.app.state.workers[sid]
        worker._proc = SimpleNamespace(stdin=io.StringIO(), pid=123, poll=lambda: 0, wait=lambda timeout=None: 0)
        root = f'/agent/v1/sessions/{sid}/snapshot'
        assert session['runtimeSource']['status'] == 'configured'

        def rpc(action, reservation, **payload):
            worker._handle_request({'action': action, 'reservationId': reservation, **payload})
            return json.loads(worker._proc.stdin.getvalue().splitlines()[-1])

        assert not rpc('complete', 'forged')['ok']
        assert client.get(root).json()['runtimeSource']['status'] == 'configured'
        worker._handle_budget({'action': 'reserve'})
        reservation = json.loads(worker._proc.stdin.getvalue().splitlines()[-1])['result']['reservationId']
        assert not rpc('complete', reservation)['ok']
        assert rpc('attempt', reservation)['ok']
        assert not rpc('attempt', reservation)['ok']
        assert rpc('response', reservation, httpStatus=http_status)['ok']
        assert not rpc('complete', reservation)['ok']
        if http_status == 200:
            worker._handle_budget({'action': 'settle', 'reservationId': reservation,
                                  'usage': {'prompt_tokens': 80, 'completion_tokens': 25}})
            assert rpc('complete', reservation)['ok']
            assert not rpc('failed', reservation)['ok']
        else:
            assert rpc('failed', reservation)['ok']
            assert not rpc('complete', reservation)['ok']
        source = client.get(root).json()['runtimeSource']
        assert source['transport'] == 'official'
        assert source['status'] == ('request-confirmed' if http_status == 200 else 'request-failed')
        assert source['lastHttpStatus'] == http_status and source['attempts'] == 1
        assert client.get('/agent/v1/settings/key').json()['runtimeSource']['status'] == 'configured'
        if http_status == 200:
            assert client.post(f'/agent/v1/sessions/{sid}/resume', json={}).json()['session']['runtimeSource'] == source
            client.delete('/agent/v1/settings/key')
            assert client.get(root).json()['runtimeSource']['status'] == 'awaiting-key'
            client.post('/agent/v1/settings/key', json={'key': KEY})
            assert client.get(root).json()['runtimeSource']['status'] == 'request-failed'


def test_custom_provider_flows_model_and_max_tokens_to_create_and_resume(tmp_path):
    with service(tmp_path) as client:
        save_resp = client.post('/agent/v1/settings/providers', json={
            'name': 'magpie',
            'baseUrl': 'https://provider.example.invalid/v1',
            'activeModel': 'group/mix-plus',
            'models': [{
                'id': 'group/mix-plus',
                'reasoningEffort': 'low',
                'contextWindow': 128000,
                'maxTokens': 4096,
            }],
            'apiKey': KEY,
            'activate': True,
        })
        assert save_resp.status_code == 200, save_resp.text

        key_status = client.get('/agent/v1/settings/key').json()
        assert key_status['model'] == 'group/mix-plus'
        assert key_status['runtimeSource']['model'] == 'group/mix-plus'

        created = client.post('/agent/v1/sessions', json={'mode': 'deepseek-official'})
        assert created.status_code == 200, created.text
        sess = created.json()['session']
        sid = sess['sessionId']
        assert sess['runtimeSource']['model'] == 'group/mix-plus'

        worker = client.app.state.workers[sid]
        create_ops = [params for op, params in worker.calls if op == 'create']
        assert len(create_ops) == 1
        assert create_ops[0]['model'] == 'group/mix-plus'
        assert create_ops[0]['maxTokens'] == 4096

        # Force resume path so resume op parameters are verified as well
        worker.kill()
        resumed = client.post(f'/agent/v1/sessions/{sid}/resume', json={})
        assert resumed.status_code == 200, resumed.text
        new_worker = client.app.state.workers[sid]
        resume_ops = [params for op, params in new_worker.calls if op == 'resume']
        assert len(resume_ops) == 1
        assert resume_ops[0]['model'] == 'group/mix-plus'
        assert resume_ops[0]['maxTokens'] == 4096
