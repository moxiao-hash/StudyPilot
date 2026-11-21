"""Integration tests for business token API binding and session lifecycle (M2-Z2).

Ensures:
- X-StudyPilot-Business-Token header binds real owner on session creation
- Invalid business token rejects session with 401
- Session resume with another user's business token rejected with 403
- Session resume after server restart without token rejected with 401
- Session close unbinds token
- Logout clears all bindings
"""
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.integration.business_client import JavaBusinessClient, BusinessAuthError, ALLOWED_BUSINESS_TOOLS


@pytest.fixture
def mock_business_client():
    client = MagicMock(spec=JavaBusinessClient)
    def fake_identity(token):
        if token == "tok-alice":
            return {"ownerId": "principal-alice", "allowedTools": list(ALLOWED_BUSINESS_TOOLS)}
        if token == "tok-bob":
            return {"ownerId": "principal-bob", "allowedTools": list(ALLOWED_BUSINESS_TOOLS)}
        raise BusinessAuthError("Unauthorized token")
    client.identity.side_effect = fake_identity
    client.tools.return_value = [
        {"name": t, "description": f"desc {t}", "parameters": {}, "effect": "READ"}
        for t in ALLOWED_BUSINESS_TOOLS
    ]
    return client


@pytest.fixture
def test_app_and_client(tmp_path, mock_business_client):
    def fake_worker(sid):
        w = MagicMock()
        w.pid = 1234
        w.ready_info = {"driver": "mock", "plugin": "mock"}
        w.call.return_value = {"status": "ACCEPTED", "turn": None}
        w.is_alive.return_value = True
        return w

    app = create_app(
        state_dir=tmp_path / "state",
        worker_factory=fake_worker,
        business_client=mock_business_client,
    )
    client = TestClient(app)
    return app, client


def test_create_session_with_valid_business_token_binds_owner(test_app_and_client):
    app, client = test_app_and_client
    resp = client.post(
        "/agent/v1/sessions",
        headers={"X-StudyPilot-Business-Token": "tok-alice"},
        json={
            "mode": "offline-mock",
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    sid = data["session"]["sessionId"]

    # 验证内存绑定记录了正确的 real Java principal
    binding = app.state.business_binding.get(sid)
    assert binding is not None
    assert binding.owner_id == "principal-alice"
    assert binding.token == "tok-alice"


def test_create_session_with_invalid_business_token_rejects_401(test_app_and_client):
    _, client = test_app_and_client
    resp = client.post(
        "/agent/v1/sessions",
        headers={"X-StudyPilot-Business-Token": "tok-invalid"},
        json={
            "mode": "offline-mock",
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    assert resp.status_code == 401
    assert "Java 业务凭据无效" in resp.json()["error"]["message"] or "Java 业务身份核验失败" in resp.json()["error"]["message"]


def test_create_session_with_java_server_error_returns_502(test_app_and_client, mock_business_client):
    from app.integration.business_client import BusinessServerError
    mock_business_client.identity.side_effect = BusinessServerError("Java backend 500 error")
    _, client = test_app_and_client
    resp = client.post(
        "/agent/v1/sessions",
        headers={"X-StudyPilot-Business-Token": "tok-server-err"},
        json={
            "mode": "offline-mock",
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    assert resp.status_code == 502
    assert "Java 服务异常" in resp.json()["error"]["message"]



def test_resume_session_with_different_user_token_rejects_403(test_app_and_client):
    app, client = test_app_and_client
    # 1. Alice 创建会话
    resp = client.post(
        "/agent/v1/sessions",
        headers={"X-StudyPilot-Business-Token": "tok-alice"},
        json={
            "mode": "offline-mock",
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    sid = resp.json()["session"]["sessionId"]

    # 2. Bob 试图用自己的 token 恢复 Alice 的会话 -> 必须 403 拒绝
    resume_resp = client.post(
        f"/agent/v1/sessions/{sid}/resume",
        headers={"X-StudyPilot-Business-Token": "tok-bob"},
        json={
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    assert resume_resp.status_code == 403
    detail = resume_resp.json().get("detail") or resume_resp.json().get("error", {}).get("message", "")
    assert "业务身份与原会话不匹配" in detail


def test_resume_session_after_restart_without_token_rejects_401(test_app_and_client):
    app, client = test_app_and_client
    resp = client.post(
        "/agent/v1/sessions",
        headers={"X-StudyPilot-Business-Token": "tok-alice"},
        json={
            "mode": "offline-mock",
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    sid = resp.json()["session"]["sessionId"]

    # 模拟服务重启：清空纯内存绑定
    app.state.business_binding.clear_all()
    assert app.state.business_binding.get(sid) is None

    # 不带 token 的 resume 应当被拒绝，要求重新验证登录
    resume_resp = client.post(
        f"/agent/v1/sessions/{sid}/resume",
        json={
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    assert resume_resp.status_code == 401
    detail = resume_resp.json().get("detail") or resume_resp.json().get("error", {}).get("message", "")
    assert "业务登录凭据" in detail or "重新验证" in detail


def test_close_session_unbinds_token(test_app_and_client):
    app, client = test_app_and_client
    resp = client.post(
        "/agent/v1/sessions",
        headers={"X-StudyPilot-Business-Token": "tok-alice"},
        json={
            "mode": "offline-mock",
            "identity": {"issuer": "studypilot-java", "subjectRef": "dev-user"},
        },
    )
    sid = resp.json()["session"]["sessionId"]
    assert app.state.business_binding.get(sid) is not None

    close_resp = client.post(
        f"/agent/v1/sessions/{sid}/close",
        headers={"X-StudyPilot-Business-Token": "tok-alice"},
        json={},
    )
    assert close_resp.status_code == 200
    assert app.state.business_binding.get(sid) is None


def test_m4_decision_requires_a_preview_in_the_same_session_and_reads_after_lost_reply(tmp_path, mock_business_client):
    from app.integration.business_client import BusinessNetworkError

    action_id = 'a51aa714-4d74-4fc2-8c03-d387796c3123'
    preview = {
        'actionId': action_id, 'executionId': '04abc760-236d-4040-b04a-35892cec404d',
        'toolName': 'learning.task.update', 'status': 'WAITING_CONFIRMATION',
        'summary': 'Mark a fixture task complete', 'expiresAt': '2099-11-21T00:00:00Z',
        'arguments': {'taskId': 'fixture-task', 'expectedVersion': 1, 'status': 'COMPLETED'},
    }
    calls = []
    committed = False

    def java(method, path, token, body=None):
        nonlocal committed
        calls.append((method, path, token))
        if method == 'POST':
            assert token == 'tok-alice' and path.endswith('/confirm')
            committed = True
            raise BusinessNetworkError('Disconnected after Java committed')
        assert method == 'GET'
        return {**preview, 'status': 'SUCCEEDED' if committed else 'WAITING_CONFIRMATION'}

    mock_business_client.base_url = 'http://127.0.0.1:32481'
    mock_business_client._request.side_effect = java
    worker = MagicMock()
    worker.pid = 1234
    worker.ready_info = {'driver': 'mock', 'plugin': 'mock'}
    worker.call.return_value = {'status': 'ACCEPTED', 'turn': None}
    worker.is_alive.return_value = True
    app = create_app(state_dir=tmp_path / 'state', worker_factory=lambda _: worker,
                     business_client=mock_business_client, task_action_fixture=True)
    client = TestClient(app)
    alice = {'X-StudyPilot-Business-Token': 'tok-alice'}
    bob = {'X-StudyPilot-Business-Token': 'tok-bob'}

    def create_session():
        response = client.post('/agent/v1/sessions', headers=alice, json={
            'mode': 'offline-mock', 'identity': {'issuer': 'studypilot-java', 'subjectRef': 'dev-user'},
        })
        assert response.status_code == 200
        return response.json()['session']['sessionId']

    sid = create_session()
    other_sid = create_session()
    path = f'/agent/v1/sessions/{sid}/task-actions/{action_id}'
    assert client.post(path + '/confirm', headers=alice).status_code == 404
    app.state.manager.append_event(sid, 'm4-preview:' + action_id, 'PROGRESS',
                                   {'stage': 'task-action', 'action': preview})
    assert client.post(path + '/confirm', headers=bob).status_code == 403
    assert client.post(path.replace(sid, other_sid) + '/confirm', headers=alice).status_code == 404
    assert calls == []
    assert client.post(path + '/confirm', headers=alice).status_code == 502
    recovered = client.get(path, headers=alice)
    assert recovered.status_code == 200
    assert recovered.json()['status'] == 'SUCCEEDED'
    assert [call[0] for call in calls] == ['POST', 'GET']


def test_m4_fixture_rejects_protected_ports_and_untrusted_urls():
    from app.integration.task_actions import FixtureTaskActions

    for url in ['http://127.0.0.1:8081', 'http://127.0.0.1:8080', 'http://server.invalid:32000']:
        client = MagicMock(spec=JavaBusinessClient)
        client.base_url = url
        with pytest.raises(ValueError, match='dedicated loopback'):
            FixtureTaskActions(client)


def test_m4_recovery_matrix_preserves_result_error_expiry_and_heals_event_log(tmp_path, mock_business_client):
    from app.integration.task_actions import FixtureTaskActions

    mock_business_client.base_url = 'http://127.0.0.1:32481'
    worker = MagicMock()
    worker.pid = 1234
    worker.ready_info = {'driver': 'mock', 'plugin': 'mock'}
    worker.call.return_value = {'status': 'ACCEPTED', 'turn': None}
    worker.is_alive.return_value = True
    app = create_app(
        state_dir=tmp_path / 'state',
        worker_factory=lambda _: worker,
        business_client=mock_business_client,
        task_action_fixture=True,
    )
    client = TestClient(app)
    alice = {'X-StudyPilot-Business-Token': 'tok-alice'}
    sid = client.post('/agent/v1/sessions', headers=alice, json={
        'mode': 'offline-mock',
        'identity': {'issuer': 'studypilot-java', 'subjectRef': 'dev-user'},
    }).json()['session']['sessionId']

    # 1. Deterministic idempotency key on same preview retry + optional argument preservation
    captured_keys = []

    def preview_stub(method, path, token, body=None):
        captured_keys.append(body['idempotencyKey'])
        return {
            'actionId': '11111111-1111-4111-8111-111111111111',
            'executionId': '22222222-2222-4222-8222-222222222222',
            'toolName': 'learning.task.update',
            'status': 'WAITING_CONFIRMATION',
            'summary': '更新学习任务状态为 COMPLETED',
            'expiresAt': '2099-11-21T00:00:00Z',
            'arguments': {
                'taskId': 'task-1', 'expectedVersion': 1, 'status': 'COMPLETED',
                'actualMinutes': 25, 'reason': '完成实验',
            },
        }

    mock_business_client._request.side_effect = preview_stub
    helper = FixtureTaskActions(mock_business_client)
    first_preview = helper.preview('tok-alice', sid, 'turn-0001', {
        'taskId': 'task-1', 'expectedVersion': 1, 'status': 'COMPLETED',
        'actualMinutes': 25, 'reason': '完成实验',
    })
    second_preview = helper.preview('tok-alice', sid, 'turn-0001', {
        'taskId': 'task-1', 'expectedVersion': 1, 'status': 'COMPLETED',
        'actualMinutes': 25, 'reason': '完成实验',
    })
    assert first_preview['operationId'] == second_preview['operationId']
    assert captured_keys[0] == captured_keys[1]
    assert first_preview['arguments']['actualMinutes'] == 25
    assert first_preview['arguments']['reason'] == '完成实验'

    # 2. Full recovery matrix: WAITING_CONFIRMATION, SUCCEEDED (+result), FAILED (+error), REJECTED, EXPIRED
    scenarios = [
        ('11111111-1111-4111-8111-111111111111', {
            'status': 'WAITING_CONFIRMATION', 'expiresAt': '2099-11-21T00:00:00Z',
        }, 'WAITING_CONFIRMATION', False),
        ('22222222-2222-4222-8222-222222222222', {
            'status': 'SUCCEEDED', 'expiresAt': '2099-11-21T00:00:00Z',
            'result': {'id': 'task-1', 'status': 'COMPLETED', 'version': 2, 'title': 'M4 Task'},
        }, 'SUCCEEDED', True),
        ('33333333-3333-4333-8333-333333333333', {
            'status': 'FAILED', 'expiresAt': '2099-11-21T00:00:00Z',
            'error': '学习任务版本冲突：预期版本 1，当前版本 2',
        }, 'FAILED', True),
        ('44444444-4444-4444-8444-444444444444', {
            'status': 'REJECTED', 'expiresAt': '2099-11-21T00:00:00Z',
        }, 'REJECTED', True),
        ('55555555-5555-4555-8555-555555555555', {
            'status': 'WAITING_CONFIRMATION', 'expiresAt': '2020-01-01T00:00:00Z',
        }, 'EXPIRED', True),
    ]
    for aid, patch, expected_status, should_heal in scenarios:
        base_action = {
            'actionId': aid,
            'executionId': '99999999-9999-4999-8999-999999999999',
            'toolName': 'learning.task.update',
            'status': 'WAITING_CONFIRMATION',
            'summary': f'Action {aid[:4]}',
            'expiresAt': '2099-11-21T00:00:00Z',
            'arguments': {'taskId': 'task-1', 'expectedVersion': 1, 'status': 'COMPLETED'},
        }
        app.state.manager.append_event(sid, 'm4-preview:' + aid, 'PROGRESS', {
            'stage': 'task-action', 'action': base_action,
        })
        mock_business_client._request.side_effect = None
        mock_business_client._request.return_value = {**base_action, **patch}
        resp = client.get(f'/agent/v1/sessions/{sid}/task-actions/{aid}', headers=alice)
        assert resp.status_code == 200
        body = resp.json()
        assert body['status'] == expected_status
        if expected_status == 'SUCCEEDED':
            assert body['result']['version'] == 2
            assert body['result']['status'] == 'COMPLETED'
        if expected_status == 'FAILED':
            assert '版本冲突' in body['error']
        healed = [
            row for row in app.state.manager.read_events(sid, 1)
            if row.get('eventId') == f'm4-status:{aid}:{expected_status}'
        ]
        assert bool(healed) is should_heal
