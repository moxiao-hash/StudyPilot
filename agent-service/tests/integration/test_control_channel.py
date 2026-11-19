"""真实链路集成测试（R-Z1 RED）：Python API → TS 控制插件（DeepSeek afb8b62）→ 原版 Harness。

这些测试启动真实 dsh worker（完整 sdk 派生 profile + 固定 mock provider），
验证只有控制插件真实接收并确认命令时 API 才返回成功，事件由通道驱动。
运行较慢（每个 worker 数秒）；单独目录便于聚焦执行。
"""
from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

HARNESS_ROOT = os.environ.get("STUDYPILOT_HARNESS_ROOT", "/Users/moxiao/Desktop/Deepseek Harness")
HARNESS_COMMIT = "ddefc45fbc7f8e46dd73185e68295696d1297887"
PLUGIN_WORKTREE = os.environ.get(
    "STUDYPILOT_PLUGIN_WORKTREE",
    "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger",
)
PLUGIN_COMMIT = "edc94ffa3f1d6a4b3357d25f764320a956dfe11f"


def identity(subject: str = "subject-11111111") -> dict:
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return {
        "subjectRef": subject,
        "issuer": "studypilot-java",
        "audience": "studypilot-agent-service",
        "scopes": ["agent.session"],
        "issuedAt": now.strftime(fmt),
        "expiresAt": (now + datetime.timedelta(hours=1)).strftime(fmt),
    }


@pytest.fixture()
def chain_env(tmp_path: Path) -> dict:
    runtime_root = tmp_path / "m1-z1-runtime"
    runtime_root.mkdir()
    return {
        "runtime_root": str(runtime_root),
        "harness_root": HARNESS_ROOT,
        "plugin_worktree": PLUGIN_WORKTREE,
        "mock_requests": str(runtime_root / "shared-mock-requests.jsonl"),
    }


@pytest.fixture()
def client(chain_env):
    from app.api.main import create_app

    app = create_app(state_dir=Path(chain_env["runtime_root"]) / "state", integration=chain_env)
    with TestClient(app) as c:
        yield c


def _create(client) -> dict:
    r = client.post(
        "/agent/v1/sessions",
        json={
            "protocolVersion": "1.0-draft",
            "requester": {"owner": "u1"},
            "identity": identity(),
            "configVersion": "cfg-m1-z1-e2e01",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def _prompt(client, sid: str, message_id: str, content: str):
    return client.post(
        f"/agent/v1/sessions/{sid}/prompt",
        json={
            "protocolVersion": "1.0-draft",
            "prompt": {"messageId": message_id, "content": content},
            "identity": identity(),
        },
    )


def _events(client, sid: str, frm: int = 0) -> list[dict]:
    snap = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    last = snap["lastSequence"]
    if last == 0:
        return []
    r = client.get(f"/agent/v1/sessions/{sid}/events/range", params={"frm": max(frm, 1), "to": last})
    assert r.status_code == 200, r.text
    return r.json()["events"]


def _wait_for_terminal(client, sid: str, timeout: float = 30.0, after_sequence: int = 0, turn_id: str | None = None) -> dict | None:
    """等待 after_sequence 之后（不含）且匹配 turn_id 的第一个 TURN_FINISHED。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for e in _events(client, sid):
            if e["type"] == "TURN_FINISHED" and e["sequence"] > after_sequence:
                if turn_id is None or e.get("turnId") == turn_id:
                    return e
        time.sleep(0.2)
    return None


def _mock_request_count(chain_env) -> int:
    p = Path(chain_env["mock_requests"])
    if not p.exists():
        return 0
    return len([l for l in p.read_text().splitlines() if l.strip()])


def test_create_prompt_multi_turn_with_real_tool_loop(client, chain_env):
    out = _create(client)
    sid = out["session"]["sessionId"]
    # worker 必须真实存在（R-Z1：workerPid 可观察）
    snap = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert snap["workerPid"] is not None

    r = _prompt(client, sid, "msg-progress-0001", "我现在进度怎样？")
    assert r.status_code == 200
    assert r.json()["status"] == "ACCEPTED"
    assert r.json()["turn"]["turnId"].startswith("turn-")

    finished = _wait_for_terminal(client, sid)
    assert finished is not None, "TURN_FINISHED never arrived from the control channel"
    assert finished["payload"]["endReason"] == "COMPLETED"
    assert finished["payload"]["ok"] is True

    types = [e["type"] for e in _events(client, sid)]
    assert "SESSION_OPENED" in types
    assert "CALL_STARTED" in types
    assert "ASSISTANT_DELTA" in types
    tools = [e["payload"]["toolName"] for e in _events(client, sid) if e["type"] == "CALL_STARTED"]
    assert "roadmap.current.get" in tools
    assert "roadmap.node.get" in tools

    # 回答内容来自真实 mock 工具结果（文本进入 ASSISTANT_MESSAGE）
    messages = [e["payload"]["content"] for e in _events(client, sid) if e["type"] == "ASSISTANT_MESSAGE"]
    assert any("3/8" in m for m in messages), messages

    # mock 请求确实发生且携带工具结果（第二轮进入下一用例，这里验证请求日志存在）
    assert _mock_request_count(chain_env) >= 2

    # 同会话第二轮：上下文进入后续模型请求
    first_terminal_seq = finished["sequence"]
    r2 = _prompt(client, sid, "msg-budget-0002", "今天只有 30 分钟呢？")
    assert r2.status_code == 200
    finished2 = _wait_for_terminal(client, sid, timeout=30.0, after_sequence=first_terminal_seq)
    assert finished2 is not None, "second turn never finished"
    assert finished2["payload"]["endReason"] == "COMPLETED"
    events_all = _events(client, sid)
    messages2 = [e["payload"]["content"] for e in events_all if e["type"] == "ASSISTANT_MESSAGE"]
    assert any("30 分钟" in m for m in messages2), messages2
    assert "learning" in json.dumps(events_all)
    tools_all = [e["payload"]["toolName"] for e in events_all if e["type"] == "CALL_STARTED"]
    assert "learning.tasks.list" in tools_all
    # 请求日志显示后续请求 messageCount 增长（上下文进入后续模型请求）
    req_path = Path(chain_env["mock_requests"])
    rows = [json.loads(l) for l in req_path.read_text().splitlines() if l.strip()]
    assert rows[-1]["messageCount"] > rows[0]["messageCount"]


def test_stop_cancels_real_dispatch(client, chain_env):
    out = _create(client)
    sid = out["session"]["sessionId"]
    _prompt(client, sid, "msg-cancel-0001", "请开始取消演示")  # mock 会流式输出前缀后等待中止
    deadline = time.time() + 15
    while time.time() < deadline:
        if any(e["type"] == "ASSISTANT_DELTA" for e in _events(client, sid)):
            break
        time.sleep(0.1)
    before = _mock_request_count(chain_env)

    r = client.post(f"/agent/v1/sessions/{sid}/stop", json={"reason": "user", "identity": identity()})
    assert r.status_code == 200

    finished = _wait_for_terminal(client, sid)
    assert finished is not None
    assert finished["payload"]["endReason"] == "CANCELLED"
    assert finished["payload"]["ok"] is False

    time.sleep(1.0)
    after = _mock_request_count(chain_env)
    assert after == before, f"new model dispatch after Stop: {before} -> {after}"

    # cancel ends the current turn; a new explicit prompt may continue the same session.
    r2 = _prompt(client, sid, "msg-after-stop", "还在吗？")
    assert r2.status_code == 200
    deadline = time.time() + 10
    while _mock_request_count(chain_env) <= after and time.time() < deadline:
        time.sleep(0.05)
    assert _mock_request_count(chain_env) > after


def test_message_id_retry_after_worker_restart_is_no_op(client, chain_env):
    out = _create(client)
    sid = out["session"]["sessionId"]
    _prompt(client, sid, "msg-retry-0001", "我现在进度怎样？今天只有 30 分钟呢？")
    assert _wait_for_terminal(client, sid) is not None
    requests_before = _mock_request_count(chain_env)

    # 杀死 worker 进程（模拟崩溃），快照应如实报告 LOST
    snap = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    pid = snap["workerPid"]
    assert pid is not None
    os.kill(pid, signal.SIGKILL)
    deadline = time.time() + 10
    while time.time() < deadline:
        if client.get(f"/agent/v1/sessions/{sid}/snapshot").json()["status"] == "LOST":
            break
        time.sleep(0.1)

    # resume：新 worker 走原 resume
    r = client.post(f"/agent/v1/sessions/{sid}/resume", json={"requester": {"owner": "u1"}, "identity": identity()})
    assert r.status_code == 200, r.text

    # 同 messageId 同内容重试：NO_OP，无新模型请求
    r2 = _prompt(client, sid, "msg-retry-0001", "我现在进度怎样？今天只有 30 分钟呢？")
    assert r2.status_code == 200
    assert r2.json()["status"] == "NO_OP"
    time.sleep(1.0)
    assert _mock_request_count(chain_env) == requests_before

    # 新 messageId 续问：发问前记下 lastSequence 与 mock 请求数
    seq_before_recall = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()["lastSequence"]
    requests_before_recall = _mock_request_count(chain_env)
    events_before = [e for e in _events(client, sid) if e["type"] == "CALL_STARTED"]

    r3 = _prompt(client, sid, "msg-recall-0002", "我刚才说的时间限制是多少？")
    assert r3.status_code == 200
    turn_id = r3.json()["turn"]["turnId"]
    finished = _wait_for_terminal(client, sid, timeout=30.0, after_sequence=seq_before_recall, turn_id=turn_id)
    assert finished is not None, f"new turn {turn_id} never finished"
    assert finished["payload"]["endReason"] == "COMPLETED"
    assert finished["payload"]["ok"] is True

    # 验证新轮事件严格发生在 seq_before_recall 之后，且无新工具派发
    new_events = [e for e in _events(client, sid) if e["sequence"] > seq_before_recall]
    new_tools = [e for e in new_events if e["type"] == "CALL_STARTED"]
    assert len(new_tools) == 0, f"unexpected tool replay in recalled turn: {new_tools}"

    # 回答来自恢复后的这轮 ASSISTANT_MESSAGE，包含 30 分钟历史回忆
    recall_messages = [e["payload"]["content"] for e in new_events if e["type"] == "ASSISTANT_MESSAGE" and e.get("turnId") == turn_id]
    assert any("30 分钟" in m for m in recall_messages), recall_messages

    # mock 请求数严格只增加 1（代表新发问产生了 1 次新模型请求，且未触发多余请求）
    assert _mock_request_count(chain_env) == requests_before_recall + 1


def test_close_is_durable_terminal(client, chain_env):
    out = _create(client)
    sid = out["session"]["sessionId"]
    _prompt(client, sid, "msg-close-0001", "关闭演示")
    assert _wait_for_terminal(client, sid) is not None

    r = client.post(f"/agent/v1/sessions/{sid}/close", json={"identity": identity()})
    assert r.status_code == 200
    types = [e["type"] for e in _events(client, sid)]
    assert types[-1] == "SESSION_CLOSED"

    # 关闭后 resume 被拒绝（durable terminal，来自控制插件的持久终态）
    r2 = client.post(f"/agent/v1/sessions/{sid}/resume", json={"requester": {"owner": "u1"}, "identity": identity()})
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "CONFLICT"


def test_worker_start_failure_is_observable(chain_env):
    from app.api.main import create_app

    bad = dict(chain_env)
    bad["harness_root"] = "/nonexistent/harness/path"
    app = create_app(state_dir=Path(chain_env["runtime_root"]) / "state2", integration=bad)
    with TestClient(app) as client:
        r = client.post(
            "/agent/v1/sessions",
            json={
                "protocolVersion": "1.0-draft",
                "requester": {"owner": "u1"},
                "identity": identity(),
                "configVersion": "cfg-m1-z1-e2e01",
            },
        )
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "UPSTREAM_FAILED"


def test_m3_page_context_reaches_the_real_worker_plugin(client):
    sid = _create(client)['session']['sessionId']
    r = client.post(f'/agent/v1/sessions/{sid}/prompt', json={
        'identity': identity(),
        'prompt': {'messageId': 'msg-m3-page-0001', 'content': '你好'},
        'clientContext': {'route': '/roadmap/nodes/native-node', 'entityType': 'roadmap_node', 'entityId': 'native-node'},
    })
    assert r.status_code == 200
    assert _wait_for_terminal(client, sid) is not None
    page_events = [e for e in _events(client, sid) if e['type'] == 'PROGRESS' and e.get('payload', {}).get('stage') == 'page-context']
    assert page_events, 'clientContext was dropped between Python RPC and the real plugin'
    assert 'native-node' in json.dumps(page_events, ensure_ascii=False)


def test_m3_question_answer_continues_the_real_native_loop(client):
    sid = _create(client)['session']['sessionId']
    assert _prompt(client, sid, 'msg-m3-question-0001', '请结构化提问').status_code == 200
    question = None
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        question = next((e['payload'] for e in _events(client, sid) if e['type'] == 'INTERACTION_REQUIRED'), None)
        if question:
            break
        time.sleep(0.03)
    assert question is not None
    answer = {
        'interactionId': question['interactionId'], 'kind': 'question',
        'questionId': question['question']['questionId'], 'answer': '复盘活跃错题',
    }
    reply = client.post(f'/agent/v1/sessions/{sid}/respond', json={'identity': identity(), 'respondTo': answer})
    assert reply.status_code == 200, reply.text
    terminal = _wait_for_terminal(client, sid)
    assert terminal['payload']['endReason'] == 'COMPLETED'
    assert any('复盘活跃错题' in e.get('payload', {}).get('content', '') for e in _events(client, sid) if e['type'] == 'ASSISTANT_MESSAGE')
    duplicate = client.post(f'/agent/v1/sessions/{sid}/respond', json={'identity': identity(), 'respondTo': answer})
    assert duplicate.status_code == 409


def test_replayed_old_terminal_cannot_finish_a_new_active_turn(client):
    sid = _create(client)['session']['sessionId']
    assert _prompt(client, sid, 'msg-old-terminal-1', '你好').status_code == 200
    old = _wait_for_terminal(client, sid)
    assert old is not None
    active = _prompt(client, sid, 'msg-new-terminal-2', '请开始取消演示')
    assert active.status_code == 200
    worker = client.app.state.workers[sid]
    worker.on_event(sid, old)  # duplicate replay while another turn is live
    snap = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()
    try:
        assert snap['status'] == 'RUNNING'
        assert snap['activeTurnId'] == active.json()['turn']['turnId']
    finally:
        client.post(f'/agent/v1/sessions/{sid}/stop', json={'identity': identity()})


def test_worker_crash_while_question_is_pending_resumes_as_interrupted_without_reask(client, chain_env):
    sid = _create(client)['session']['sessionId']
    assert _prompt(client, sid, 'msg-crash-question-1', '请结构化提问').status_code == 200
    deadline = time.monotonic() + 8
    pending = None
    while time.monotonic() < deadline:
        pending = next((e['payload'] for e in _events(client, sid) if e['type'] == 'INTERACTION_REQUIRED'), None)
        if pending:
            break
        time.sleep(0.03)
    assert pending
    before_calls = _mock_request_count(chain_env)
    old_worker = client.app.state.workers[sid]
    old_worker.kill()  # exact worker handle created by this fixture; never kill by name/port
    assert not old_worker.is_alive()
    assert client.get(f'/agent/v1/sessions/{sid}/snapshot').json()['status'] == 'LOST'
    resumed = client.post(f'/agent/v1/sessions/{sid}/resume', json={'identity': identity(), 'requester': {'owner': 'u1'}})
    assert resumed.status_code == 200, resumed.text
    snap = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()
    assert snap['pendingInteraction'] is None, 'a dead worker promise cannot become a live question after resume'
    assert _mock_request_count(chain_env) == before_calls, 'resume must not invoke a model or re-ask the old question'
    stale = client.post(f'/agent/v1/sessions/{sid}/respond', json={'identity': identity(), 'respondTo': {
        'interactionId': pending['interactionId'], 'kind': 'question',
        'questionId': pending['question']['questionId'], 'answer': '复盘活跃错题',
    }})
    assert stale.status_code == 409
    assert stale.json()['error']['code'] == 'ALREADY_SETTLED'
    assert _mock_request_count(chain_env) == before_calls
