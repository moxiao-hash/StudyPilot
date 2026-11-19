"""ControlWorker 协议层失败测试（R-Z1 RED，不依赖真实 dsh）。

用可编程假 worker 进程验证 NDJSON 协议：ready 超时、requestId 路由、
事件分发、进程死亡检测、死进程调用失败关闭。
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from app.integration.worker import ControlWorker
from app.runtime.errors import UpstreamFailed

FAKE_WORKER = r"""
import json, sys, time

mode = sys.argv[1]

def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

if mode == "ready-ok":
    emit({"type": "ready", "harness": {"commit": "fake-harness"}, "plugin": "fake-plugin"})
    for line in sys.stdin:
        req = json.loads(line)
        if req.get("type") != "op":
            continue
        op = req["op"]
        if op == "echo":
            emit({"type": "response", "requestId": req["requestId"], "ok": True,
                  "result": {"status": "ACCEPTED", "echo": req["params"]}})
        elif op == "emit-event":
            emit({"type": "event", "sessionId": req["params"]["sessionId"],
                  "event": {"eventId": "evt-fake0001", "sequence": 1, "type": "PROGRESS",
                            "payload": {"description": "from-worker"}}})
            emit({"type": "response", "requestId": req["requestId"], "ok": True, "result": {"status": "ACCEPTED"}})
        elif op == "fail":
            emit({"type": "response", "requestId": req["requestId"], "ok": False,
                  "error": {"code": req["params"]["code"], "message": "injected failure"}})
        elif op == "hang":
            time.sleep(30)
        elif op == "shutdown":
            emit({"type": "response", "requestId": req["requestId"], "ok": True, "result": {"status": "ACCEPTED"}})
            break
    sys.exit(0)

if mode == "never-ready":
    time.sleep(30)
    sys.exit(1)

if mode == "crash-after-ready":
    emit({"type": "ready", "harness": {"commit": "fake-harness"}, "plugin": "fake-plugin"})
    sys.exit(9)
"""


def write_fake_worker(tmp_path: Path) -> str:
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER)
    return str(script)


def make_worker(tmp_path: Path, mode: str, **kwargs) -> ControlWorker:
    return ControlWorker(
        session_id="sess-faketest0001",
        command=[sys.executable, write_fake_worker(tmp_path), mode],
        runtime_root=tmp_path / "rt",
        op_timeout_seconds=5.0,
        ready_timeout_seconds=5.0,
        **kwargs,
    )


def test_ready_and_request_routing(tmp_path):
    events: list[dict] = []
    w = make_worker(tmp_path, "ready-ok", on_event=events.append)
    try:
        w.start()
        out = w.call("echo", {"hello": "world"})
        assert out["status"] == "ACCEPTED"
        assert out["echo"]["hello"] == "world"
    finally:
        w.shutdown()


def test_event_callback_receives_worker_events(tmp_path):
    events: list[dict] = []
    w = make_worker(tmp_path, "ready-ok", on_event=lambda sid, e: events.append(e))
    try:
        w.start()
        w.call("emit-event", {"sessionId": "sess-faketest0001"})
        deadline = time.time() + 5
        while not events and time.time() < deadline:
            time.sleep(0.05)
        assert events and events[0]["eventId"] == "evt-fake0001"
    finally:
        w.shutdown()


def test_error_response_raises_upstream_failed(tmp_path):
    w = make_worker(tmp_path, "ready-ok")
    try:
        w.start()
        with pytest.raises(UpstreamFailed, match="INJECTED"):
            w.call("fail", {"code": "INJECTED_CODE"})
    finally:
        w.shutdown()


def test_ready_timeout_fails_observably(tmp_path):
    w = make_worker(tmp_path, "never-ready")
    with pytest.raises(UpstreamFailed, match="ready"):
        w.start()
    assert not w.is_alive()


def test_worker_crash_is_detected(tmp_path):
    w = make_worker(tmp_path, "crash-after-ready")
    w.start()
    deadline = time.time() + 5
    while w.is_alive() and time.time() < deadline:
        time.sleep(0.05)
    assert not w.is_alive()
    with pytest.raises(UpstreamFailed):
        w.call("echo", {})


def test_call_timeout_fails(tmp_path):
    w = make_worker(tmp_path, "ready-ok")
    try:
        w.start()
        with pytest.raises(UpstreamFailed, match="timeout"):
            w.call("hang", {}, timeout_seconds=1.0)
    finally:
        w.shutdown()


def test_worker_environment_is_scrubbed_and_does_not_leak_ambient_env(tmp_path, monkeypatch):
    from app.integration.worker import build_worker_command

    monkeypatch.setenv("LEAKED_SECRET_KEY", "super-secret-value-123")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-leaked-openai-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret-key-456")

    _, env = build_worker_command(
        session_id="sess-envtest0001",
        runtime_root=tmp_path / "rt",
        harness_root="/Users/moxiao/Desktop/Deepseek Harness",
        plugin_worktree=__import__('os').environ.get('STUDYPILOT_PLUGIN_WORKTREE', '/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger'),
        mock_requests=str(tmp_path / "req.jsonl"),
        api_key="sk-dev-ephemeral-key-999",
    )

    assert "LEAKED_SECRET_KEY" not in env
    assert "OPENAI_API_KEY" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert env["STUDYPILOT_DEEPSEEK_KEY"] == "sk-dev-ephemeral-key-999"
    assert env["DSH_TELEMETRY_DISABLED"] == "1"

