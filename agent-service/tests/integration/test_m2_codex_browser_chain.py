"""M2 Codex isolated browser chain unit & contract tests (RED -> GREEN)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from tests.integration.run_m2_codex_browser_child import (
    FORBIDDEN_PORTS,
    correlate_b1_b2_evidence,
    run_stdin_group_helper,
)
from tests.integration.run_m2_codex_browser_parent import pick_isolated_loopback_ports


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_pick_isolated_loopback_ports_excludes_forbidden_and_returns_distinct():
    web_port, agent_port = pick_isolated_loopback_ports()
    assert isinstance(web_port, int) and web_port > 0
    assert isinstance(agent_port, int) and agent_port > 0
    assert web_port != agent_port
    assert web_port not in FORBIDDEN_PORTS
    assert agent_port not in FORBIDDEN_PORTS


def test_run_stdin_group_helper_passes_stdin_and_validates_result():
    script = (
        "import json, sys; "
        "data = json.loads(sys.stdin.read()); "
        "out = {'status': 'ok', 'passed': 1, 'total': 1, "
        "'checks': {'echo_ok': data.get('ping') == 'pong'}, "
        "'observed': {'len': len(data.get('ping', ''))}}; "
        "print(json.dumps(out))"
    )
    res = run_stdin_group_helper(
        [sys.executable, "-c", script],
        stdin_bytes=b'{"ping":"pong"}',
        timeout_seconds=5.0,
    )
    assert res["leader_reaped"] is True
    assert res["group_absent"] is True
    assert res["unknown"] is False
    assert res["report"]["status"] == "ok"
    assert res["report"]["checks"]["echo_ok"] is True


def test_correlate_b1_b2_evidence_accepts_matching_hashes_and_rejects_mismatches():
    node_id = "studypilot-java-ai-v2-java-environment-first-program"
    node_hash = _sha256(node_id)
    alice_c1 = "call-mock-0001"
    alice_c2 = "call-mock-0002"
    alice_c3 = "call-mock-0004"
    bob_c1 = "call-mock-0001"

    alice_events = [
        {"type": "CALL_STARTED", "callId": f"call-{alice_c1}", "payload": {"toolName": "roadmap.current.get"}},
        {"type": "CALL_FINISHED", "callId": f"call-{alice_c1}", "payload": {"toolName": "roadmap.current.get", "status": "SUCCEEDED"}},
        {"type": "CALL_STARTED", "callId": f"call-{alice_c2}", "payload": {"toolName": "roadmap.node.get"}},
        {"type": "CALL_FINISHED", "callId": f"call-{alice_c2}", "payload": {"toolName": "roadmap.node.get", "status": "SUCCEEDED"}},
        {"type": "TURN_FINISHED", "payload": {"endReason": "COMPLETED"}},
        {"type": "CALL_STARTED", "callId": f"call-{alice_c3}", "payload": {"toolName": "learning.tasks.list"}},
        {"type": "CALL_FINISHED", "callId": f"call-{alice_c3}", "payload": {"toolName": "learning.tasks.list", "status": "SUCCEEDED"}},
        {"type": "TURN_FINISHED", "payload": {"endReason": "COMPLETED"}},
        {"type": "TURN_FINISHED", "payload": {"endReason": "COMPLETED"}},
        {"type": "TURN_FINISHED", "payload": {"endReason": "CANCELLED"}},
    ]
    bob_events = [
        {"type": "CALL_STARTED", "callId": f"call-{bob_c1}", "payload": {"toolName": "roadmap.current.get"}},
        {"type": "CALL_FINISHED", "callId": bob_c1, "payload": {"toolName": "roadmap.current.get", "status": "SUCCEEDED"}},
        {"type": "TURN_FINISHED", "payload": {"endReason": "COMPLETED"}},
    ]
    mock_requests = [
        {
            "call": 1,
            "toolResults": [],
            "messageCount": 1,
            "toolEvidenceSchemaVersion": 1,
            "toolEvidence": [],
        },
        {
            "call": 2,
            "toolResults": ["roadmap.current.get"],
            "messageCount": 3,
            "toolEvidenceSchemaVersion": 1,
            "toolEvidence": [
                {
                    "callIdSha256": _sha256(alice_c1),
                    "toolName": "roadmap.current.get",
                    "argumentsSha256": _sha256("{}"),
                    "resultState": "matched",
                    "resultTextSha256": _sha256("roadmap-json"),
                    "selectedNodeIdSha256": node_hash,
                    "nodeIdArgumentSha256": None,
                    "dataIsNull": False,
                }
            ],
        },
        {
            "call": 3,
            "toolResults": ["roadmap.current.get", "roadmap.node.get"],
            "messageCount": 5,
            "toolEvidenceSchemaVersion": 1,
            "toolEvidence": [
                {
                    "callIdSha256": _sha256(alice_c1),
                    "toolName": "roadmap.current.get",
                    "argumentsSha256": _sha256("{}"),
                    "resultState": "matched",
                    "resultTextSha256": _sha256("roadmap-json"),
                    "selectedNodeIdSha256": node_hash,
                    "nodeIdArgumentSha256": None,
                    "dataIsNull": False,
                },
                {
                    "callIdSha256": _sha256(alice_c2),
                    "toolName": "roadmap.node.get",
                    "argumentsSha256": _sha256(json.dumps({"nodeId": node_id})),
                    "resultState": "matched",
                    "resultTextSha256": _sha256("node-json"),
                    "selectedNodeIdSha256": None,
                    "nodeIdArgumentSha256": node_hash,
                    "dataIsNull": False,
                },
            ],
        },
        {
            "call": 5,
            "toolResults": ["learning.tasks.list"],
            "messageCount": 9,
            "toolEvidenceSchemaVersion": 1,
            "toolEvidence": [
                {
                    "callIdSha256": _sha256(alice_c3),
                    "toolName": "learning.tasks.list",
                    "argumentsSha256": _sha256("{}"),
                    "resultState": "matched",
                    "resultTextSha256": _sha256("tasks-json"),
                    "selectedNodeIdSha256": None,
                    "nodeIdArgumentSha256": None,
                    "dataIsNull": False,
                }
            ],
        },
        {
            "call": 2,
            "toolResults": ["roadmap.current.get"],
            "messageCount": 3,
            "toolEvidenceSchemaVersion": 1,
            "toolEvidence": [
                {
                    "callIdSha256": _sha256(bob_c1),
                    "toolName": "roadmap.current.get",
                    "argumentsSha256": _sha256("{}"),
                    "resultState": "matched",
                    "resultTextSha256": _sha256("bob-null-roadmap"),
                    "selectedNodeIdSha256": None,
                    "nodeIdArgumentSha256": None,
                    "dataIsNull": True,
                }
            ],
        },
    ]

    ok_result = correlate_b1_b2_evidence(
        expected_node_id=node_id,
        alice_events=alice_events,
        bob_events=bob_events,
        mock_requests=mock_requests,
    )
    assert ok_result["all_passed"] is True
    assert all(ok_result["checks"].values())

    # Tamper with nodeIdArgumentSha256 -> must fail closed
    tampered = json.loads(json.dumps(mock_requests))
    tampered[2]["toolEvidence"][1]["nodeIdArgumentSha256"] = _sha256("wrong-node-id")
    bad_result = correlate_b1_b2_evidence(
        expected_node_id=node_id,
        alice_events=alice_events,
        bob_events=bob_events,
        mock_requests=tampered,
    )
    assert bad_result["all_passed"] is False
    assert bad_result["checks"]["b1_model_evidence_links_java_node_and_calls"] is False

    # Add raw lastUserText -> must fail closed
    leaked = json.loads(json.dumps(mock_requests))
    leaked[0]["lastUserText"] = "raw user prompt"
    leak_result = correlate_b1_b2_evidence(
        expected_node_id=node_id,
        alice_events=alice_events,
        bob_events=bob_events,
        mock_requests=leaked,
    )
    assert leak_result["all_passed"] is False
    assert leak_result["checks"]["model_log_redacts_last_user_text"] is False
