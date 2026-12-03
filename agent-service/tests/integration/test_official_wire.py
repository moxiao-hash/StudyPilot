"""Offline actual original Harness/native adapter probes; never use a real key/endpoint."""
from __future__ import annotations

import json
import os
import time
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.runtime.trial_budget import TrialBudgetManager
from tests.integration.fake_wire_server import FakeWireServer

HARNESS_ROOT = "/Users/moxiao/Desktop/Deepseek Harness"
PLUGIN_WORKTREE = os.environ.get("STUDYPILOT_PLUGIN_WORKTREE", "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger")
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
        try:
            yield c
        finally:
            state = budget.get_state()
            records = json.loads(budget.file_path.read_text())
            native_sessions = {path.name for path in rt.iterdir() if path.is_dir()} if rt.exists() else set()
            (tmp_path / "wire-summary.json").write_text(json.dumps({
                "actualHttpRequests": len(fake_wire.requests), "ledgerDispatches": state.dispatches,
                "nativeSessionDispatches": sum(e['sessionId'] in native_sessions for group in (records['active_reservations'], records['settlements']) for e in group.values()),
                "spentCny": str(state.spent_cny), "reservedCny": str(state.reserved_cny),
                "pricingBasis": "local conservative ledger, not official billed cost",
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
    initial_source = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['runtimeSource']
    assert initial_source['transport'] == 'fake-wire'
    assert initial_source['status'] == 'engineering-test'
    assert initial_source['endpoint'] == fake_wire.base_url
    prompt(client, sid, "wire-msg-1", "我现在进度怎样？")
    assert wait_turn(client, sid)["payload"]["endReason"] == "COMPLETED"
    assert len(fake_wire.requests) == 2
    system = '\n'.join(m['content'] for m in fake_wire.requests[0]['body']['messages'] if m['role'] == 'system')
    assert '一般知识问题直接用模型知识回答' in system
    assert '是否调用工具由你按问题意图自主判断' in system
    assert 'transport=fake-wire' in system and 'provider=deepseek-official' in system and 'model=deepseek-flash' in system
    assert '不是真实模型响应' in system
    assert '只使用四个只读工具返回的合成事实与会话历史' not in system
    source = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['runtimeSource']
    assert source['transport'] == 'fake-wire' and source['status'] == 'engineering-test'
    assert source['attempts'] == 2 and source['lastHttpStatus'] == 200
    assert client.get('/agent/v1/settings/key').json()['runtimeSource']['attempts'] == 0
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


def test_official_client_reauthorization_and_worker_resume_do_not_replay(client, fake_wire, monkeypatch):
    manager = client.app.state.manager
    create_spy = Mock(wraps=manager.create)
    monkeypatch.setattr(manager, "create", create_spy)
    sid = create(client)
    prompt(client, sid, "wire-refresh-1", "我现在进度怎样？")
    first_turn = wait_turn(client, sid)
    assert first_turn["payload"]["endReason"] == "COMPLETED"
    assert len(fake_wire.requests) == 2
    budget = client.app.state.budget_manager
    assert budget.get_state().dispatches == 2
    history = events(client, sid)
    tools = [e for e in history if e["type"] in ("CALL_STARTED", "CALL_FINISHED")]
    assert any(e["type"] == "CALL_STARTED" for e in tools)
    assert any(e["type"] == "CALL_FINISHED" for e in tools)
    assert any(e["type"] == "ASSISTANT_MESSAGE" and e["payload"].get("content") for e in history)
    snapshot = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    worker = client.app.state.workers[sid]
    old_pid = worker.pid
    assert snapshot["sessionId"] == sid
    assert snapshot["workerPid"] == old_pid
    session_dirs = set(manager.state_dir.iterdir())

    # A fresh HTTP client loses only its local control token. Do not re-enter the
    # app lifespan: the original server, in-memory API key and worker stay alive.
    with closing(TestClient(client.app, headers={"Origin": HEADERS["Origin"]})) as refreshed:
        for route in ("snapshot", "events/range?frm=1"):
            denied = refreshed.get(f"/agent/v1/sessions/{sid}/{route}")
            assert denied.status_code == 401, denied.text
        assert refreshed.get("/agent/v1/settings/key").status_code == 401
        assert client.app.state.workers[sid] is worker
        assert worker.is_alive()
        assert len(fake_wire.requests) == budget.get_state().dispatches == 2

        # Local reauthorization restores the header, not the API key (posting the
        # key again would revoke the current worker and test a different path).
        refreshed.headers["Authorization"] = HEADERS["Authorization"]
        status = refreshed.get("/agent/v1/settings/key")
        assert status.status_code == 200, status.text
        metadata = status.json()
        assert metadata["configured"] is True
        assert metadata["provider"] == "deepseek-official"
        assert metadata["model"] == "deepseek-flash"
        if "owner" in metadata:
            assert metadata["owner"] == OWNER
        for _ in range(2):
            restored = refreshed.get(f"/agent/v1/sessions/{sid}/snapshot")
            assert restored.status_code == 200, restored.text
            assert restored.json() == snapshot
            assert events(refreshed, sid) == history
        create_spy.assert_called_once()
        assert set(manager.state_dir.iterdir()) == session_dirs
        assert client.app.state.workers == {sid: worker}
        assert len(fake_wire.requests) == budget.get_state().dispatches == 2

        # Kill exactly the fixture's session worker, then use the original
        # controller's resume lifecycle against its persisted Harness history.
        worker.kill()
        assert not worker.is_alive()
        lost = refreshed.get(f"/agent/v1/sessions/{sid}/snapshot")
        assert lost.status_code == 200, lost.text
        assert lost.json()["status"] == "LOST"
        resumed = refreshed.post(f"/agent/v1/sessions/{sid}/resume", json={})
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["session"] == {
            "sessionId": sid, "configVersion": snapshot["configVersion"],
            "runtimeSource": snapshot["runtimeSource"],
        }
        replacement = client.app.state.workers[sid]
        assert replacement.is_alive()
        assert replacement.pid != old_pid
        restored = refreshed.get(f"/agent/v1/sessions/{sid}/snapshot")
        assert restored.status_code == 200, restored.text
        assert restored.json()["sessionId"] == sid
        assert restored.json()["status"] == "READY"
        assert restored.json()["workerPid"] == replacement.pid
        assert restored.json()["configVersion"] == snapshot["configVersion"]
        resumed_history = events(refreshed, sid)
        assert resumed_history[:len(history)] == history
        assert any(e["type"] == "PROGRESS" and e["payload"].get("kind") == "CONTEXT_LOADED"
                   for e in resumed_history[len(history):])
        assert [e for e in resumed_history if e["type"] in ("CALL_STARTED", "CALL_FINISHED")] == tools
        assert [e for e in resumed_history if e["type"] == "TURN_FINISHED"] == [first_turn]
        create_spy.assert_called_once()
        assert set(manager.state_dir.iterdir()) == session_dirs
        assert client.app.state.workers == {sid: replacement}
        assert len(fake_wire.requests) == budget.get_state().dispatches == 2

        before_sequence = resumed_history[-1]["sequence"]
        prompt(refreshed, sid, "wire-refresh-2", "今天只有三十分钟呢？")
        second_turn = wait_turn(refreshed, sid, 2)
        assert second_turn["payload"]["endReason"] == "COMPLETED"
        assert second_turn["sequence"] > before_sequence
        assert second_turn["turnId"] != first_turn["turnId"]
        assert len(fake_wire.requests) == budget.get_state().dispatches == 3
        new_events = [e for e in events(refreshed, sid) if e["sequence"] > before_sequence]
        assert not any(e["type"] in ("CALL_STARTED", "CALL_FINISHED") for e in new_events)
        assert any(e["type"] == "ASSISTANT_MESSAGE" and e.get("turnId") == second_turn["turnId"]
                   and "30 分钟" in e["payload"].get("content", "") for e in new_events)
        messages = fake_wire.requests[-1]["body"]["messages"]
        assert any(m.get("role") == "tool" for m in messages)
        assert any(m.get("role") == "user" and "进度" in str(m.get("content")) for m in messages)
        create_spy.assert_called_once()
        assert set(manager.state_dir.iterdir()) == session_dirs
        assert client.app.state.workers == {sid: replacement}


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
    source = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['runtimeSource']
    assert source['transport'] == 'fake-wire' and source['status'] == 'engineering-test'
    assert source['attempts'] == 1
    if status == 302:
        # redirect:error yields a network exception; no response status reaches the guard.
        assert 'lastHttpStatus' not in source
    else:
        assert source['lastHttpStatus'] == status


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


def test_m3_native_compaction_on_fake_wire_stays_inside_transport_and_budget_bounds(client, fake_wire):
    import re
    summaries = []

    def respond(_path, _auth, body):
        texts = [str(m.get('content') or '') for m in body.get('messages', [])]
        combined = '\n'.join(texts)
        marker = re.search(r'MEMORY-CODE-\d+', combined)
        if texts and 'acting as a compaction engine' in texts[-1]:
            assert marker, 'native summarizer did not receive the retained user preference'
            summaries.append(len(body.get('messages', [])))
            answer = f'Learning preference: 30 minutes daily. Stable marker: {marker.group()}.'
        else:
            answer = f'Preference retained: {marker.group() if marker else "missing"}.'
        chunk = {'id': 'synthetic-m3-compaction', 'object': 'chat.completion.chunk', 'model': 'deepseek-flash',
                 'choices': [{'index': 0, 'delta': {'content': answer}, 'finish_reason': 'stop'}],
                 'usage': {'prompt_tokens': 1500, 'completion_tokens': 30}}
        return 200, {'Content-Type': 'text/event-stream'}, ['data: ' + json.dumps(chunk) + '\n\n', 'data: [DONE]\n\n']

    fake_wire.handler_fn = respond
    sid = create(client)
    for i in range(14):
        content = ('MEMORY-CODE-218: 30 minutes daily. ' if i == 0 else '') + f'Synthetic discussion {i}. ' + 'learning preferences and review history. ' * 90
        prompt(client, sid, f'm3-wire-long-{i}', content)
        terminal = wait_turn(client, sid, count=i + 1)
        assert terminal['payload']['endReason'] == 'COMPLETED', terminal
    assert summaries, 'no real native summarization request traversed the guarded adapter'
    projected = events(client, sid)
    assert any(e['type'] == 'PROGRESS' and e.get('payload', {}).get('stage') == 'compaction' for e in projected)
    assert any('MEMORY-CODE-218' in e.get('payload', {}).get('content', '') for e in projected if e['type'] == 'ASSISTANT_MESSAGE')
    for req in fake_wire.requests:
        assert req['path'] == '/chat/completions'
        assert len(json.dumps(req['body'], ensure_ascii=False, separators=(',', ':')).encode()) <= 48_000
        assert 1 <= req['body']['max_tokens'] <= 2048
        assert 'x-deepseek-harness-compact' not in req['headers']
    assert client.app.state.budget_manager.get_state().dispatches == len(fake_wire.requests)
    assert len(fake_wire.requests) == 14 + len(summaries), 'compaction must not fork a second conversation loop'


def test_governed_online_preview_uses_harness_tool_and_requires_java_decision(tmp_path, fake_wire):
    from app.api.main import create_app
    from app.integration.business_client import ALLOWED_BUSINESS_TOOLS, JavaBusinessClient

    action = {
        'actionId': '11111111-1111-1111-1111-111111111111',
        'executionId': '22222222-2222-2222-2222-222222222222',
        'toolName': 'learning.task.update', 'status': 'WAITING_CONFIRMATION',
        'summary': 'Test task', 'expiresAt': '2099-11-21T00:00:00Z',
        'arguments': {'taskId': 'test-task', 'expectedVersion': 1, 'status': 'COMPLETED'},
    }
    business = Mock(spec=JavaBusinessClient)
    business.base_url = 'http://127.0.0.1:32481'
    business.identity.return_value = {'ownerId': 'fixture-owner', 'allowedTools': list(ALLOWED_BUSINESS_TOOLS)}
    business.resolve_ai_model_config.return_value = {
        'configured': True, 'source': 'GLOBAL_DEFAULT', 'provider': 'Fake wire',
        'baseUrl': fake_wire.base_url, 'model': 'deepseek-flash',
        'apiKey': 'synthetic-test-key', 'maxTokens': 2048,
    }
    business._request.side_effect = [action, {**action, 'status': 'REJECTED'}]
    app = create_app(
        state_dir=tmp_path / 'state',
        integration={'runtime_root': str(tmp_path / 'runtime'), 'harness_root': HARNESS_ROOT,
                     'plugin_worktree': PLUGIN_WORKTREE, 'mock_requests': '', 'base_url': fake_wire.base_url},
        official_trial={'enabled': True, 'owner': OWNER, 'access_token': TOKEN,
                        'allowed_origins': ['http://localhost:5173'], 'allowed_hosts': ['testserver']},
        official_test_client_hosts=('testclient',),
        trial_budget_manager=TrialBudgetManager(tmp_path / 'budget.json', bootstrap=True),
        business_client=business, official_only=True, official_task_preview=True,
    )

    def respond(_path, _auth, body):
        if any(m['role'] == 'tool' for m in body['messages']):
            delta = {'content': '等待用户确认'}
            finish = 'stop'
        else:
            delta = {'tool_calls': [{'index': 0, 'id': 'call_preview', 'type': 'function', 'function': {
                'name': 'learning_task_update', 'arguments': json.dumps(action['arguments']),
            }}]}
            finish = 'tool_calls'
        base = {'id': 'cmpl-preview', 'model': 'deepseek-flash', 'object': 'chat.completion.chunk'}
        first = {**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', **delta}, 'finish_reason': None}]}
        end = {**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}],
               'usage': {'prompt_tokens': 80, 'completion_tokens': 25, 'total_tokens': 105}}
        return 200, {'Content-Type': 'text/event-stream'}, [f'data: {json.dumps(frame)}\n\n' for frame in (first, end)] + ['data: [DONE]\n\n']

    fake_wire.handler_fn = respond
    with TestClient(app, headers={**HEADERS, 'X-StudyPilot-Business-Token': 'test-business'}) as client:
        sid = create(client)
        prompt(client, sid, 'preview-turn', '预览任务变更并等待确认')
        assert wait_turn(client, sid)['payload']['endReason'] == 'COMPLETED'
        system = '\n'.join(
            message['content'] for message in fake_wire.requests[0]['body']['messages']
            if message['role'] == 'system'
        )
        for phrase in (
            '没有写', '无写工具', 'M1 全部禁用', '日程工具在本组合未开放',
            '只读数据', '本组合中尚未作为可调用工具开放',
        ):
            assert phrase not in system
        assert '查/增免审批直通' in system
        assert '改/删弹出中文确认卡' in system
        assert '用户点击确认后' in system
        assert '普通问题直接回答' in system
        assert '无 shell、无任意文件访问、无 Git' in system
        assert system.count('你是 StudyPilot Agent') == 1
        assert any(item['function']['name'] == 'learning_task_update' for item in fake_wire.requests[0]['body']['tools'])
        assert any(event.get('payload', {}).get('action', {}).get('status') == 'WAITING_CONFIRMATION'
                   for event in events(client, sid))
        path = f"/agent/v1/sessions/{sid}/task-actions/{action['actionId']}/reject"
        assert [call.args[1].rsplit('/', 1)[1] for call in business._request.call_args_list] == ['preview']
        assert client.post(path, headers={'Authorization': 'Bearer invalid'}).status_code == 401
        assert client.post(path).json()['status'] == 'REJECTED'
        assert [call.args[1].rsplit('/', 1)[1] for call in business._request.call_args_list] == ['preview', 'reject']
