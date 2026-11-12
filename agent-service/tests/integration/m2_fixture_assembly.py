"""
M2-K7 合成叶子结果装配组件 (run_checked_leaf) — v1.

Owner: Kimi Code.  task_id m2-k7-fixture-assembly-kimi-20261112.
Single Owner of this file: Kimi Code.

This is a brand-new, non-overlapping component.  It ONLY composes the
read-only modules:
  - J6 run_leaf_fixture  (real-PIPE bounded capture of one synthetic leaf)
  - K6 parse_fixture_result (in-memory strict JSON report parser)
It does NOT re-implement capture or JSON validation, and it does NOT change
the three already-verified modules.  Semantics are synthetic-leaf assembly
only; it wires into no legacy runner / JS / real service.

Contract: m2-fixture-assembly-contract-20261112.md
  - run_checked_leaf(argv, *, timeout_seconds=1.0, max_bytes=65536) -> dict
  - First call J6 to actually capture the leaf.
  - Only when J6 reports waited is exactly True, returncode is an exact int,
    timed_out is exactly False, AND stdout dropped_bytes == 0 do we parse the
    complete stdout (a truncated tail is never parsed as complete).
  - stderr is only an independent count; it is never used as JSON input and is
    never returned or logged.
  - After K6 validates the full result, only two consistent reports may be
    returned:
        returncode == 0 and status == "ok"
        returncode == 1 and status == "fail"
    A legal 'fail' is preserved intact (never treated as success).  returncode
    == 7 is rejected even if stdout decodes to a valid ok; exit0+fail and
    exit1+ok are likewise rejected.
  - Success returns fixed keys:
        report: parsed dict (checks + extra fields preserved)
        returncode: int
        waited: True
        stdout_bytes: int
        stderr_bytes: int
    The report content is not promised redacted; it must never be logged
    directly.  Tests use synthetic data only.  No wholeTreeReclaimed field.
  - Anomalies raise a fixed safe RuntimeError (from None): stdout / argv / the
    original exception never enter the message or traceback.  timeout,
    truncation (dropped_bytes > 0), invalid JSON, and exit-code inconsistency
    are all rejected; no fake default checks or success are fabricated.
  - Input validation is delegated to J6: its TypeError/ValueError are raised as
    is (fixed safe messages).  A programming error in calling this module is
    never silently swallowed.
  - Only synthetic leaf processes are spawned via our own handle; J6 owns
    kill/wait.  No threads / network / business services / browsers.
"""

from __future__ import annotations

from .m2_leaf_capture import run_leaf_fixture
from .m2_fixture_result import parse_fixture_result

__all__ = ("run_checked_leaf",)

# Fixed, safe messages only — never echo stdout / argv / original exception.
_MSG_RESULT_NOT_WAITED = "fixture run did not complete a real wait"
_MSG_RESULT_TIMEOUT = "fixture run timed out"
_MSG_STDOUT_TRUNCATED = "fixture stdout was truncated; not a complete result"
_MSG_STDERR_ONLY = "fixture stdout missing; stderr is not a result"
_MSG_INVALID_FIXTURE = "invalid fixture result"
_MSG_EXIT_MISMATCH = "exit code inconsistent with report status"


def run_checked_leaf(argv: list, *, timeout_seconds: float = 1.0,
                     max_bytes: int = 65536) -> dict:
    # Delegate all input validation to J6 (its TypeError/ValueError raise as is).
    cap = run_leaf_fixture(
        argv, timeout_seconds=timeout_seconds, max_bytes=max_bytes)

    waited = cap.get("waited")
    timed_out = cap.get("timed_out")
    returncode = cap.get("returncode")
    stdout = cap.get("stdout")
    stderr = cap.get("stderr")

    # Precise guard: a real, completed, non-timed-out wait with an exact int rc.
    if waited is not True or timed_out is not False or type(returncode) is not int:
        raise RuntimeError(_MSG_RESULT_NOT_WAITED) from None
    if timed_out:  # defensive, already covered above
        raise RuntimeError(_MSG_RESULT_TIMEOUT) from None

    if not isinstance(stdout, dict):
        raise RuntimeError(_MSG_STDERR_ONLY) from None
    stdout_bytes = int(stdout.get("total_bytes", 0))

    # A truncated tail must never be treated as a complete result.  When the
    # captured stdout dropped any bytes, parsing is skipped and the run is
    # rejected — even if the retained tail happens to be a complete valid JSON.
    if int(stdout.get("dropped_bytes", 0)) != 0:
        raise RuntimeError(_MSG_STDOUT_TRUNCATED) from None

    raw = stdout.get("data")
    if not isinstance(raw, bytes) or len(raw) == 0:
        raise RuntimeError(_MSG_STDERR_ONLY) from None

    # stderr is an independent count only; never parsed as JSON, never returned.
    stderr_bytes = int(stderr.get("total_bytes", 0)) if isinstance(
        stderr, dict) else 0

    try:
        report = parse_fixture_result(raw)
    except (ValueError, TypeError):
        raise RuntimeError(_MSG_INVALID_FIXTURE) from None

    status = report.get("status")
    # Only the two consistent (exit, status) pairs are accepted.
    if returncode == 0 and status == "ok":
        pass
    elif returncode == 1 and status == "fail":
        pass
    else:
        raise RuntimeError(_MSG_EXIT_MISMATCH) from None

    return {
        "report": report,
        "returncode": int(returncode),
        "waited": True,
        "stdout_bytes": stdout_bytes,
        "stderr_bytes": stderr_bytes,
    }
