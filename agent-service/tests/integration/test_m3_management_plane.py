from __future__ import annotations

from pathlib import Path
from typing import Any
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.integration.business_client import ALLOWED_BUSINESS_TOOLS, JavaBusinessClient, BusinessAccessError
from app.integration.worker import WorkerOpError
from app.runtime.business_binding import BusinessBindingManager


class FakeM3Worker:
    def __init__(self, session_id: str, on_event=None) -> None:
        self.session_id = session_id
        self.on_event = on_event
        self.ready_info = {"version": "0.3.0-m3", "harnessHead": "ddefc45"}
        self.calls: list[tuple[str, dict]] = []
        self._alive = True
        self._settled_interactions: set[str] = set()

    @property
    def pid(self) -> int:
        return 42424

    def is_alive(self) -> bool:
        return self._alive

    def kill(self) -> None:
        self._alive = False

    def shutdown(self, grace_seconds: float = 5.0) -> None:
        self._alive = False

    def call(self, op: str, params: dict, timeout_seconds: float | None = None) -> dict:
        self.calls.append((op, params))
        if op == "create":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id, "configVersion": params["configVersion"]}}
        if op == "resume":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id, "configVersion": params["configVersion"]}}
        if op == "prompt":
            turn_id = "turn-0001"
            if "提问演示" in params.get("content", ""):
                if self.on_event:
                    self.on_event(self.session_id, {
                        "eventId": f"evt-{self.session_id}-int-1",
                        "sequence": 2,
                        "type": "INTERACTION_REQUIRED",
                        "turnId": turn_id,
                        "payload": {
                            "interactionId": "int-m3-0001",
                            "kind": "question",
                            "question": {
                                "questionId": "q-m3-focus-01",
                                "text": "你今天希望优先推进哪个学习方向？",
                                "options": [{"label": "推进当前路线节点"}, {"label": "复盘活跃错题"}],
                                "selectionMode": "single",
                            },
                        },
                    })
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id}, "turn": {"turnId": turn_id}}
        if op == "steer":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id}, "turn": {"turnId": "turn-0001"}}
        if op == "respond":
            if params.get("kind") == "confirmation":
                raise WorkerOpError("respond", "CAPABILITY_DENIED", "M3 未开放受治理写入")
            iid = params.get("interactionId")
            qid = params.get("questionId")
            if iid in self._settled_interactions:
                raise WorkerOpError("respond", "ALREADY_SETTLED", f"interaction {iid} already settled")
            if qid != "q-m3-focus-01":
                raise WorkerOpError("respond", "INVALID_REQUEST", f"questionId {qid} does not match")
            self._settled_interactions.add(str(iid))
            if self.on_event:
                self.on_event(self.session_id, {
                    "eventId": f"evt-{self.session_id}-intsettle-1",
                    "sequence": 3,
                    "type": "PROGRESS",
                    "turnId": "turn-0001",
                    "payload": {
                        "kind": "CUSTOM",
                        "stage": "interaction",
                        "description": f"interaction {iid} answered",
                        "details": {"contextType": "interaction", "intent": "ANSWERED"},
                    },
                })
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id}, "turn": {"turnId": "turn-0001"}}
        if op == "cancel":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id}}
        if op == "close":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id}}
        return {"status": "ACCEPTED"}


class FakeJavaBusinessClient(JavaBusinessClient):
    def __init__(self) -> None:
        super().__init__(base_url="http://127.0.0.1:18081", _allow_test_port=True)
        self.tokens = {
            "tok-alice": "user-alice-001",
            "tok-bob": "user-bob-002",
        }

    def identity(self, token: str) -> dict:
        owner = self.tokens.get(token)
        if not owner:
            from app.integration.business_client import BusinessAuthError
            raise BusinessAuthError("invalid token")
        return {"ownerId": owner, "allowedTools": list(ALLOWED_BUSINESS_TOOLS)}

    def tools(self, token: str) -> list[dict]:
        return [{"name": t, "effect": "READ"} for t in ALLOWED_BUSINESS_TOOLS]


def _offline_identity(subject: str = "sub-user-0001") -> dict[str, Any]:
    return {
        "subjectRef": subject,
        "issuer": "studypilot-java",
        "audience": "studypilot-agent-service",
        "scopes": ["agent:chat"],
        "issuedAt": "2026-11-18T00:00:00Z",
        "expiresAt": "2026-11-19T00:00:00Z",
    }


def _make_client(tmp_path: Path, worker_type=FakeM3Worker):
    workers: dict[str, FakeM3Worker] = {}
    biz_client = FakeJavaBusinessClient()
    binding_mgr = BusinessBindingManager(biz_client)
    app_ref: list[Any] = []

    def factory(sid: str) -> FakeM3Worker:
        app = app_ref[0]
        w = worker_type(sid, on_event=lambda s, ev: app.state.manager.append_event(
            s,
            event_id=ev["eventId"],
            type_=ev["type"],
            payload=ev.get("payload") or {},
            turn_id=ev.get("turnId"),
            call_id=ev.get("callId"),
        ))
        workers[sid] = w
        return w

    app = create_app(
        state_dir=tmp_path / "state",
        worker_factory=factory,
        business_client=biz_client,
        business_binding_manager=binding_mgr,
    )
    app_ref.append(app)
    return TestClient(app), workers, app


def test_allowed_business_tools_has_9_m3_read_tools_and_blocks_evaluate():
    assert len(ALLOWED_BUSINESS_TOOLS) == 9
    for expected in (
        "roadmap.current.get",
        "roadmap.node.get",
        "learning.tasks.list",
        "assessment.mastery.list",
        "schedule.today.get",
        "schedule.unfinished.get",
        "settings.learning.get",
        "learning.context.get",
        "assessment.wrong_questions.summary",
    ):
        assert expected in ALLOWED_BUSINESS_TOOLS
    assert "artifacts.evaluate" not in ALLOWED_BUSINESS_TOOLS
    assert "schedule.refresh" not in ALLOWED_BUSINESS_TOOLS


def test_client_context_validation_and_persistence(tmp_path: Path):
    client, workers, _ = _make_client(tmp_path)

    # Forged ownerId in clientContext is rejected with 400 INVALID_REQUEST
    bad = client.post("/agent/v1/sessions", json={
        "requestId": "req-ctx-bad-1",
        "mode": "offline-mock",
        "identity": _offline_identity(),
        "clientContext": {"route": "/roadmap", "ownerId": "forged"},
    })
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_REQUEST"

    # Valid minimal clientContext is accepted on create and updated on prompt
    ok = client.post("/agent/v1/sessions", json={
        "requestId": "req-ctx-ok-1",
        "mode": "offline-mock",
        "identity": _offline_identity(),
        "clientContext": {"route": "/roadmap", "routeKey": "ROADMAP", "selectedEntityId": "node-1"},
    })
    assert ok.status_code == 200
    sid = ok.json()["session"]["sessionId"]

    pr = client.post(f"/agent/v1/sessions/{sid}/prompt", json={
        "requestId": "req-ctx-prompt-1",
        "identity": _offline_identity(),
        "prompt": {"messageId": "msg-ctx-0001", "content": "这个节点怎么学？"},
        "clientContext": {"route": "/tasks", "routeKey": "TASKS", "entityType": "task", "entityId": "task-9"},
    })
    assert pr.status_code == 200

    snap = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert snap["clientContext"]["routeKey"] == "TASKS"
    assert snap["clientContext"]["entityId"] == "task-9"
    assert len(snap["userMessages"]) == 1
    assert snap["userMessages"][0]["content"] == "这个节点怎么学？"
    assert snap["userMessages"][0]["clientContext"]["routeKey"] == "TASKS"


def test_structured_question_respond_and_mid_turn_steer(tmp_path: Path):
    client, workers, _ = _make_client(tmp_path)
    res = client.post("/agent/v1/sessions", json={
        "requestId": "req-int-create",
        "mode": "offline-mock",
        "identity": _offline_identity(),
    })
    sid = res.json()["session"]["sessionId"]

    # Prompt triggers INTERACTION_REQUIRED
    pr = client.post(f"/agent/v1/sessions/{sid}/prompt", json={
        "requestId": "req-int-prompt",
        "identity": _offline_identity(),
        "prompt": {"messageId": "msg-int-0001", "content": "提问演示"},
    })
    assert pr.status_code == 200

    snap1 = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert snap1["pendingInteraction"] is not None
    assert snap1["pendingInteraction"]["interactionId"] == "int-m3-0001"

    # Confirmation respond is rejected with 403 CAPABILITY_DENIED
    conf_resp = client.post(f"/agent/v1/sessions/{sid}/respond", json={
        "requestId": "req-int-confirm",
        "identity": _offline_identity(),
        "respondTo": {
            "interactionId": "int-m3-0001",
            "kind": "confirmation",
            "actionId": "act-0001",
            "expectedVersion": 1,
            "decision": "CONFIRM",
        },
    })
    assert conf_resp.status_code == 403
    assert conf_resp.json()["error"]["code"] == "CAPABILITY_DENIED"

    # Valid question respond settles the interaction and clears pendingInteraction
    ok_resp = client.post(f"/agent/v1/sessions/{sid}/respond", json={
        "requestId": "req-int-ok",
        "identity": _offline_identity(),
        "respondTo": {
            "interactionId": "int-m3-0001",
            "kind": "question",
            "questionId": "q-m3-focus-01",
            "answer": "复盘活跃错题",
        },
    })
    assert ok_resp.status_code == 200
    assert ok_resp.json()["status"] == "ACCEPTED"

    snap2 = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert snap2["pendingInteraction"] is None

    # Duplicate respond is rejected with 409 ALREADY_SETTLED
    dup_resp = client.post(f"/agent/v1/sessions/{sid}/respond", json={
        "requestId": "req-int-dup",
        "identity": _offline_identity(),
        "respondTo": {
            "interactionId": "int-m3-0001",
            "kind": "question",
            "questionId": "q-m3-focus-01",
            "answer": "推进当前路线节点",
        },
    })
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "ALREADY_SETTLED"

    # Mid-turn steer succeeds and records steered message in snapshot.userMessages
    steer_resp = client.post(f"/agent/v1/sessions/{sid}/steer", json={
        "requestId": "req-steer-1",
        "identity": _offline_identity(),
        "steer": {"content": "请重点结合并发错题说明"},
    })
    assert steer_resp.status_code == 200
    assert steer_resp.json()["status"] == "ACCEPTED"
    snap3 = client.get(f"/agent/v1/sessions/{sid}/snapshot").json()
    assert len(snap3["userMessages"]) == 3
    assert snap3["userMessages"][2]["kind"] == "steer"
    assert snap3["userMessages"][2]["content"] == "请重点结合并发错题说明"


def test_session_history_list_isolates_owners_and_enforces_4_of_4_running_limit(tmp_path: Path):
    client, workers, app = _make_client(tmp_path)

    # Alice creates 2 sessions, Bob creates 1 session
    s_alice_1 = client.post(
        "/agent/v1/sessions",
        headers={"x-studypilot-business-token": "tok-alice"},
        json={"requestId": "req-a1", "mode": "offline-mock", "businessSource": "java-real", "identity": _offline_identity("alice")},
    ).json()["session"]["sessionId"]
    client.post(
        f"/agent/v1/sessions/{s_alice_1}/prompt",
        headers={"x-studypilot-business-token": "tok-alice"},
        json={"requestId": "req-a1-p", "identity": _offline_identity("alice"), "prompt": {"messageId": "msg-a1-0001", "content": "Alice 第一条历史会话"}},
    )

    s_alice_2 = client.post(
        "/agent/v1/sessions",
        headers={"x-studypilot-business-token": "tok-alice"},
        json={"requestId": "req-a2", "mode": "offline-mock", "businessSource": "java-real", "identity": _offline_identity("alice")},
    ).json()["session"]["sessionId"]
    client.post(
        f"/agent/v1/sessions/{s_alice_2}/prompt",
        headers={"x-studypilot-business-token": "tok-alice"},
        json={"requestId": "req-a2-p", "identity": _offline_identity("alice"), "prompt": {"messageId": "msg-a2-0001", "content": "Alice 第二条历史会话"}},
    )

    s_bob_1 = client.post(
        "/agent/v1/sessions",
        headers={"x-studypilot-business-token": "tok-bob"},
        json={"requestId": "req-b1", "mode": "offline-mock", "businessSource": "java-real", "identity": _offline_identity("bob")},
    ).json()["session"]["sessionId"]
    client.post(
        f"/agent/v1/sessions/{s_bob_1}/prompt",
        headers={"x-studypilot-business-token": "tok-bob"},
        json={"requestId": "req-b1-p", "identity": _offline_identity("bob"), "prompt": {"messageId": "msg-b1-0001", "content": "Bob 独立会话"}},
    )

    # Alice list_sessions returns only Alice's 2 sessions
    alice_list = client.get("/agent/v1/sessions", headers={"x-studypilot-business-token": "tok-alice"}).json()["sessions"]
    assert [s["sessionId"] for s in alice_list] == [s_alice_2, s_alice_1]
    assert alice_list[0]["title"] == "Alice 第二条历史会话"

    # Bob list_sessions returns only Bob's 1 session
    bob_list = client.get("/agent/v1/sessions", headers={"x-studypilot-business-token": "tok-bob"}).json()["sessions"]
    assert [s["sessionId"] for s in bob_list] == [s_bob_1]

    # Create a 4th session and mark it RUNNING; now all 4 active slots are RUNNING -> 5th must fail with 409 CONFLICT
    s_bob_2 = client.post(
        "/agent/v1/sessions",
        headers={"x-studypilot-business-token": "tok-bob"},
        json={"requestId": "req-b2", "mode": "offline-mock", "businessSource": "java-real", "identity": _offline_identity("bob")},
    ).json()["session"]["sessionId"]
    client.post(
        f"/agent/v1/sessions/{s_bob_2}/prompt",
        headers={"x-studypilot-business-token": "tok-bob"},
        json={"requestId": "req-b2-p", "identity": _offline_identity("bob"), "prompt": {"messageId": "msg-b2-0001", "content": "Bob 第二条会话"}},
    )

    fifth = client.post(
        "/agent/v1/sessions",
        headers={"x-studypilot-business-token": "tok-alice"},
        json={"requestId": "req-a3", "mode": "offline-mock", "businessSource": "java-real", "identity": _offline_identity("alice")},
    )
    assert fifth.status_code == 409
    assert fifth.json()["error"]["code"] == "CONFLICT"


def test_stop_can_reach_worker_while_prompt_reply_is_pending(tmp_path: Path):
    import asyncio
    import threading
    import httpx

    _, workers, app = _make_client(tmp_path)
    stop_seen = threading.Event()
    prompt_started = threading.Event()
    observed = []

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            created = await client.post('/agent/v1/sessions', json={
                'mode': 'offline-mock', 'identity': _offline_identity(),
            })
            sid = created.json()['session']['sessionId']
            worker = workers[sid]
            original_call = worker.call

            def call(op, params, timeout_seconds=None):
                if op == 'prompt':
                    prompt_started.set()
                    observed.append(stop_seen.wait(timeout=0.5))
                if op == 'cancel':
                    stop_seen.set()
                return original_call(op, params, timeout_seconds)

            worker.call = call
            prompt = asyncio.create_task(client.post(f'/agent/v1/sessions/{sid}/prompt', json={
                'identity': _offline_identity(),
                'prompt': {'messageId': 'msg-race-0001', 'content': 'work'},
            }))
            for _ in range(100):
                if prompt_started.is_set():
                    break
                await asyncio.sleep(0.001)
            stopped = await client.post(f'/agent/v1/sessions/{sid}/stop', json={'identity': _offline_identity()})
            assert stopped.status_code == 200
            assert (await prompt).status_code == 200
            assert observed == [True], 'Stop was blocked behind synchronous worker.call on the event loop'
            snap = (await client.get(f'/agent/v1/sessions/{sid}/snapshot')).json()
            assert snap['stopped'] is True
            assert snap['status'] != 'RUNNING', 'late prompt ACK revived a stopped session'

    asyncio.run(scenario())


def test_rejected_create_reaps_the_exact_worker_handle(tmp_path: Path):
    class RejectedCreateWorker(FakeM3Worker):
        def call(self, op, params, timeout_seconds=None):
            if op == 'create':
                raise WorkerOpError('create', 'INVALID_REQUEST', 'injected create rejection')
            return super().call(op, params, timeout_seconds)

    client, workers, app = _make_client(tmp_path, RejectedCreateWorker)
    result = client.post('/agent/v1/sessions', json={'mode': 'offline-mock', 'identity': _offline_identity()})
    assert result.status_code >= 400
    assert len(workers) == 1
    worker = next(iter(workers.values()))
    assert not worker.is_alive(), 'a worker rejected before registry insertion leaked past the failed request'
    assert not app.state.workers


def test_native_question_answer_is_saved_in_the_same_conversation_history(tmp_path: Path):
    client, _, _ = _make_client(tmp_path)
    created = client.post('/agent/v1/sessions', json={'mode': 'offline-mock', 'identity': _offline_identity()})
    sid = created.json()['session']['sessionId']
    client.post(f'/agent/v1/sessions/{sid}/prompt', json={
        'identity': _offline_identity(), 'prompt': {'messageId': 'msg-history-question', 'content': '提问演示'},
    })
    reply = client.post(f'/agent/v1/sessions/{sid}/respond', json={
        'identity': _offline_identity(), 'respondTo': {
            'interactionId': 'int-m3-0001', 'kind': 'question',
            'questionId': 'q-m3-focus-01', 'answer': '复盘活跃错题',
        },
    })
    assert reply.status_code == 200
    snapshot = client.get(f'/agent/v1/sessions/{sid}/snapshot').json()
    assert [m['content'] for m in snapshot['userMessages']] == ['提问演示', '复盘活跃错题']
    assert snapshot['userMessages'][1]['kind'] == 'answer'
    assert isinstance(snapshot['userMessages'][1]['afterSequence'], int)
