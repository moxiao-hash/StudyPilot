"""M2-K7: RED/GREEN tests for synthetic leaf result assembly.

Owner: Kimi Code.  task_id m2-k7-fixture-assembly-kimi-20261112.

Only synthetic leaf Python processes are spawned via sys.executable -c (no
grandchildren, no services/browsers/JS/legacy runner).  This module composes
J6 run_leaf_fixture (read-only capture) and K6 parse_fixture_result
(read-only parse); it reuses J6's kill/wait and never spawns any extra process
or thread.

Contract: m2-fixture-assembly-contract-20261112.md
"""

import json
import sys

import pytest

from .m2_fixture_assembly import run_checked_leaf

PYTHON = sys.executable


def _full_ok(checks=None, **extra):
    checks = checks or {"boot": True, "wire": True}
    n = sum(1 for v in checks.values() if v)
    doc = {"checks": checks, "passed": n, "total": len(checks), "status": "ok"}
    doc.update(extra)
    return doc


def _full_fail(checks=None, **extra):
    checks = checks or {"boot": True, "wire": False}
    n = sum(1 for v in checks.values() if v)
    doc = {"checks": checks, "passed": n, "total": len(checks), "status": "fail"}
    doc.update(extra)
    return doc


def _leaf_print(payload: bytes, exit_code: int = 0,
                stderr: bytes = b"") -> list:
    code = (
        "import sys; "
        "sys.stdout.buffer.write(" + repr(payload) + "); "
        "sys.stdout.flush(); "
    )
    if stderr:
        code += (
            "sys.stderr.buffer.write(" + repr(stderr) + "); "
            "sys.stderr.flush(); "
        )
    if exit_code:
        code += "sys.exit(" + str(int(exit_code)) + ")"
    return [PYTHON, "-c", code]


# ---------------------------------------------------------------------------
# Behavior group 1: clean success — ok/fail preserved exactly
# ---------------------------------------------------------------------------

def test_ok_pretty_json_exit0_preserves_checks_and_extras():
    doc = _full_ok(boot=True, wire=True, extra_field=42)
    raw = json.dumps(doc, indent=2).encode("utf-8")
    res = run_checked_leaf(_leaf_print(raw), timeout_seconds=2.0)
    assert set(res) == {"report", "returncode", "waited", "stdout_bytes",
                        "stderr_bytes"}
    assert res["returncode"] == 0
    assert res["waited"] is True
    assert res["report"] == doc
    assert res["report"]["checks"] == {"boot": True, "wire": True}
    assert res["report"]["extra_field"] == 42
    assert res["stdout_bytes"] == len(raw)
    assert res["stderr_bytes"] == 0


def test_legal_fail_exit1_preserved_not_success():
    doc = _full_fail(boot=True, wire=False)
    raw = json.dumps(doc).encode("utf-8")
    res = run_checked_leaf(_leaf_print(raw, exit_code=1), timeout_seconds=2.0)
    assert res["returncode"] == 1
    assert res["report"]["status"] == "fail"
    assert res["report"]["checks"] == {"boot": True, "wire": False}


# ---------------------------------------------------------------------------
# Behavior group 2: anomalies are rejected (never faked success)
# ---------------------------------------------------------------------------

def test_invalid_json_rejected():
    with pytest.raises(RuntimeError):
        run_checked_leaf(_leaf_print(b"this is not json"), timeout_seconds=2.0)


def test_prefix_log_before_json_rejected():
    doc = _full_ok()
    raw = b"some log line\n" + json.dumps(doc).encode("utf-8")
    with pytest.raises(RuntimeError):
        run_checked_leaf(_leaf_print(raw), timeout_seconds=2.0)


def test_timeout_leaf_rejected():
    with pytest.raises(RuntimeError):
        run_checked_leaf([
            PYTHON, "-c",
            "import time; time.sleep(60)"
        ], timeout_seconds=0.3)


def test_exit7_with_ok_json_rejected():
    raw = json.dumps(_full_ok()).encode("utf-8")
    with pytest.raises(RuntimeError):
        run_checked_leaf(_leaf_print(raw, exit_code=7), timeout_seconds=2.0)


def test_exit0_with_fail_json_rejected():
    raw = json.dumps(_full_fail()).encode("utf-8")
    with pytest.raises(RuntimeError):
        run_checked_leaf(_leaf_print(raw, exit_code=0), timeout_seconds=2.0)


def test_exit1_with_ok_json_rejected():
    raw = json.dumps(_full_ok()).encode("utf-8")
    with pytest.raises(RuntimeError):
        run_checked_leaf(_leaf_print(raw, exit_code=1), timeout_seconds=2.0)


# ---------------------------------------------------------------------------
# Behavior group 3: truncation — required counter-example
#   small max_bytes makes the captured tail exactly a complete valid JSON,
#   but dropped_bytes > 0 (a leading log was dropped) -> MUST be rejected.
# ---------------------------------------------------------------------------

def test_truncated_tail_complete_json_still_rejected():
    json_doc = json.dumps(_full_ok()).encode("utf-8")
    raw = b"LEADING-LOG-LINE\n" + json_doc
    # max_bytes == len(json_doc): tail is exactly the complete JSON, but the
    # leading log line is dropped -> dropped_bytes > 0.
    with pytest.raises(RuntimeError):
        run_checked_leaf(
            _leaf_print(raw), timeout_seconds=2.0,
            max_bytes=len(json_doc))


# ---------------------------------------------------------------------------
# Behavior group 4: stderr is an independent count only
#   huge stderr does not affect a complete stdout JSON success; the stderr
#   count is correct and no raw stderr is ever returned.
# ---------------------------------------------------------------------------

def test_large_stderr_does_not_break_success():
    ok = json.dumps(_full_ok()).encode("utf-8")
    big_err = b"E" * 100000
    res = run_checked_leaf(
        _leaf_print(ok, stderr=big_err), timeout_seconds=2.0,
        max_bytes=65536)
    assert res["returncode"] == 0
    assert res["report"]["status"] == "ok"
    # stderr was truncated by the shared cap, but its total is counted.
    assert res["stderr_bytes"] == 100000
    # Raw stderr is never returned; only the fixed success keys exist.
    assert "stderr" not in res
    assert set(res) == {"report", "returncode", "waited", "stdout_bytes",
                        "stderr_bytes"}


# ---------------------------------------------------------------------------
# Behavior group 5: anomaly messages do not leak stdout / argv
# ---------------------------------------------------------------------------

def test_anomaly_message_does_not_leak_secret_or_argv():
    secret = b"SECRET-TOKEN-XYZ-12345 not json"
    try:
        run_checked_leaf(_leaf_print(secret), timeout_seconds=2.0)
    except RuntimeError as exc:
        msg = str(exc)
        assert "SECRET-TOKEN-XYZ-12345" not in msg
        assert "-c" not in msg
        assert "sys.executable" not in msg
    else:
        pytest.fail("expected RuntimeError on invalid fixture")


# ---------------------------------------------------------------------------
# Behavior group 6: input validation propagates as-is (not swallowed)
# ---------------------------------------------------------------------------

def test_empty_argv_propagates_validation():
    with pytest.raises((TypeError, ValueError)):
        run_checked_leaf([], timeout_seconds=1.0)


def test_argv_not_list_propagates_validation():
    with pytest.raises((TypeError, ValueError)):
        run_checked_leaf("python -c pass", timeout_seconds=1.0)
