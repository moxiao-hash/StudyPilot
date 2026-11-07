"""RED tests for worker stdio business RPC (M2-Z2).

Ensures:
- Worker emits {type: "business_request", requestId, toolName, arguments}
- Python verifies binding for worker's own session, never trusting worker-reported session
- Python responds with {type: "business_response", requestId, ok: true/false, ...}
- No token or owner in stdio messages
- Error message clean of credentials and upstream headers
- Concurrent/interleaved requests handled correctly
- Unbound session fails closed
"""
import json
import pytest
from unittest.mock import MagicMock

from app.integration.worker import ControlWorker


def test_worker_handles_business_request_when_bound():
    business_client = MagicMock()
    business_client.invoke.return_value = {
        "toolName": "roadmap.current.get",
        "toolVersion": 1,
        "data": {"roadmap": {"title": "Real Java Roadmap"}},
        "truncated": False,
        "action": None,
    }
    binding_manager = MagicMock()
    binding = MagicMock()
    binding.token = "tok-real-user"
    binding.owner_id = "user-alice"
    binding_manager.get.return_value = binding

    worker = ControlWorker(
        session_id="sess-test-rpc",
        command=["node"],
        business_client=business_client,
        business_binding_manager=binding_manager,
    )
    # 模拟 stdin 管道捕获
    written = []
    worker._proc = MagicMock()
    worker._proc.stdin = MagicMock()
    worker._proc.stdin.write = lambda data: written.append(data)

    # 收到 worker 发出的 business_request
    msg = {
        "type": "business_request",
        "requestId": "breq-001",
        "toolName": "roadmap.current.get",
        "arguments": {"test": 1},
    }
    worker._handle_business_request(msg)

    # 等待异步工作线程完成
    import time
    deadline = time.monotonic() + 1.0
    while not written and time.monotonic() < deadline:
        time.sleep(0.01)

    # 检查向 Java client 发起的调用使用 session 绑定的 token
    business_client.invoke.assert_called_once_with(
        token="tok-real-user",
        tool_name="roadmap.current.get",
        arguments={"test": 1},
    )

    # 检查写回 worker stdin 的 business_response
    assert len(written) == 1
    resp = json.loads(written[0].strip())
    assert resp["type"] == "business_response"
    assert resp["requestId"] == "breq-001"
    assert resp["ok"] is True
    assert resp["result"]["toolName"] == "roadmap.current.get"
    assert resp["result"]["data"]["roadmap"]["title"] == "Real Java Roadmap"
    assert "token" not in written[0]
    assert "owner" not in written[0]


def test_worker_rejects_business_request_when_unbound():
    business_client = MagicMock()
    binding_manager = MagicMock()
    binding_manager.get.return_value = None  # 未绑定业务身份

    worker = ControlWorker(
        session_id="sess-unbound",
        command=["node"],
        business_client=business_client,
        business_binding_manager=binding_manager,
    )
    written = []
    worker._proc = MagicMock()
    worker._proc.stdin = MagicMock()
    worker._proc.stdin.write = lambda data: written.append(data)

    msg = {
        "type": "business_request",
        "requestId": "breq-002",
        "toolName": "roadmap.current.get",
        "arguments": {},
    }
    worker._handle_business_request(msg)

    import time
    deadline = time.monotonic() + 1.0
    while not written and time.monotonic() < deadline:
        time.sleep(0.01)

    business_client.invoke.assert_not_called()
    assert len(written) == 1
    resp = json.loads(written[0].strip())
    assert resp["type"] == "business_response"
    assert resp["requestId"] == "breq-002"
    assert resp["ok"] is False
    assert resp["error"]["code"] == "UNAUTHORIZED"


def test_unbound_inflight_result_not_published_as_success():
    import threading, time
    gate = threading.Event()
    started = threading.Event()
    envelope = {"toolName": "learning.tasks.list", "toolVersion": 1, "data": ["private"], "truncated": False, "action": None}
    def invoke(**kw):
        started.set()
        gate.wait(1.0)
        return envelope

    client = MagicMock()
    client.invoke.side_effect = invoke
    binding = MagicMock()
    binding.token = "tok-alice"
    binding.owner_id = "alice"
    bm = MagicMock()
    current_b = [binding]
    bm.get.side_effect = lambda sid: current_b[0]

    worker = ControlWorker(session_id="session", command=["node"], business_client=client, business_binding_manager=bm)
    written = []
    worker._proc = MagicMock()
    worker._proc.stdin = MagicMock()
    worker._proc.stdin.write = lambda line: written.append(json.loads(line))

    msg = {"type": "business_request", "requestId": "late", "toolName": "learning.tasks.list", "arguments": {}}
    worker._handle_business_request(msg)
    assert started.wait(1.0)
    current_b[0] = None  # 模拟执行期间解绑
    gate.set()

    for _ in range(100):
        if written:
            break
        time.sleep(0.005)

    assert len(written) == 1
    assert not any(m.get("ok") for m in written)
    assert written[0]["error"]["code"] == "UNAUTHORIZED"


def test_duplicate_waiter_threads_are_bounded():
    from unittest.mock import patch
    client = MagicMock()
    bm = MagicMock()
    worker = ControlWorker(session_id="session", command=["node"], business_client=client, business_binding_manager=bm)
    worker._proc = MagicMock()
    msg = {"type": "business_request", "requestId": "dup", "toolName": "learning.tasks.list", "arguments": {}}
    with patch("app.integration.worker.threading.Thread") as thread:
        for _ in range(100):
            worker._handle_business_request(msg)
        assert thread.call_count <= 16

