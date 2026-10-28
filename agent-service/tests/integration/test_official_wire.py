"""Offline actual original Harness/native adapter probes; never use a real key/endpoint."""
from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.runtime.trial_budget import TrialBudgetManager
from tests.integration.fake_wire_server import FakeWireServer

HARNESS_ROOT = "/Users/moxiao/Desktop/Deepseek Harness"
PLUGIN_WORKTREE = "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek"
OWNER = "dev-owner"
TOKEN = "fake-local-control-token-32bytes-plus"
HEADERS = {"Origin": "http://localhost:5173", "Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def fake_wire():
    server = FakeWireServer(port=0).start()
    yield server
    server.shutdown()


@pytest.fixture()
def client(tmp_path, fake_wire):
    from app.api.main import create_app

    rt = tmp_path / "runtime"
    budget = TrialBudgetManager(tmp_path / "trial" / "budget.json", bootstrap=True)
    app = create_app(
        state_dir=tmp_path / "state",
        integration={"runtime_root": str(rt), "harness_root": HARNESS_ROOT,
                     "plugin_worktree": PLUGIN_WORKTREE, "mock_requests": str(rt / "mock.jsonl"),
                     "base_url": fake_wire.base_url},
        official_trial={"enabled": True, "owner": OWNER, "access_token": TOKEN,
                        "allowed_origins": ["http://localhost:5173"], "allowed_hosts": ["testserver"]},
        official_test_client_hosts=("testclient",), trial_budget_manager=budget,
    )
    app.state.evidence_dir = tmp_path
    with TestClient(app, headers=HEADERS) as c:
        yield c
        state = budget.get_state()
        records = json.loads(budget.file_path.read_text())
        (tmp_path / "wire-summary.json").write_text(json.dumps({
            "actualHttpRequests": len(fake_wire.requests), "ledgerDispatches": state.dispatches,
            "nativeSessionDispatches": sum(e['sessionId'] in app.state.workers for group in (records['active_reservations'], records['settlements']) for e in group.values()),
            "spentCny": str(state.spent_cny), "reservedCny": str(state.reserved_cny),
            "requests": [{"path": r["path"], "model": r["body"].get("model"),
                          "maxTokens": r["body"].get("max_tokens"),
                          "bodyBytes": len(json.dumps(r["body"], ensure_ascii=False).encode())}
                         for r in fake_wire.requests],
        }, indent=2))


def create(client):
    key = client.post("/agent/v1/settings/key", json={"key": "sk-test-valid-key-12345678901234"})
    assert key.status_code == 200, key.text
    response = client.post("/agent/v1/sessions", json={"mode": "deepseek-official"})
    assert response.status_code == 200, response.text
    return response.json()["session"]["sessionId"]


def prompt(client, sid, mid, text):
    response = client.post(f"/agent/v1/sessions/{sid}/prompt", json={"prompt": {"messageId": mid, "content": text}})
    assert response.status_code == 200, response.text


def events(client, sid):
    response = client.get(f"/agent/v1/sessions/{sid}/events/range?frm=1")
    assert response.status_code == 200, response.text
    return response.json()["events"]


def wait_turn(client, sid, count=1):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        turns = [e for e in events(client, sid) if e["type"] == "TURN_FINISHED"]
        if len(turns) >= count:
            return turns[-1]
        time.sleep(0.05)
    pytest.fail("native adapter turn did not finish")


def test_missing_key_fails_closed(client):
    response = client.post("/agent/v1/sessions", json={"mode": "deepseek-official"})
    assert response.status_code == 401


def test_actual_http_count_tool_loop_multiturn_stop_resume(client, fake_wire):
    sid = create(client)
    prompt(client, sid, "wire-msg-1", "我现在进度怎样？")
    assert wait_turn(client, sid)["payload"]["endReason"] == "COMPLETED"
    assert len(fake_wire.requests) == 2
    state = client.app.state.budget_manager.get_state()
    assert state.dispatches == len(fake_wire.requests)
    assert state.reserved_cny == 0
    # 80 input +25 output, then (190 miss+50 hit)+48 output, exact CNY pricing.
    assert state.spent_cny == Decimal("0.001149")
    assert all(r["body"]["model"] == "deepseek-flash" and r["body"]["max_tokens"] <= 2048 for r in fake_wire.requests)
    assert any(e["type"] == "CALL_STARTED" for e in events(client, sid))
    prompt(client, sid, "wire-msg-2", "今天只有三十分钟呢？")
    assert wait_turn(client, sid, 2)["payload"]["endReason"] == "COMPLETED"
    assert client.app.state.budget_manager.get_state().dispatches == len(fake_wire.requests) == 3
    prompt(client, sid, "wire-stop", "取消演示")
    deadline = time.monotonic() + 10
    while len(fake_wire.requests) < 4 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert client.post(f"/agent/v1/sessions/{sid}/stop", json={}).status_code == 200
    assert wait_turn(client, sid, 3)["payload"]["endReason"] == "CANCELLED"
    assert client.app.state.budget_manager.get_state().reserved_cny == Decimal(".25")
    # The fixture's cancel branch sleeps five seconds; subsequent request waits for this local server.
    prompt(client, sid, "wire-after-stop", "继续合成问答")
    assert wait_turn(client, sid, 4)["payload"]["endReason"] == "COMPLETED"
    worker = client.app.state.workers[sid]
    old_pid = worker.pid
    worker.kill()
    response = client.post(f"/agent/v1/sessions/{sid}/resume", json={})
    assert response.status_code == 200, response.text
    assert client.app.state.workers[sid].pid != old_pid
    before = len(fake_wire.requests)
    prompt(client, sid, "wire-after-stop", "继续合成问答")
    assert len(fake_wire.requests) == before
    prompt(client, sid, "wire-after-resume", "恢复后的新一轮")
    assert wait_turn(client, sid, 5)["payload"]["endReason"] == "COMPLETED"
    assert client.app.state.budget_manager.get_state().dispatches == len(fake_wire.requests) == 6
    for path in client.app.state.evidence_dir.rglob('*'):
        if path.is_file() and path.suffix in ('.json', '.jsonl', '.yml', '.log'):
            assert b'sk-test-valid-key-12345678901234' not in path.read_bytes(), str(path)


@pytest.mark.parametrize("status", [401, 429, 500, 302])
def test_native_errors_no_retry_and_unknown_usage_retained(client, fake_wire, status):
    fake_wire.handler_fn = lambda *_: (status, {"Content-Type": "application/json", "Location": "http://127.0.0.1:1/never"}, [json.dumps({"error": {"message": "offline injected failure"}})])
    sid = create(client)
    prompt(client, sid, "wire-error", "离线错误探针")
    terminal = wait_turn(client, sid)
    assert terminal["payload"]["endReason"] != "COMPLETED"
    assert len(fake_wire.requests) == client.app.state.budget_manager.get_state().dispatches == 1
    assert client.app.state.budget_manager.get_state().reserved_cny == Decimal(".25")
    assert client.app.state.budget_manager.get_state().spent_cny == 0


def test_unknown_wire_usage_retains_reservation(client, fake_wire):
    chunk = {"choices": [{"index": 0, "delta": {"content": "合成文本"}, "finish_reason": "stop"}]}
    fake_wire.handler_fn = lambda *_: (200, {"Content-Type": "text/event-stream"}, [f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"])
    sid = create(client)
    prompt(client, sid, "unknown-usage", "无用量探针")
    assert wait_turn(client, sid)["payload"]["endReason"] == "COMPLETED"
    state = client.app.state.budget_manager.get_state()
    assert state.dispatches == len(fake_wire.requests) == 1
    assert state.reserved_cny == Decimal(".25")
    assert state.spent_cny == 0


def test_two_native_workers_compete_for_last_network_slot(client, fake_wire):
    from concurrent.futures import ThreadPoolExecutor

    first = create(client)
    # Creating another session must not replace the key and kill the first worker.
    second_response = client.post('/agent/v1/sessions', json={'mode': 'deepseek-official'})
    assert second_response.status_code == 200
    second = second_response.json()['session']['sessionId']
    budget = client.app.state.budget_manager
    occupied = budget.reserve(Decimal('4.75'), 'preexisting-conservative-occupancy')
    before = budget.get_state().dispatches
    chunk = {'choices': [{'index': 0, 'delta': {'content': '合成文本'}, 'finish_reason': 'stop'}]}
    fake_wire.handler_fn = lambda *_: (200, {'Content-Type': 'text/event-stream'}, [f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n'])
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(prompt, client, sid, 'last-slot-message', '最后槽位探针') for sid in (first, second)]
        for future in futures:
            future.result()
    terminals = [wait_turn(client, sid) for sid in (first, second)]
    assert sum(t['payload']['endReason'] == 'COMPLETED' for t in terminals) == 1
    assert len(fake_wire.requests) == budget.get_state().dispatches - before == 1
    assert budget.get_state().reserved_cny == Decimal('5')
    assert occupied in json.loads(budget.file_path.read_text())['active_reservations']


def test_exhaustion_and_oversize_block_before_actual_http(client, fake_wire):
    sid = create(client)
    prompt(client, sid, "too-large-message", "合" * 18000)
    assert wait_turn(client, sid)["payload"]["endReason"] != "COMPLETED"
    assert len(fake_wire.requests) == client.app.state.budget_manager.get_state().dispatches == 0
    budget = client.app.state.budget_manager
    reservation = budget.reserve(Decimal("5"), "drain")
    budget.settle(reservation, Decimal("5"))
    response = client.post(f"/agent/v1/sessions/{sid}/prompt", json={"prompt": {"messageId": "exhausted", "content": "test"}})
    if response.status_code == 200:
        assert wait_turn(client, sid, 2)["payload"]["endReason"] != "COMPLETED"
    else:
        assert response.status_code == 409
    assert len(fake_wire.requests) == 0
