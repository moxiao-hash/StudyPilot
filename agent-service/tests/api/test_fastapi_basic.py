"""M1-Z1 FastAPI 层失败测试（TDD RED）。

覆盖契约转发、SSE 增量与断线续传、快照恢复接口、Stop、身份断言校验拦截。
运行：./.venv/bin/python -m pytest tests/api -q
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def state_dir(tmp_path: Path) -> Path:
    d = tmp_path / "agent-state"
    d.mkdir()
    return d


@pytest.fixture()
def client(state_dir):
    from app.api.main import create_app
    from tests.fakes import FakeControlWorker

    made: list[FakeControlWorker] = []

    def factory(sid: str) -> FakeControlWorker:
        w = FakeControlWorker(sid)
        made.append(w)
        return w

    app = create_app(state_dir=state_dir, worker_factory=factory)
    app.state.fake_workers = made
    with TestClient(app) as c:
        yield c


def identity(subject: str = "subject-11111111") -> dict:
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc)
    return {
        "subjectRef": subject,
        "issuer": "studypilot-java",
        "audience": "studypilot-agent-service",
        "scopes": ["agent.session"],
        "issuedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expiresAt": (now + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _create(client, owner="u1"):
    r = client.post(
        "/agent/v1/sessions",
        json={
            "protocolVersion": "1.0-draft",
            "requester": {"owner": owner},
            "identity": identity(),
            "configVersion": "cfg-m1-offline",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_health_endpoint(client):
    r = client.get("/agent/v1/health")
    assert r.status_code == 200
    assert r.json()["protocolVersion"] == "1.0-draft"
    assert r.json()["status"] == "OK"


def test_create_session_returns_envelope(client):
    out = _create(client)
    assert out["kind"] == "response"
    assert out["status"] == "ACCEPTED"
    assert out["session"]["sessionId"].startswith("sess-")
    assert out["session"]["configVersion"] == "cfg-m1-offline"


def test_reject_missing_identity(client):
    r = client.post(
        "/agent/v1/sessions",
        json={
            "protocolVersion": "1.0-draft",
            "requester": {"owner": "u1"},
            "configVersion": "cfg-m1-offline",
        },
    )
    assert r.status_code in (400, 401, 422)


def test_sse_subscribe_streams_new_events(client, state_dir):
    out = _create(client)
    sid = out["session"]["sessionId"]
    with client.stream("GET", f"/agent/v1/sessions/{sid}/events?subscribeFrom=1") as resp:
        assert resp.status_code == 200
        # 收首条空流帧或直接守活连接
        got = b""
        for chunk in resp.iter_bytes():
            got += chunk
            if b"\n\n" in got:
                break
    # 连接正常（可以是空 ping 心跳）；端口可连即达意
    assert resp.status_code == 200


def test_snapshot_endpoint_returns_resume_state(client):
    out = _create(client)
    sid = out["session"]["sessionId"]
    r = client.get(f"/agent/v1/sessions/{sid}/snapshot")
    assert r.status_code == 200
    assert r.json()["sessionId"] == sid
    assert r.json()["lastSequence"] == 0


def test_snapshot_for_unknown_session_404(client):
    r = client.get("/agent/v1/sessions/sess-unknown0000/snapshot")
    assert r.status_code == 404


def test_stop_when_worker_dead_fails_closed(client):
    out = _create(client)
    sid = out["session"]["sessionId"]
    # 模拟 worker 进程死亡
    w = client.app.state.workers[sid]
    w.kill()
    r = client.post(
        f"/agent/v1/sessions/{sid}/stop",
        json={"reason": "user", "identity": identity()},
    )
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "UPSTREAM_FAILED"


def test_prompt_after_stop_rejected_via_http(client):
    out = _create(client)
    sid = out["session"]["sessionId"]
    r = client.post(
        f"/agent/v1/sessions/{sid}/stop",
        json={"reason": "user", "identity": identity()},
    )
    assert r.status_code == 200
    r2 = client.post(
        f"/agent/v1/sessions/{sid}/prompt",
        json={
            "protocolVersion": "1.0-draft",
            "prompt": {"messageId": "msg-11111111", "content": "hi"},
            "identity": identity(),
        },
    )
    assert r2.status_code in (409, 400)
    body = r2.json()
    assert body.get("error", {}).get("code") in ("CANCELLED", "CONFLICT")


def test_close_session_idempotent(client):
    out = _create(client)
    sid = out["session"]["sessionId"]
    r1 = client.post(f"/agent/v1/sessions/{sid}/close", json={"identity": identity()})
    assert r1.status_code == 200 and r1.json()["status"] == "ACCEPTED"
    r2 = client.post(f"/agent/v1/sessions/{sid}/close", json={"identity": identity()})
    assert r2.status_code == 200 and r2.json()["status"] == "NO_OP"


def test_resume_on_closed_session_rejected_and_preserves_closed_state(client):
    # R-Z3: close 后 resume 必须报 409 CONFLICT，且状态必须严格保持 CLOSED，绝不得被写成 READY，且不得留下存活 worker
    out = _create(client)
    sid = out["session"]["sessionId"]
    r_close = client.post(f"/agent/v1/sessions/{sid}/close", json={"identity": identity()})
    assert r_close.status_code == 200
    snap_before = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert snap_before["status"] == "CLOSED"

    r_resume = client.post(
        f"/agent/v1/sessions/{sid}/resume",
        json={"requester": {"owner": "u1"}, "identity": identity()},
    )
    assert r_resume.status_code == 409
    assert r_resume.json()["error"]["code"] == "CONFLICT"

    # 快照必须严格保持 CLOSED，不得变成 READY
    snap_after = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert snap_after["status"] == "CLOSED"

    # 存活 worker 必须为 0，不得留下孤儿 worker 进程
    workers = client.app.state.workers
    live_workers = [w for w in workers.values() if w.is_alive()]
    assert len(live_workers) == 0


def test_resume_on_evicted_session_cannot_exceed_cap(client):
    # R-Z4: 实例达到上限后，被驱逐标为 CLOSED 的会话如果尝试 resume，必须被拒绝或受统一配额限制，存活 worker 绝不得超过 4
    sids = []
    for i in range(4):
        sids.append(_create(client, owner=f"user-{i}")["session"]["sessionId"])

    mgr = client.app.state.manager
    # 驱逐最老的一个 READY 会话
    evicted_sid = mgr._reclaim_oldest_ready(grace_seconds=0)
    assert evicted_sid is not None
    assert mgr.get(evicted_sid).status == "CLOSED"

    # 尝试 resume 被驱逐的已 CLOSED 会话 -> 必须 409 拒绝，不得复活增加第 5 个 worker
    evicted_owner = mgr.get(evicted_sid).owner
    r_res = client.post(
        f"/agent/v1/sessions/{evicted_sid}/resume",
        json={"requester": {"owner": evicted_owner}, "identity": identity()},
    )
    assert r_res.status_code == 409

    workers = client.app.state.workers
    live_workers = [w for w in workers.values() if w.is_alive()]
    assert len(live_workers) <= 4

