"""Local direct Harness access mode: no pairing/compare code, strict local checks retained."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.runtime.trial_budget import TrialBudgetManager
from tests.fakes import FakeControlWorker

ORIGIN = "http://localhost:5173"
HOST = "testserver"
OWNER = "test-owner"
KEY = "sk-fake-direct-test-0123456789"
STATIC_TOKEN = "fake-static-token-0123456789abcdef"


def create_app_for_mode(tmp_path, *, direct: bool, **extra_trial):
    budget = TrialBudgetManager(tmp_path / "budget.json", bootstrap=True)
    trial_cfg = {
        "enabled": True,
        "owner": OWNER,
        "allowed_origins": [ORIGIN],
        "allowed_hosts": [HOST],
        **extra_trial,
    }
    kwargs = {}
    if direct:
        kwargs["local_direct_enabled"] = True
    return create_app(
        state_dir=tmp_path / "state",
        worker_factory=FakeControlWorker,
        official_trial=trial_cfg,
        official_test_client_hosts=("testclient",),
        trial_budget_manager=budget,
        official_only=True,
        **kwargs,
    )


def test_direct_mode_allows_status_and_key_without_bearer(tmp_path):
    app = create_app_for_mode(tmp_path, direct=True)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        status = client.get("/agent/v1/settings/key")
        assert status.status_code == 200, status.text
        body = status.json()
        # 非敏感访问模式状态供前端识别
        assert body["accessMode"] == "local-direct"
        assert body["configured"] is False

        submitted = client.post("/agent/v1/settings/key", json={"key": KEY})
        assert submitted.status_code == 200, submitted.text
        assert client.get("/agent/v1/settings/key").json()["configured"] is True

        cleared = client.delete("/agent/v1/settings/key")
        assert cleared.status_code == 200, cleared.text
        assert client.get("/agent/v1/settings/key").json()["configured"] is False


def test_direct_mode_still_rejects_bad_origin_host_owner(tmp_path):
    app = create_app_for_mode(tmp_path, direct=True)
    with TestClient(app) as client:
        # 缺失 Origin 拒绝
        assert client.get("/agent/v1/settings/key", headers={"Host": HOST}).status_code == 403
        # 错误 Origin 拒绝
        assert client.get(
            "/agent/v1/settings/key", headers={"Origin": "http://evil.example", "Host": HOST}
        ).status_code == 403
        # 错误 Host 拒绝
        assert client.get(
            "/agent/v1/settings/key", headers={"Origin": ORIGIN, "Host": "evil.example"}
        ).status_code == 403
        # 跨 owner 拒绝（不因直连放开）
        assert client.post(
            "/agent/v1/settings/key",
            json={"key": KEY, "owner": "victim"},
            headers={"Origin": ORIGIN, "Host": HOST},
        ).status_code == 403


def test_direct_mode_session_and_sse_work_without_bearer(tmp_path):
    app = create_app_for_mode(tmp_path, direct=True)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        client.post("/agent/v1/settings/key", json={"key": KEY})
        created = client.post("/agent/v1/sessions", json={"mode": "deepseek-official"})
        assert created.status_code == 200, created.text
        sid = created.json()["session"]["sessionId"]
        # worker_factory 替身运行装配如实标记为 fake-wire
        assert created.json()["session"]["runtimeSource"]["transport"] in ("official", "fake-wire")

        # SSE 在无 Bearer 的直连模式下可用
        with client.stream("GET", f"/agent/v1/sessions/{sid}/events?subscribeFrom=0") as stream:
            assert stream.status_code == 200
            got = b""
            for chunk in stream.iter_bytes():
                got += chunk
                if b"\n\n" in got:
                    break
            assert b"connected" in got


def test_legacy_mode_requires_existing_authorization_without_bearer(tmp_path):
    """旧授权模式未放开：无 Bearer 仍 401，不能因为新增直连模式而变公开。"""
    app = create_app_for_mode(tmp_path, direct=False, access_token=STATIC_TOKEN)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        assert client.get("/agent/v1/settings/key").status_code == 401
        authorized = client.get(
            "/agent/v1/settings/key", headers={"Authorization": f"Bearer {STATIC_TOKEN}"}
        )
        assert authorized.status_code == 200, authorized.text
        assert authorized.json()["accessMode"] == "legacy-token"

        # 配对模式（未启用直连时）也不因本次改动自动批准
        assert client.post("/agent/v1/pairing/start", json={"publicKey": "x", "nonce": "y"}).status_code == 404
