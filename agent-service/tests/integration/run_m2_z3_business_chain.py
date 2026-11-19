#!/usr/bin/env python3
"""M2-Z3 complete synthetic business chain (no real model / Java / DB / Key).

Runs the REAL locked DeepSeek Harness CLI, the accepted M2-D1 plugin bundle,
the real worker_driver.mjs Cordis service, and the real Python ControlWorker
stdio bridge. A synthetic Java-shaped service answers business RPC over NDJSON.
The fixed mock provider must make a SECOND (and THIRD) real AgentLoop model
request that consumes the run-unique nodeId returned by that run's Java tool result.

Usage (from agent-service, with PYTHONPATH=$PWD):
  python tests/integration/run_m2_z3_business_chain.py <fresh-or-empty-evidence-dir>

Exit 0 only when every check passes. An existing NON-EMPTY evidence directory is
refused before any file is written, so historical evidence bytes are never changed.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.integration.worker import ControlWorker, build_worker_command, LOCKED_HARNESS_COMMIT, ACCEPTED_PLUGIN_COMMIT
from app.runtime.business_binding import SessionBusinessBinding
from app.runtime.business_binding import BusinessBindingManager

HARNESS_ROOT = "/Users/moxiao/Desktop/Deepseek Harness"
REVIEWED_PLUGIN_WORKTREE = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger")
REVIEWED_PLUGIN_COMMIT = "edc94ffa3f1d6a4b3357d25f764320a956dfe11f"
SESSION_ID = "sess-m2-z3-chain-0001"
CONFIG_VERSION = "cfg-m2-z3-001"
SYNTHETIC_TOKEN = "synthetic-business-token-m2z3"
# 每次运行生成独有合成 nodeId，杜绝固定 sentinel 冒充“动态工具结果”。
NODE_ID = f"node-m2-z3-{uuid.uuid4().hex[:16]}"

checks: list[dict] = []


def record(name: str, ok: bool, observed) -> None:
    checks.append({"name": name, "passed": bool(ok), "observed": observed})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {observed}", flush=True)


def git_head(repo: str) -> str:
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def git_dirty(repo: str, pathspec: str | None = None, untracked: str = "all") -> str:
    args = ["git", "-C", repo, "status", "--porcelain", f"--untracked-files={untracked}"]
    if pathspec:
        args += ["--", pathspec]
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip()


class SyntheticJavaStub:
    """Mimics the fixed Java business client with real AgentToolInvocationResponse shapes."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.responses: list[dict] = []
        self.failure_mode: str | None = None

    def invoke(self, *, token: str, tool_name: str, arguments: dict) -> dict:
        self.calls.append({"token": token, "tool_name": tool_name, "arguments": arguments})
        if self.failure_mode == "unauthorized":
            from app.integration.business_client import BusinessAuthError
            raise BusinessAuthError("synthetic 401 unauthorized")
        if self.failure_mode == "server_error":
            from app.integration.business_client import BusinessServerError
            raise BusinessServerError("synthetic Java 500")
        if tool_name == "roadmap.current.get":
            data = {"roadmap": {
                "title": "Java 后端学习路线（M2-Z3 合成）",
                "completedRequired": 3,
                "totalRequired": 8,
                "nodes": [{
                    "nodeId": NODE_ID, "code": "JAVA-04", "title": "Spring Boot 基础",
                    "status": "IN_PROGRESS", "displayStatus": "进行中",
                }],
            }}
        elif tool_name == "roadmap.node.get":
            data = {
                "nodeId": arguments.get("nodeId") or NODE_ID,
                "code": "JAVA-04", "title": "Spring Boot 基础",
                "objective": "掌握 Spring Boot 自动配置与分层",
                "prerequisites": ["JAVA-01"], "estimatedMinutes": 90,
            }
        else:
            data = {"tasks": [{"taskId": "task-m2-z3-001", "title": "完成 Spring Boot 练习", "status": "TODO", "estimatedMinutes": 30}]}
        response = {"toolName": tool_name, "toolVersion": 7, "data": data, "truncated": False, "action": None}
        self.responses.append(response)
        return response


def prepare_evidence_dir(raw: str | None) -> Path:
    """Never reuse an existing non-empty evidence directory; fail before any write."""
    if raw is None:
        return Path(tempfile.mkdtemp(prefix="m2-z3-chain-"))
    target = Path(raw).resolve()
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            print(f"REFUSE: evidence directory is non-empty or not a directory: {target}", file=sys.stderr)
            sys.exit(3)
        return target
    try:
        target.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        if any(target.iterdir()):
            print(f"REFUSE: evidence directory was created concurrently and is non-empty: {target}", file=sys.stderr)
            sys.exit(3)
    return target


def main() -> None:
    evidence_dir = prepare_evidence_dir(sys.argv[1] if len(sys.argv) > 1 else None)

    # 1. Exact accepted upstream versions + clean source trees.
    record("harness_exact_pin", git_head(HARNESS_ROOT) == LOCKED_HARNESS_COMMIT, LOCKED_HARNESS_COMMIT[:12])
    record("plugin_exact_pin", git_head(str(REVIEWED_PLUGIN_WORKTREE)) == REVIEWED_PLUGIN_COMMIT
           and ACCEPTED_PLUGIN_COMMIT == REVIEWED_PLUGIN_COMMIT, REVIEWED_PLUGIN_COMMIT[:12])
    harness_tracked_dirty = git_dirty(HARNESS_ROOT, untracked="no")
    # The locked Harness checkout carries unrelated untracked evidence artifacts;
    # only reviewed TRACKED source modifications would violate the exact pin.
    record("harness_tracked_source_clean", harness_tracked_dirty == "", harness_tracked_dirty or "no tracked modifications")
    record("plugin_subtree_clean", git_dirty(str(REVIEWED_PLUGIN_WORKTREE), "agent-plugins/studypilot") == "", "clean")
    missing = [p for p in (
        Path(HARNESS_ROOT) / "apps/cli/lib/bin.js",
        REVIEWED_PLUGIN_WORKTREE / "agent-plugins/studypilot/package.json",
        REVIEWED_PLUGIN_WORKTREE / "agent-plugins/studypilot/tests/fixtures/mock-provider.ts",
        REVIEWED_PLUGIN_WORKTREE / "agent-plugins/studypilot/cordis.patch.yml",
    ) if not p.exists()]
    record("required_dependencies_present", not missing, [str(p) for p in missing])

    with tempfile.TemporaryDirectory(prefix="m2-z3-runtime-") as runtime:
        runtime_root = Path(runtime)
        request_log = evidence_dir / "mock-requests.jsonl"
        events: list[dict] = []
        event_lock = threading.Lock()

        command, env = build_worker_command(
            session_id=SESSION_ID, runtime_root=runtime_root,
            harness_root=HARNESS_ROOT, plugin_worktree=str(REVIEWED_PLUGIN_WORKTREE),
            mock_requests=str(request_log), mode="offline-mock", business_source="java-real",
        )
        record("trusted_generated_profile_business_source", env.get("STUDYPILOT_BUSINESS_SOURCE") == "java-real", "java-real")
        profile_patch = (runtime_root / SESSION_ID / "home/profiles/m1z1/cordis.patch.yml").read_text()
        record("control_row_consumes_trusted_source", "businessSource: java-real" in profile_patch
               and "- id: studypilot-control" in profile_patch, "configured")
        link = runtime_root / SESSION_ID / "home/profiles/m1z1/node_modules/@studypilot/m1-control"
        record("profile_links_reviewed_m2_deepseek_path", link.is_symlink() and
               link.resolve() == (REVIEWED_PLUGIN_WORKTREE / "agent-plugins/studypilot").resolve(), str(link.resolve()))

        def on_event(sid, e):
            with event_lock:
                events.append(e)

        java = SyntheticJavaStub()
        binding = SessionBusinessBinding(SESSION_ID, "alice", SYNTHETIC_TOKEN, time.time(), 1)
        bindings = SimpleNamespace(get=lambda sid: binding if sid == SESSION_ID else None)
        worker = ControlWorker(
            session_id=SESSION_ID, command=command, env=env, runtime_root=runtime_root,
            on_event=on_event,
            ready_timeout_seconds=45, op_timeout_seconds=60,
            business_client=java, business_binding_manager=bindings,
        )
        try:
            ready = worker.start()
            record("real_worker_ready", ready.get("type") == "ready", ready.get("driver"))
            created = worker.call("create", {"sessionId": SESSION_ID, "configVersion": CONFIG_VERSION,
                                             "provider": "mock", "model": "mock-m1", "maxTokens": 2048})
            record("real_control_create_accepted", created.get("status") == "ACCEPTED", created.get("status"))
            prompt_result = worker.call("prompt", {"sessionId": SESSION_ID,
                                                   "messageId": "msg-m2-z3-chain-0001",
                                                   "content": "我现在进度怎样？"})
            turn_id = (prompt_result.get("turn") or {}).get("turnId")
            record("real_control_prompt_accepted", prompt_result.get("status") == "ACCEPTED" and bool(turn_id), turn_id)
            terminal = worker.call("waitForTurn", {"sessionId": SESSION_ID, "turnId": turn_id}, timeout_seconds=90)
            record("real_turn_completed", terminal.get("endReason") == "COMPLETED" and terminal.get("ok") is True, terminal)
            # Allow the driver's backlog/live event delivery to settle.
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not any(e.get("type") == "TURN_FINISHED" for e in events):
                time.sleep(0.05)
        finally:
            worker.shutdown()

        # 2. Real model request ledger: first call selects a tool, later calls consume its result.
        requests = [json.loads(line) for line in request_log.read_text().splitlines() if line.strip()] if request_log.exists() else []
        record("real_model_request_count_at_least_three", len(requests) >= 3, len(requests))
        record("second_model_request_consumes_real_tool_result",
               len(requests) >= 2 and "roadmap.current.get" in (requests[1].get("toolResults") or []),
               [r.get("toolResults") for r in requests])
        record("third_model_request_consumes_node_result",
               len(requests) >= 3 and "roadmap.node.get" in (requests[2].get("toolResults") or []),
               requests[2].get("toolResults") if len(requests) >= 3 else [])

        # 3. Tool ledger + Java envelope association (dynamic nodeId).
        record("java_rpc_calls_are_two_read_tools",
               [c["tool_name"] for c in java.calls] == ["roadmap.current.get", "roadmap.node.get"],
               [c["tool_name"] for c in java.calls])
        record("java_rpc_used_bound_business_token",
               all(c["token"] == SYNTHETIC_TOKEN for c in java.calls), "all matched")
        started = [e for e in events if e.get("type") == "CALL_STARTED"]
        finished = [e for e in events if e.get("type") == "CALL_FINISHED"]
        first_roadmap = java.responses[0] if java.responses else {}
        returned_node_id = (((first_roadmap.get("data") or {}).get("roadmap") or {}).get("nodes") or [{}])[0].get("nodeId")
        second_call_node = next((c["arguments"].get("nodeId") for c in java.calls
                                 if c["tool_name"] == "roadmap.node.get"), None)
        record("run_unique_node_id_is_not_a_fixed_sentinel",
               isinstance(returned_node_id, str) and returned_node_id == NODE_ID
               and returned_node_id != "node-m2-z3-dynamic-7319" and len(returned_node_id) > 20,
               returned_node_id)
        record("second_model_request_uses_dynamic_node_id_from_this_run_result",
               second_call_node == returned_node_id == NODE_ID
               and any(NODE_ID in str(e.get("payload", {}).get("summary", "")) for e in finished),
               {"returned": returned_node_id, "usedBySecondCall": second_call_node})
        record("h01_call_started_and_finished_no_duplicates",
               len(started) == 2 and len(finished) == 2 and all(str(e.get("payload", {}).get("status")) == "SUCCEEDED" for e in finished),
               [e.get("payload", {}).get("toolName") for e in started])
        record("h01_tool_result_is_java_envelope",
               any("toolVersion" in str(e.get("payload", {}).get("summary", "")) for e in finished), "envelope present")
        answers = [str(e.get("payload", {}).get("content", "")) for e in events if e.get("type") == "ASSISTANT_MESSAGE"]
        record("final_answer_cites_real_java_fields",
               any("3/8" in a and "90" in a and "M2-Z3 合成" in a and "Spring Boot 基础" in a for a in answers),
               answers[-1][:160] if answers else "")

        # 4. fixture mode must NOT trigger Java RPC, and java-real without binding fails closed.
        java_fixture = SyntheticJavaStub()
        fixture_id = "sess-m2-z3-fixture-0001"
        fixture_cmd, fixture_env = build_worker_command(
            session_id=fixture_id, runtime_root=runtime_root,
            harness_root=HARNESS_ROOT, plugin_worktree=str(REVIEWED_PLUGIN_WORKTREE),
            mock_requests=str(evidence_dir / "fixture-requests.jsonl"),
            mode="offline-mock", business_source="synthetic-fixture")
        fixture_worker = ControlWorker(session_id=fixture_id, command=fixture_cmd, env=fixture_env,
                                       runtime_root=runtime_root, on_event=lambda sid, e: None,
                                       ready_timeout_seconds=45, op_timeout_seconds=60,
                                       business_client=java_fixture,
                                       business_binding_manager=SimpleNamespace(get=lambda sid: None))
        try:
            fixture_worker.start()
            fixture_worker.call("create", {"sessionId": fixture_id, "configVersion": CONFIG_VERSION,
                                           "provider": "mock", "model": "mock-m1", "maxTokens": 2048})
            fp = fixture_worker.call("prompt", {"sessionId": fixture_id,
                                                "messageId": "msg-m2-z3-fixture-0001",
                                                "content": "我现在进度怎样？"})
            ft = fixture_worker.call("waitForTurn", {"sessionId": fixture_id,
                                                     "turnId": (fp.get("turn") or {}).get("turnId")}, timeout_seconds=90)
            record("fixture_turn_completed_without_java_rpc",
                   ft.get("endReason") == "COMPLETED" and java_fixture.calls == [], ft)
        finally:
            fixture_worker.shutdown()

        orphan = SyntheticJavaStub()
        orphan_bindings = SimpleNamespace(get=lambda sid: None)
        orphan_worker = ControlWorker(session_id="sess-orphan", command=["unused"], env={},
                                      business_client=orphan, business_binding_manager=orphan_bindings)
        written: list[dict] = []
        orphan_worker._proc = MagicMock()
        orphan_worker._proc.stdin = MagicMock()
        orphan_worker._proc.stdin.write = lambda line: written.append(json.loads(line))
        orphan_worker._handle_business_request({"type": "business_request", "requestId": "no-binding",
                                                "toolName": "roadmap.current.get", "arguments": {}})
        deadline = time.monotonic() + 1
        while not written and time.monotonic() < deadline:
            time.sleep(0.01)
        record("java_real_without_binding_fails_closed",
               bool(written) and written[0].get("ok") is False and orphan.calls == [],
               written[0] if written else None)

        # 5. Unknown source, wrong pin, and dirty reviewed plugin must be rejected before any process.
        from app.runtime.errors import UpstreamFailed
        try:
            build_worker_command(session_id="sess-invalid", runtime_root=runtime_root,
                                 harness_root=HARNESS_ROOT, plugin_worktree=str(REVIEWED_PLUGIN_WORKTREE),
                                 mock_requests=str(evidence_dir / "invalid.jsonl"),
                                 mode="offline-mock", business_source="untrusted-source")
            record("unknown_business_source_rejected", False, "accepted")
        except (UpstreamFailed, ValueError) as exc:
            record("unknown_business_source_rejected", True, type(exc).__name__)

        original_head = None
        try:
            from app.integration import worker as worker_module
            original_head = worker_module.ACCEPTED_PLUGIN_COMMIT
            worker_module.ACCEPTED_PLUGIN_COMMIT = "0" * 40
            build_worker_command(session_id="sess-wrong-pin", runtime_root=runtime_root,
                                 harness_root=HARNESS_ROOT, plugin_worktree=str(REVIEWED_PLUGIN_WORKTREE),
                                 mock_requests=str(evidence_dir / "wrong-pin.jsonl"),
                                 mode="offline-mock", business_source="java-real")
            record("wrong_plugin_pin_rejected", False, "accepted")
        except UpstreamFailed as exc:
            record("wrong_plugin_pin_rejected", True, str(exc)[:100])
        finally:
            if original_head is not None:
                worker_module.ACCEPTED_PLUGIN_COMMIT = original_head

        missing_dep = tempfile.mkdtemp(prefix="m2-z3-missing-dep-")
        try:
            build_worker_command(session_id="sess-missing", runtime_root=Path(missing_dep),
                                 harness_root=HARNESS_ROOT, plugin_worktree=missing_dep,
                                 mock_requests=str(Path(missing_dep) / "m.jsonl"),
                                 mode="offline-mock", business_source="java-real")
            record("missing_reviewed_dependency_rejected", False, "accepted")
        except UpstreamFailed as exc:
            record("missing_reviewed_dependency_rejected", True, str(exc)[:100])

        evidence = {
            "taskId": "m2-z3-pinned-business-integration-zcode-20261110",
            "harnessCommit": LOCKED_HARNESS_COMMIT,
            "pluginCommit": REVIEWED_PLUGIN_COMMIT,
            "pluginWorktree": str(REVIEWED_PLUGIN_WORKTREE),
            "pythonSha": git_head(str(Path(__file__).resolve().parents[3])),
            "businessSource": "java-real",
            "runUniqueNodeId": NODE_ID,
            "evidenceDir": str(evidence_dir),
            "checks": checks,
            "realModelRequests": requests,
            "javaRpcCalls": java.calls,
            "javaResponses": java.responses,
            "projectedEvents": events,
            "scope": "synthetic-only: original Harness CLI + accepted plugin + real driver + Python ControlWorker + synthetic Java stub",
        }
        (evidence_dir / "m2-z3-chain-evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"checks": len(checks), "passed": sum(c["passed"] for c in checks),
                          "failed": [c for c in checks if not c["passed"]]}, ensure_ascii=False, indent=2))
        sys.exit(0 if all(c["passed"] for c in checks) else 1)


if __name__ == "__main__":
    main()
