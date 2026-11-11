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
import threading
import time
import uuid
from pathlib import Path

# The Java J2 fixture launches this script directly with no PYTHONPATH and a
# foreign cwd; self-bootstrap the agent-service root so real modules import.
SERVICE_ROOT = Path(__file__).resolve().parents[2]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.integration.business_client import (
    BusinessAccessError,
    BusinessAuthError,
    BusinessClientError,
    BusinessNetworkError,
    BusinessServerError,
    JavaBusinessClient,
)
from app.integration.worker import ACCEPTED_PLUGIN_COMMIT, LOCKED_HARNESS_COMMIT, ControlWorker, build_worker_command
from app.runtime.business_binding import BusinessBindingManager, BusinessBindingOwnerMismatch

PROTOCOL = "m2-http-fixture-v1"
HARNESS_ROOT = "/Users/moxiao/Desktop/Deepseek Harness"
REVIEWED_PLUGIN_WORKTREE = "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek"

# 证据字段级保留（R-Z5-2）：唯一项目运行目录，绝不覆盖历史。
EVIDENCE_PARENT = SERVICE_ROOT.parent / ".studypilot-runtime" / "m2-z5-runs"

checks: list[dict] = []
snapshots: dict = {}


def prepare_evidence_dir() -> Path:
    """Create a unique project-contained run dir; refuse to reuse an existing one."""
    parent = EVIDENCE_PARENT.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / f"run-{uuid.uuid4().hex}"
    target.mkdir(parents=False, exist_ok=False)
    return target


def write_evidence(evidence_dir: Path) -> None:
    """Persist credential-free evidence only (tokens are never included)."""
    total = len(checks)
    passed = sum(c["passed"] for c in checks)
    payload = {
        "protocol": PROTOCOL,
        # The Java J2 fixture requires lowercase "ok" and FAIL on any failure.
        "status": summary_status(total, passed),
        "checks": checks,
        "httpEnvelopes": snapshots.get("envelopes", []),
        "modelRequests": snapshots.get("modelRequests", []),
        "h01Events": snapshots.get("h01Events", []),
        "nodeProof": snapshots.get("nodeProof", {}),
        "coverageGaps": snapshots.get("coverageGaps", []),
    }
    (evidence_dir / "m2-z5-driver-evidence.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )


def summary_status(total: int, passed: int) -> str:
    """'ok' only when every check passed; otherwise 'fail'.

    The Java fixture asserts status == "ok". A failure must be reported as a real
    failure, never disguised as a "waiting for J2" state.
    """
    return "ok" if total > 0 and passed == total else "fail"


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

    def capture(tool_name: str, envelope: dict) -> None:
        """Keep the real HTTP envelope's field shape (never the token)."""
        snapshots.setdefault("envelopes", []).append({
            "tool": tool_name,
            "toolName": envelope.get("toolName"),
            "toolVersion": envelope.get("toolVersion"),
            "hasData": "data" in envelope,
            "dataKind": type(envelope.get("data")).__name__,
            "dataLen": len(envelope.get("data")) if isinstance(envelope.get("data"), (list, dict, str)) else None,
            "truncated": envelope.get("truncated"),
            "actionPresent": "action" in envelope,
            "action": envelope.get("action"),
        })

    # 1. Real HTTP identity/tools for Alice via the real binding manager.
    try:
        manager = BusinessBindingManager(client=client)
        binding = manager.bind(session_id="sess-m2z5-alice-0001", token=str(alice["token"]))
        record("real_http_identity_and_tools_consumed", True, {"ownerMatches": binding.owner_id == alice.get("ownerId")})
        record("binding_owner_is_java_principal", binding.owner_id == alice.get("ownerId"), "matched")
    except Exception as exc:  # noqa: BLE001 - reported, never printed with secrets
        record("real_http_identity_and_tools_consumed", False, redact(exc, secrets))
        emit_and_exit()

    # 2. Bob: real empty data must be a PRESENT `data: []` (strict envelope), no `or {}` masking.
    try:
        bob_tasks = client.invoke(token=str(bob["token"]), tool_name="learning.tasks.list", arguments={})
        capture("learning.tasks.list", bob_tasks)
        bob_ok = (
            isinstance(bob_tasks, dict)
            and "data" in bob_tasks
            and isinstance(bob_tasks.get("data"), list)
            and bob_tasks.get("data") == []
            and bob_tasks.get("toolName") == "learning.tasks.list"
            and bob_tasks.get("action") is None
        )
        record("bob_empty_tasks_data_is_present_empty_list", bob_ok,
               {"hasData": "data" in bob_tasks, "data": bob_tasks.get("data")})
    except Exception as exc:  # noqa: BLE001
        record("bob_empty_tasks_data_is_present_empty_list", False, redact(exc, secrets))

    # 2b. Bob route must be a PRESENT `data: null`; missing/wrong type fails.
    try:
        bob_roadmap = client.invoke(token=str(bob["token"]), tool_name="roadmap.current.get", arguments={})
        capture("roadmap.current.get", bob_roadmap)
        bob_route_ok = (
            isinstance(bob_roadmap, dict)
            and "data" in bob_roadmap
            and bob_roadmap.get("data") is None
            and bob_roadmap.get("toolName") == "roadmap.current.get"
            and bob_roadmap.get("action") is None
        )
        record("bob_route_data_is_present_null", bob_route_ok,
               {"hasData": "data" in bob_roadmap, "data": bob_roadmap.get("data")})
    except Exception as exc:  # noqa: BLE001
        record("bob_route_data_is_present_null", False, redact(exc, secrets))

    # 3. Wrong owner must be rejected (real HTTP identity of Bob vs expected Alice).
    try:
        manager.bind(session_id="sess-m2z5-alice-0001", token=str(bob["token"]), expected_owner=str(alice.get("ownerId")))
        record("wrong_owner_binding_rejected", False, "bob token accepted for alice session")
    except BusinessBindingOwnerMismatch:
        record("wrong_owner_binding_rejected", True, "owner mismatch")
    except Exception as exc:  # noqa: BLE001
        record("wrong_owner_binding_rejected", False, redact(exc, secrets))

    # 4. Invalid token must fail with an AUTH error only. 5xx/network/parse errors are
    #    NOT auth rejections: they must fail this check rather than pass it (R-Z5-1).
    try:
        client.identity("invalid-synthetic-token")
        record("invalid_token_fails_closed", False, "accepted an invalid token")
    except (BusinessAuthError, BusinessAccessError) as exc:
        record("invalid_token_fails_closed", True, {"kind": "auth", "type": type(exc).__name__})
    except BusinessServerError as exc:
        record("invalid_token_fails_closed", False,
               {"kind": "server-error", "type": type(exc).__name__, "detail": redact(exc, secrets)})
    except BusinessNetworkError as exc:
        record("invalid_token_fails_closed", False,
               {"kind": "network", "type": type(exc).__name__, "detail": redact(exc, secrets)})
    except BusinessClientError as exc:
        record("invalid_token_fails_closed", False,
               {"kind": "other-client", "type": type(exc).__name__, "detail": redact(exc, secrets)})
    except Exception as exc:  # noqa: BLE001
        record("invalid_token_fails_closed", False,
               {"kind": "unexpected", "type": type(exc).__name__, "detail": redact(exc, secrets)})

    # 5. Locked upstream pins (real Harness + accepted plugin).
    from app.integration import worker as worker_module
    record(
        "locked_upstream_pins",
        worker_module.LOCKED_HARNESS_COMMIT == LOCKED_HARNESS_COMMIT
        and worker_module.ACCEPTED_PLUGIN_COMMIT == ACCEPTED_PLUGIN_COMMIT,
        {"harness": LOCKED_HARNESS_COMMIT[:12], "plugin": ACCEPTED_PLUGIN_COMMIT[:12]},
    )

    # 6. Full chain through real ControlWorker + real driver, nodeId from real Java.
    #    Evidence lives in a unique project dir (TemporaryDirectory would discard it).
    evidence_dir = prepare_evidence_dir()
    runtime_dir = evidence_dir / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=False)
    try:
        runtime_root = runtime_dir
        session_id = "sess-m2z5-chain-0001"
        request_log = evidence_dir / "model-requests.jsonl"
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

        # Record real tool traffic scoped to Alice so node provenance is tied to
        # Alice's own route, never to Bob's null route.
        tool_args: list[dict] = []
        traced_client = _TracingClient(client, tool_args, account="alice")

        alice_bindings = BusinessBindingManager(client=client)
        alice_bindings.bind(session_id=session_id, token=str(alice["token"]))
        control = ControlWorker(
            session_id=session_id, command=command, env=env, runtime_root=runtime_root,
            on_event=on_event, ready_timeout_seconds=60, op_timeout_seconds=90,
            business_client=traced_client, business_binding_manager=alice_bindings,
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

        started = [e for e in events if e.get("type") == "CALL_STARTED"]
        finished = [e for e in events if e.get("type") == "CALL_FINISHED"]
        call_names = [str(e.get("payload", {}).get("toolName", "")) for e in started]
        snapshots["h01Events"] = [
            {"type": e.get("type"), "sequence": e.get("sequence"), "callId": e.get("callId"),
             "toolName": e.get("payload", {}).get("toolName"),
             "status": e.get("payload", {}).get("status"),
             # Error is credential-free (no tokens/headers); keep it for diagnosis.
             **({"errorCode": (e.get("payload", {}).get("error") or {}).get("code"),
                 "errorMessage": str((e.get("payload", {}).get("error") or {}).get("message", ""))[:300]}
                if e.get("payload", {}).get("error") else {})}
            for e in [*started, *finished]
        ]
        record("h01_real_tool_loop_two_reads",
               call_names[:2] == ["roadmap.current.get", "roadmap.node.get"], call_names[:2])
        record("h01_tool_results_succeeded",
               len(finished) >= 2 and all(str(c.get("payload", {}).get("status")) == "SUCCEEDED" for c in finished[:2]),
               len(finished))

        # nodeId proofs, ALICE-SCOPED (never Bob's null route):
        # (a) Alice's own roadmap.current.get HTTP response carried a real node id;
        # (b) the follow-up roadmap.node.get call actually sent that exact node id.
        node_id = str(expected.get("nodeId") or "")
        alice_proof = _build_node_proof(tool_args, "alice")
        node_call = next((e for e in tool_args if e.get("tool_name") == "roadmap.node.get"), None)
        node_error = ((node_call or {}).get("response") or {}).get("_error")
        snapshots["nodeProof"] = alice_proof
        record("node_id_from_alice_http_response",
               bool(alice_proof["aliceNodeId"]) and alice_proof["aliceNodeId"] == node_id,
               {"aliceNodeId": alice_proof["aliceNodeId"], "seededNodeId": node_id})
        record("node_id_passed_to_followup_tool_from_alice_response",
               alice_proof["ok"] is True,
               {"aliceNodeId": alice_proof["aliceNodeId"], "receivedByJava": alice_proof["followupArg"],
                "followupError": node_error})

        requests = [json.loads(l) for l in request_log.read_text().splitlines() if l.strip()] if request_log.exists() else []
        snapshots["modelRequests"] = [
            {"call": r.get("call"), "messageCount": r.get("messageCount"), "toolResults": r.get("toolResults")}
            for r in requests
        ]
        record("second_model_request_consumes_tool_result",
               len(requests) >= 2 and "roadmap.current.get" in (requests[1].get("toolResults") or []),
               {"requests": len(requests), "secondCallTools": (requests[1].get("toolResults") if len(requests) >= 2 else [])})

        # Field-level evidence: action must be genuinely absent/null on real HTTP.
        record("real_http_action_field_absent_or_null",
               all(s["action"] in (None,) and s["actionPresent"] in (True, False)
                   for s in snapshots.get("envelopes", []) if s["tool"] in
                   ("learning.tasks.list", "roadmap.current.get")),
               [{"tool": s["tool"], "actionPresent": s["actionPresent"], "action": s["action"]}
                for s in snapshots.get("envelopes", [])])

        # 7. fixture source must not call Java at all.
        fixture_root = evidence_dir / "fixture-runtime"
        fixture_root.mkdir(parents=True, exist_ok=False)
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

        # Explicitly record what this synthetic fixture cannot prove.
        snapshots["coverageGaps"] = [
            "5xx upstream failures are not naturally triggerable by the accepted J2 synthetic fixture; covered only by existing unit tests.",
            "truncated=true requires a large real response the fixture does not produce; not fabricated here.",
        ]
        if not alice_proof["ok"] and alice_proof["aliceNodeId"]:
            snapshots["coverageGaps"].append(
                "route->node follow-up did not reach Java with Alice's real node id: the read-only plugin's "
                "fixed mock provider selects the node by displayStatus==='IN_PROGRESS' and falls back to a "
                "hard-coded synthetic id when the freshly enrolled roadmap node is AVAILABLE/LOCKED "
                "(Java RoadmapEnrollmentService.java:196-205 seeds AvailabilityStatus.AVAILABLE; "
                "displayStatus mapping at RoadmapQueryService.java:442-464 only yields IN_PROGRESS for "
                "LearningStatus.IN_PROGRESS). Real Java then 404s '路线节点不存在'. This is an upstream "
                "fixture/plugin limitation, NOT changed here per the card (plugin/Java read-only)."
            )
        snapshots["evidenceDir"] = str(evidence_dir)
        write_evidence(evidence_dir)
        emit_and_exit(evidence_dir)
    except SystemExit:
        write_evidence(evidence_dir)
        raise
    except Exception as exc:  # noqa: BLE001
        record("driver_unexpected_error", False, redact(exc, secrets))
        snapshots["coverageGaps"] = ["driver aborted with an unexpected error (see check detail)"]
        write_evidence(evidence_dir)
        emit_and_exit(evidence_dir)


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


class _TracingClient:
    """Forwards to the real client while recording account-scoped tool traffic.

    Records the arguments AND the returned envelope per account label, so node
    provenance can be tied to the specific account that was actually queried
    (never to an unrelated account's null route). Tokens are never recorded.
    """

    def __init__(self, inner, sink: list[dict], account: str = "") -> None:
        self.inner = inner
        self.sink = sink
        self.account = account

    def invoke(self, *, token, tool_name, arguments=None):
        try:
            envelope = self.inner.invoke(token=token, tool_name=tool_name, arguments=arguments)
        except Exception as exc:  # noqa: BLE001 - record credential-free failure, then re-raise
            self.sink.append({
                "account": self.account,
                "tool_name": tool_name,
                "arguments": dict(arguments or {}),
                "response": {"_error": {"type": type(exc).__name__, "message": str(exc)[:300]}},
            })
            raise
        self.sink.append({
            "account": self.account,
            "tool_name": tool_name,
            "arguments": dict(arguments or {}),
            "response": envelope,
        })
        return envelope

    def identity(self, token: str):
        return self.inner.identity(token)

    def tools(self, token: str):
        return self.inner.tools(token)


def _first_present_node_id(data) -> str | None:
    """Extract a node id from either `stages[].nodes[].id` or `roadmap.nodes[].nodeId`."""
    if not isinstance(data, dict):
        return None
    stages = data.get("stages")
    if isinstance(stages, list):
        for stage in stages:
            for node in (stage or {}).get("nodes") or []:
                if isinstance(node, dict) and node.get("id"):
                    return str(node["id"])
    roadmap = data.get("roadmap")
    if isinstance(roadmap, dict):
        for node in roadmap.get("nodes") or []:
            if isinstance(node, dict) and node.get("nodeId"):
                return str(node["nodeId"])
    return None


def _route_node_id_for_token(sink: list[dict], account: str) -> str | None:
    """The node id carried by THIS account's own roadmap.current.get response."""
    for entry in sink:
        if entry.get("account") == account and entry.get("tool_name") == "roadmap.current.get":
            response = entry.get("response") or {}
            return _first_present_node_id(response.get("data"))
    return None


def _build_node_proof(sink: list[dict], account: str) -> dict:
    """Precisely compare the follow-up node argument against this account's route."""
    route_node = _route_node_id_for_token(sink, account)
    followup = next(
        (e for e in sink if e.get("account") == account and e.get("tool_name") == "roadmap.node.get"),
        None,
    )
    followup_arg = (followup.get("arguments") or {}).get("nodeId") if followup else None
    return {
        "account": account,
        "aliceNodeId": route_node,
        "followupArg": followup_arg,
        "ok": bool(route_node) and followup_arg == route_node,
    }


def emit_and_exit(evidence_dir: Path | None = None) -> None:
    total = len(checks)
    passed = sum(c["passed"] for c in checks)
    summary = {
        "protocol": PROTOCOL,
        "status": summary_status(total, passed),
        "checks": total,
        "passed": passed,
        "evidenceDir": str(evidence_dir) if evidence_dir else None,
        "failed": [c for c in checks if not c["passed"]],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    sys.exit(0 if passed == total and total > 0 else 1)


if __name__ == "__main__":
    main()
