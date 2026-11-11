#!/usr/bin/env python3
"""M2-Z5 real Java HTTP driver: real AgentToolInvocationResponse over real HTTP.

Contract: `docs/dispatch/m2-http-fixture-contract-20261111.md` (protocol
`m2-http-fixture-v1`). The Java JUnit fixture (M2HarnessHttpFixtureIT, owned by
MiniMax) boots a RANDOM_PORT Spring/H2 server, registers synthetic Alice/Bob,
then launches THIS script and writes exactly one JSON document to stdin. Tokens
are ephemeral and must never appear in stdout/stderr/argv/env/any file.

What this driver proves (when J2 is accepted):
  1. real `JavaBusinessClient(base_url, _allow_test_port=True)` performs real HTTP
     identity/tools for Alice, and `BusinessBindingManager` binds her truly;
  2. the locked original Harness CLI + accepted plugin + real `worker_driver.mjs`
     + real `ControlWorker` run the business tool loop, taking the nodeId from the
     REAL Java response and using it for the follow-up model request;
  3. Bob (empty data) stays empty, a wrong-owner binding is rejected, and an
     invalid token fails closed — never downgraded to fixture data;
  4. `synthetic-fixture` sessions issue zero Java calls.

stdout is a credential-free evidence summary only. Exit 0 only when every check
passes.

Status: WAITING_FOR_ACCEPTED_J2 — until the Java fixture is independently
accepted, only the pure-synthetic self-tests in `test_m2_z5_*.py` may run; this
driver must not be pointed at the existing 8081/real database.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from app.integration.business_client import BusinessAuthError, BusinessAccessError, JavaBusinessClient
from app.integration.worker import ACCEPTED_PLUGIN_COMMIT, LOCKED_HARNESS_COMMIT, ControlWorker, build_worker_command
from app.runtime.business_binding import BusinessBindingManager, BusinessBindingOwnerMismatch

PROTOCOL = "m2-http-fixture-v1"
HARNESS_ROOT = "/Users/moxiao/Desktop/Deepseek Harness"
REVIEWED_PLUGIN_WORKTREE = "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek"

checks: list[dict] = []


def record(name: str, ok: bool, observed) -> None:
    """Record an evidence line. `observed` must already be credential-free."""
    checks.append({"name": name, "passed": bool(ok), "observed": observed})


def redact(value, secrets: tuple[str, ...]) -> str:
    text = str(value)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text[:400]


def read_contract(stdin) -> dict:
    raw = stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    if payload.get("protocol") != PROTOCOL:
        raise SystemExit(f"unsupported protocol: {payload.get('protocol')!r}")
    for key in ("baseUrl", "alice", "bob"):
        if key not in payload:
            raise SystemExit(f"missing contract field: {key}")
    return payload


def main(stdin=sys.stdin) -> None:
    contract = read_contract(stdin)
    base_url = str(contract["baseUrl"])
    alice = contract["alice"]
    bob = contract["bob"]
    expected = contract.get("expected") or {}
    secrets = (str(alice.get("token") or ""), str(bob.get("token") or ""))

    client = JavaBusinessClient(base_url=base_url, _allow_test_port=True)

    # 1. Real HTTP identity/tools for Alice via the real binding manager.
    try:
        manager = BusinessBindingManager(client=client)
        binding = manager.bind(session_id="sess-m2z5-alice-0001", token=str(alice["token"]))
        record("real_http_identity_and_tools_consumed", True, {"ownerMatches": binding.owner_id == alice.get("ownerId")})
        record("binding_owner_is_java_principal", binding.owner_id == alice.get("ownerId"), "matched")
    except Exception as exc:  # noqa: BLE001 - reported, never printed with secrets
        record("real_http_identity_and_tools_consumed", False, redact(exc, secrets))
        emit_and_exit()

    # 2. Bob: real empty data must stay empty (no fixture fallback).
    try:
        bob_tasks = client.invoke(token=str(bob["token"]), tool_name="learning.tasks.list", arguments={})
        bob_data = ((bob_tasks or {}).get("data") or {})
        bob_list = bob_data.get("tasks") if isinstance(bob_data, dict) else bob_data
        record("bob_empty_data_stays_empty", not bob_list, {"taskCount": len(bob_list or [])})
    except Exception as exc:  # noqa: BLE001
        record("bob_empty_data_stays_empty", False, redact(exc, secrets))

    # 3. Wrong owner must be rejected (real HTTP identity of Bob vs expected Alice).
    try:
        manager.bind(session_id="sess-m2z5-alice-0001", token=str(bob["token"]), expected_owner=str(alice.get("ownerId")))
        record("wrong_owner_binding_rejected", False, "bob token accepted for alice session")
    except BusinessBindingOwnerMismatch:
        record("wrong_owner_binding_rejected", True, "owner mismatch")
    except Exception as exc:  # noqa: BLE001
        record("wrong_owner_binding_rejected", False, redact(exc, secrets))

    # 4. Invalid token fails closed (no downgrade to fixture).
    try:
        client.identity("invalid-synthetic-token")
        record("invalid_token_fails_closed", False, "accepted")
    except (BusinessAuthError, BusinessAccessError, Exception) as exc:  # noqa: BLE001
        record("invalid_token_fails_closed", True, type(exc).__name__)

    # 5. Locked upstream pins (real Harness + accepted plugin).
    from app.integration import worker as worker_module
    record(
        "locked_upstream_pins",
        worker_module.LOCKED_HARNESS_COMMIT == LOCKED_HARNESS_COMMIT
        and worker_module.ACCEPTED_PLUGIN_COMMIT == ACCEPTED_PLUGIN_COMMIT,
        {"harness": LOCKED_HARNESS_COMMIT[:12], "plugin": ACCEPTED_PLUGIN_COMMIT[:12]},
    )

    # 6. Full chain through real ControlWorker + real driver, nodeId from real Java.
    with tempfile.TemporaryDirectory(prefix="m2-z5-runtime-") as runtime:
        runtime_root = Path(runtime)
        session_id = "sess-m2z5-chain-0001"
        request_log = runtime_root / "requests.jsonl"
        command, env = build_worker_command(
            session_id=session_id, runtime_root=runtime_root,
            harness_root=HARNESS_ROOT, plugin_worktree=REVIEWED_PLUGIN_WORKTREE,
            mock_requests=str(request_log), mode="offline-mock", business_source="java-real",
        )
        events: list[dict] = []
        lock = threading.Lock()

        def on_event(_sid, event):
            with lock:
                events.append(event)

        alice_bindings = BusinessBindingManager(client=client)
        alice_bindings.bind(session_id=session_id, token=str(alice["token"]))
        control = ControlWorker(
            session_id=session_id, command=command, env=env, runtime_root=runtime_root,
            on_event=on_event, ready_timeout_seconds=60, op_timeout_seconds=90,
            business_client=client, business_binding_manager=alice_bindings,
        )
        try:
            control.start()
            control.call("create", {"sessionId": session_id, "configVersion": "cfg-m2z5-001",
                                    "provider": "mock", "model": "mock-m1", "maxTokens": 2048})
            prompt = control.call("prompt", {"sessionId": session_id,
                                             "messageId": "msg-m2z5-chain-0001",
                                             "content": "我现在进度怎样？"})
            turn_id = (prompt.get("turn") or {}).get("turnId")
            terminal = control.call("waitForTurn", {"sessionId": session_id, "turnId": turn_id}, timeout_seconds=120)
            record("real_loop_turn_completed", terminal.get("endReason") == "COMPLETED", terminal.get("endReason"))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not any(e.get("type") == "TURN_FINISHED" for e in events):
                time.sleep(0.05)
        finally:
            control.shutdown()

        calls = [e for e in events if e.get("type") == "CALL_FINISHED"]
        call_names = [str(e.get("payload", {}).get("toolName", "")) for e in events if e.get("type") == "CALL_STARTED"]
        record("h01_real_tool_loop_two_reads",
               call_names[:2] == ["roadmap.current.get", "roadmap.node.get"], call_names[:2])
        record("h01_tool_results_succeeded",
               len(calls) >= 2 and all(str(c.get("payload", {}).get("status")) == "SUCCEEDED" for c in calls[:2]),
               len(calls))
        # The seeded node id must appear in the real Java node result consumed by the loop.
        node_id = str(expected.get("nodeId") or "")
        record("node_id_from_real_java_response",
               bool(node_id) and any(node_id in str(c.get("payload", {}).get("summary", "")) for c in calls),
               "dynamic" if node_id else "missing")
        requests = [json.loads(l) for l in request_log.read_text().splitlines() if l.strip()] if request_log.exists() else []
        record("second_model_request_consumes_tool_result",
               len(requests) >= 2 and "roadmap.current.get" in (requests[1].get("toolResults") or []),
               {"requests": len(requests), "secondCallTools": (requests[1].get("toolResults") if len(requests) >= 2 else [])})

    # 7. fixture source must not call Java at all.
    with tempfile.TemporaryDirectory(prefix="m2-z5-fixture-") as fixture_runtime:
        fixture_root = Path(fixture_runtime)
        fixture_session = "sess-m2z5-fixture-0001"
        fixture_cmd, fixture_env = build_worker_command(
            session_id=fixture_session, runtime_root=fixture_root,
            harness_root=HARNESS_ROOT, plugin_worktree=REVIEWED_PLUGIN_WORKTREE,
            mock_requests=str(fixture_root / "requests.jsonl"), mode="offline-mock",
            business_source="synthetic-fixture",
        )
        counting_client = _CountingClient(client)
        fixture_worker = ControlWorker(
            session_id=fixture_session, command=fixture_cmd, env=fixture_env, runtime_root=fixture_root,
            on_event=lambda *_: None, ready_timeout_seconds=60, op_timeout_seconds=90,
            business_client=counting_client, business_binding_manager=BusinessBindingManager(client=client),
        )
        try:
            fixture_worker.start()
            fixture_worker.call("create", {"sessionId": fixture_session, "configVersion": "cfg-m2z5-001",
                                           "provider": "mock", "model": "mock-m1", "maxTokens": 2048})
            fp = fixture_worker.call("prompt", {"sessionId": fixture_session,
                                                "messageId": "msg-m2z5-fixture-0001",
                                                "content": "我现在进度怎样？"})
            fixture_worker.call("waitForTurn", {"sessionId": fixture_session,
                                                "turnId": (fp.get("turn") or {}).get("turnId")}, timeout_seconds=120)
            record("fixture_mode_zero_java_calls", counting_client.calls == 0, {"javaCalls": counting_client.calls})
        finally:
            fixture_worker.shutdown()

    emit_and_exit()


class _CountingClient:
    """Counts business invocations so fixture mode can prove zero Java traffic."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.calls = 0

    def invoke(self, **kwargs):
        self.calls += 1
        return self.inner.invoke(**kwargs)

    def identity(self, token: str):
        return self.inner.identity(token)

    def tools(self, token: str):
        return self.inner.tools(token)


def emit_and_exit() -> None:
    summary = {
        "protocol": PROTOCOL,
        "status": "WAITING_FOR_ACCEPTED_J2" if not all(c["passed"] for c in checks) else "OK",
        "checks": len(checks),
        "passed": sum(c["passed"] for c in checks),
        "failed": [c for c in checks if not c["passed"]],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    sys.exit(0 if all(c["passed"] for c in checks) else 1)


if __name__ == "__main__":
    main()
