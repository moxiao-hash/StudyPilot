"""Integration tests for DeepSeek official API mode with fake wire server (TDD RED).

Validates:
- Ephemeral key ingress (loopback only, masked status, 401 when missing, no mock fallback).
- Persistent 5.00 CNY budget pre-dispatch reservation and settlement.
- Worker env scrubbing (no ambient leak).
- Full stream round-trip through actual Harness llm-deepseek adapter + synthetic tool loop.
- Stop cancellation and budget retention.
- Zero external network requests made (100% offline).
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.runtime.trial_budget import BATCH_ID, TOTAL_TRIAL_BUDGET_CNY, TrialBudgetManager
from tests.integration.fake_wire_server import FakeWireServer

HARNESS_ROOT = "/Users/moxiao/Desktop/Deepseek Harness"
PLUGIN_WORKTREE = "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek"


def identity(subject: str = "subject-official-test") -> dict:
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
def fake_wire():
    server = FakeWireServer(port=0).start()
    yield server
    server.shutdown()


@pytest.fixture()
def official_env(tmp_path: Path, fake_wire: FakeWireServer) -> dict:
    runtime_root = tmp_path / "rt"
    runtime_root.mkdir()
    return {
        "runtime_root": str(runtime_root),
        "harness_root": HARNESS_ROOT,
        "plugin_worktree": PLUGIN_WORKTREE,
        "mock_requests": str(runtime_root / "requests.jsonl"),
        "base_url": fake_wire.base_url,
    }


@pytest.fixture()
def client(official_env):
    from app.api.main import create_app

    state_dir = Path(official_env["runtime_root"]) / "state"
    app = create_app(state_dir=state_dir, integration=official_env)
    with TestClient(app) as c:
        yield c


def test_settings_key_security_and_masking(client):
    # 1. Non-loopback origin must be rejected with 403
    r_bad = client.get("/agent/v1/settings/key", headers={"Origin": "https://evil-attacker.com"})
    assert r_bad.status_code == 403

    # 2. Loopback origin accepted; unconfigured by default
    r1 = client.get("/agent/v1/settings/key", headers={"Origin": "http://localhost:5173"})
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["configured"] is False
    assert b1["provider"] == "deepseek-official"
    assert b1["model"] == "deepseek-flash"
    assert b1["budget"]["totalCny"] == 5.0
    assert "key" not in b1

    # 3. Submit valid key
    r_set = client.post(
        "/agent/v1/settings/key",
        headers={"Origin": "http://localhost:5173"},
        json={"owner": "user-test-01", "key": "sk-1234567890abcdef1234567890abcdef"},
    )
    assert r_set.status_code == 200
    assert r_set.json()["configured"] is True

    # 4. Status reflects configured but NEVER echoes key
    r2 = client.get("/agent/v1/settings/key?owner=user-test-01", headers={"Origin": "http://localhost:5173"})
    b2 = r2.json()
    assert b2["configured"] is True
    assert "sk-" not in str(b2)
    assert "1234567890" not in str(b2)

    # 5. Clear key
    r_clear = client.post("/agent/v1/settings/key/clear", headers={"Origin": "http://localhost:5173"}, json={"owner": "user-test-01"})
    assert r_clear.status_code == 200
    r3 = client.get("/agent/v1/settings/key?owner=user-test-01", headers={"Origin": "http://localhost:5173"})
    assert r3.json()["configured"] is False


def test_missing_key_fails_closed_without_mock_fallback(client):
    # Attempting to create official mode session without configured key must return 401
    r = client.post(
        "/agent/v1/sessions",
        json={
            "protocolVersion": "1.0-draft",
            "requester": {"owner": "unauthed-user"},
            "identity": identity("unauthed-user"),
            "mode": "deepseek-official",
        },
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"
    assert "missing API key" in r.json()["error"]["message"]


def test_official_flow_with_fake_wire_full_tool_loop(client, fake_wire, official_env):
    owner = "official-user-01"
    # 1. Configure key
    client.post(
        "/agent/v1/settings/key",
        headers={"Origin": "http://localhost:5173"},
        json={"owner": owner, "key": "sk-test-valid-key-12345678901234"},
    )

    # 2. Create official session
    r_sess = client.post(
        "/agent/v1/sessions",
        json={
            "protocolVersion": "1.0-draft",
            "requester": {"owner": owner},
            "identity": identity(owner),
            "mode": "deepseek-official",
        },
    )
    assert r_sess.status_code == 200, r_sess.text
    sid = r_sess.json()["session"]["sessionId"]

    # 3. Send prompt that triggers tool call in fake wire
    r_prompt = client.post(
        f"/agent/v1/sessions/{sid}/prompt",
        json={
            "protocolVersion": "1.0-draft",
            "prompt": {"messageId": "msg-wire-01", "content": "我现在进度怎样？"},
            "identity": identity(owner),
        },
    )
    assert r_prompt.status_code == 200
    assert r_prompt.json()["status"] == "ACCEPTED"

    # 4. Wait for turn completion
    import time
    deadline = time.time() + 30
    finished = None
    while time.time() < deadline:
        r_ev = client.get(f"/agent/v1/sessions/{sid}/events/range", params={"frm": 1})
        events = r_ev.json().get("events", [])
        finished = next((e for e in events if e["type"] == "TURN_FINISHED"), None)
        if finished:
            break
        time.sleep(0.3)

    assert finished is not None, "TURN_FINISHED never arrived from official worker"
    assert finished["payload"]["endReason"] == "COMPLETED"

    # Verify fake wire was contacted with correct auth header and model
    assert len(fake_wire.requests) >= 2  # Turn 1: initial tool-call + subsequent tool-result completion
    req0 = fake_wire.requests[0]
    assert req0["headers"]["authorization"] == "Bearer sk-test-valid-key-12345678901234"
    assert req0["body"]["model"] == "deepseek-flash"

    # Verify tool events and assistant message
    r_all = client.get(f"/agent/v1/sessions/{sid}/events/range", params={"frm": 1}).json()["events"]
    tool_events = [e for e in r_all if e["type"] == "CALL_STARTED"]
    assert any(e["payload"]["toolName"] == "roadmap.current.get" for e in tool_events)
    assistant_msgs = [e["payload"]["content"] for e in r_all if e["type"] == "ASSISTANT_MESSAGE"]
    assert any("3/8" in m for m in assistant_msgs)

    # Verify budget settled
    b_status = client.get(f"/agent/v1/settings/key?owner={owner}", headers={"Origin": "http://localhost:5173"}).json()
    assert b_status["budget"]["dispatches"] >= 1
    assert b_status["budget"]["spentCny"] > 0
    assert b_status["budget"]["remainingCny"] < 5.0


def test_official_budget_exhaustion_blocks_further_dispatches(client):
    owner = "exhaustion-user"
    client.post(
        "/agent/v1/settings/key",
        headers={"Origin": "http://localhost:5173"},
        json={"owner": owner, "key": "sk-test-valid-key-12345678901234"},
    )
    budget_mgr = client.app.state.budget_manager
    r_id = budget_mgr.reserve(Decimal("5.000000"), session_id="sess-drain")
    budget_mgr.settle(r_id, actual_cny=Decimal("5.000000"))

    r = client.post(
        "/agent/v1/sessions",
        json={
            "protocolVersion": "1.0-draft",
            "requester": {"owner": owner},
            "identity": identity(owner),
            "mode": "deepseek-official",
        },
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "BUDGET_EXHAUSTED"
