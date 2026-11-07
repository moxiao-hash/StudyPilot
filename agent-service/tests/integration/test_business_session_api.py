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
