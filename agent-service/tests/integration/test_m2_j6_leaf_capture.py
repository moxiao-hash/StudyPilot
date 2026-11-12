"""M2-J6: RED tests for bounded real-PIPE capture of leaf subprocesses.

Owner: MiniMax Code.  task_id m2-j6-leaf-capture-minimax-20261112.

Only synthetic leaf Python processes are spawned (no grandchildren), per the
shared contract m2-leaf-capture-contract-20261112.md.  This does NOT authorize
real services, browsers, or the legacy runner.
"""

import os
import sys

import pytest

from .m2_leaf_capture import run_leaf_fixture
from .m2_bounded_capture import BoundedCapture

PYTHON = sys.executable
# ≥512 KiB of output without any newline, per stream.
BULK = b"A" * 524288
MARKER = b"LEAF-MARKER-20261112\n"


def _leaf_bulk(argv_tail: str = "") -> list:
    cmd = [PYTHON, "-c",
           "import sys; sys.stdout.write('A'*524288); sys.stderr.write('B'*524288)"]
    if argv_tail:
        cmd.append(argv_tail)
    return cmd


def _leaf_timeout_marker() -> list:
    return [
        PYTHON, "-c",
        "import sys; sys.stdout.write('LEAF-MARKER-20261112\\n'); "
        "sys.stderr.write('LEAF-MARKER-20261112\\n'); sys.stdout.flush(); "
        "sys.stderr.flush(); import time; time.sleep(60)"
    ]


def test_bulk_no_deadlock_and_counts():
    """Behavior group 1: both streams ≥512KiB, no newline; no PIPE deadlock."""
    res = run_leaf_fixture(_leaf_bulk(), timeout_seconds=5.0, max_bytes=4096)
    assert res["returncode"] == 0
    assert res["timed_out"] is False
    assert res["waited"] is True
    for stream in ("stdout", "stderr"):
        snap = res[stream]
        assert isinstance(snap, dict)
        assert set(snap) == {"data", "total_bytes", "retained_bytes",
                             "dropped_bytes"}
        assert snap["total_bytes"] == 524288
        assert snap["retained_bytes"] == 4096
        assert snap["dropped_bytes"] == 524288 - 4096
        # tail check: last 4096 bytes are the marker byte for that stream
        assert snap["data"] == (b"A" if stream == "stdout" else b"B") * 4096
        assert len(snap["data"]) == 4096


def test_bulk_zero_capacity_and_small_cap():
    """Zero capacity still counts everything; small cap keeps exact tail."""
    res0 = run_leaf_fixture(_leaf_bulk(), timeout_seconds=5.0, max_bytes=0)
    assert res0["stdout"]["total_bytes"] == 524288
    assert res0["stdout"]["retained_bytes"] == 0
    assert res0["stdout"]["dropped_bytes"] == 524288
    assert res0["stderr"]["total_bytes"] == 524288
    assert res0["stdout"]["data"] == b""

    res1 = run_leaf_fixture(_leaf_bulk(), timeout_seconds=5.0, max_bytes=16)
    assert res1["stdout"]["data"] == b"A" * 16
    assert res1["stderr"]["data"] == b"B" * 16


def test_timeout_leaf_marked_and_killed():
    """Behavior group 2: leaf flushes a small marker then sleeps; killed in
    bounds, marker visible, non-zero returncode."""
    res = run_leaf_fixture(_leaf_timeout_marker(), timeout_seconds=1.0,
                           max_bytes=65536)
    assert res["timed_out"] is True
    assert res["waited"] is True
    assert res["returncode"] != 0
    assert b"LEAF-MARKER-20261112" in res["stdout"]["data"]
    assert b"LEAF-MARKER-20261112" in res["stderr"]["data"]


def test_exit0_and_exit7_classification():
    """Behavior group 3: clean exit 0 vs. explicit exit 7; empty outputs."""
    res0 = run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=1.0)
    assert res0["returncode"] == 0
    assert res0["timed_out"] is False
    assert res0["waited"] is True
    assert res0["stdout"]["total_bytes"] == 0
    assert res0["stderr"]["total_bytes"] == 0

    res7 = run_leaf_fixture([PYTHON, "-c", "import sys; sys.exit(7)"],
                            timeout_seconds=1.0)
    assert res7["returncode"] == 7
    assert res7["timed_out"] is False
    assert res7["waited"] is True
    assert res7["stdout"]["total_bytes"] == 0


def test_zero_capacity_empty_output():
    """Zero capacity + empty output: counts stay zero, no crash."""
    res = run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=1.0,
                           max_bytes=0)
    assert res["stdout"]["total_bytes"] == 0
    assert res["stdout"]["retained_bytes"] == 0
    assert res["stdout"]["data"] == b""


class TestParamValidation:
    """Behavior group 4 (partial): startup-time argument validation."""

    def test_empty_argv(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([], timeout_seconds=1.0)

    def test_argv_not_list(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture("python -c pass", timeout_seconds=1.0)

    def test_argv_empty_item(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([PYTHON, ""], timeout_seconds=1.0)

    def test_argv_non_str_item(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([PYTHON, 1], timeout_seconds=1.0)

    def test_timeout_bool(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=True)

    def test_timeout_too_small(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=0.01)

    def test_timeout_too_large(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=6.0)

    def test_max_bytes_bool(self):
        with pytest.raises(TypeError):
            run_leaf_fixture([PYTHON, "-c", "pass"], max_bytes=True)

    def test_max_bytes_negative(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([PYTHON, "-c", "pass"], max_bytes=-1)

    def test_max_bytes_float(self):
        with pytest.raises((TypeError, ValueError)):
            run_leaf_fixture([callable_or_none() if False else PYTHON,
                              "-c", "pass"], max_bytes=10.5)


def callable_or_none():
    return PYTHON


def test_bulk_with_extra_argv_item_tolerated():
    """Extra argv items after -c are passed to the script as sys.argv extras;
    the leaf still completes normally (Popen spawn is unaffected)."""
    res = run_leaf_fixture(_leaf_bulk("extra-arg"), timeout_seconds=5.0,
                           max_bytes=4096)
    assert res["returncode"] == 0
    assert res["waited"] is True


def test_e2e_stream_snapshots_are_dict_contract_shape():
    """stdout/stderr snapshot keys exactly match the BoundedCapture contract."""
    res = run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=1.0)
    assert isinstance(res, dict)
    assert set(res) == {"returncode", "timed_out", "waited", "stdout",
                        "stderr"}
    assert isinstance(res["stdout"], dict)
    assert set(res["stdout"]) == {"data", "total_bytes", "retained_bytes",
                                  "dropped_bytes"}


# ---------------------------------------------------------------------------
# R1 real-world counter-examples (m2-j6-r1-dispatch-20261112-01)
# ---------------------------------------------------------------------------

R1_LEAF = (
    "import os, time\n"
    "os.close(1)\n"      # close stdout
    "os.close(2)\n"      # close stderr
    "time.sleep(5)\n"    # linger without any pipe
)


def test_r1_close_fds_then_sleep_is_timeout_result():
    """Leaf closes fd1/fd2 then sleeps 5s, timeout=0.1: must return a real
    timeout result (timed_out=True, waited=True, rc<0) in-bounds, NOT a
    RuntimeError from over-waiting past the deadline."""
    import time as _t
    t0 = _t.monotonic()
    res = run_leaf_fixture([PYTHON, "-c", R1_LEAF], timeout_seconds=0.1)
    dt = _t.monotonic() - t0
    assert res["timed_out"] is True
    assert res["waited"] is True
    assert res["returncode"] != 0
    # Total bound: timeout + 2s cap from the shared contract.
    assert dt <= 2.1


def test_r1_ambient_argv_not_echoed():
    """The safe RuntimeError for spawn failure must not echo argv or the
    failing command; only the fixed message is surfaced."""
    try:
        run_leaf_fixture(["/no/such/python-xyz-secret-path", "-c", "pass"],
                         timeout_seconds=1.0)
    except RuntimeError as exc:
        msg = str(exc)
        assert "no/such/python" not in msg
        assert "secret-path" not in msg
        assert "-c" not in msg
    else:
        pytest.fail("expected RuntimeError on spawn failure")


def test_r1_exit_before_deadline_not_marked_timeout():
    """A fast leaf that exits before EOF-both-streams must not be flagged
    timed_out merely because wait started near the deadline."""
    res = run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=0.5)
    assert res["timed_out"] is False
    assert res["returncode"] == 0


def test_wait_failure_is_safe_and_owned_child_reaped(monkeypatch):
    import traceback
    from . import m2_leaf_capture as module
    real_spawn = module.subprocess.Popen
    handles = []
    marker = "SYNTHETIC-WAIT-FAULT-MARKER"

    def spawn(*args, **kwargs):
        child = real_spawn(*args, **kwargs)
        handles.append(child)
        real_wait = child.wait
        calls = 0
        def wait(*a, **kw):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError(marker)
            return real_wait(*a, **kw)
        child.wait = wait
        return child

    monkeypatch.setattr(module.subprocess, "Popen", spawn)
    with pytest.raises(RuntimeError) as caught:
        run_leaf_fixture([PYTHON, "-c", "pass"], timeout_seconds=0.2)
    assert marker not in str(caught.value)
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert handles and all(p.returncode is not None for p in handles)
    assert all(p.stdout.closed and p.stderr.closed for p in handles)
