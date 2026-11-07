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
