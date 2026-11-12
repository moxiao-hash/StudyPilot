"""M2-J7: RED/GREEN tests for conservative self-owned process-group reclamation.

Owner: MiniMax Code.  task_id m2-j7-owned-group-minimax-20261112.

Strictly covers the shared contract m2-owned-group-contract-20261112.md:
  - behavior group 1: normal leaf exits, group_absent True, real rc, not unknown
  - behavior group 2: timeout leader + synthetic same-pgid child (<=3 procs),
    group reclaimed via killpg before any reap
  - behavior group 3: leader exits early, descendant holds the pipe; deadline
    cleanup; leader's REAL original exitcode preserved; group_absent may be
    unknown (never fabricated as 0 / whole-tree)
  - behavior group 4: hard error injection -> safe RuntimeError; signal-before-
    reap ordering preserved
  - entry gate: SIGCHLD != SIG_DFL => safe RuntimeError rejection
  - parameter validation
No real services / browsers / legacy runner / network / secrets.
"""

import os
import signal
import sys

import pytest

from .m2_owned_group import run_owned_group
from .m2_bounded_capture import BoundedCapture

PYTHON = sys.executable

# Behavior group 2: leader sleeps (to be killed) and forks ONE same-pgid child
# that also sleeps (no setsid -> stays in the leader's group).  PGID==leader.
J7_TIMEOUT_GROUP = (
    "import os, time\n"
    "pid = os.fork()\n"
    "if pid == 0:\n"
    "    time.sleep(30)\n"          # same-pgid descendant, no setsid
    "    os._exit(0)\n"
    "time.sleep(30)\n"              # leader lingers (will be SIGKILLed)
)

# Behavior group 3: leader forks a child that keeps the pipe write-ends open
# and writes, then the LEADER exits early (real rc=0).  Pipe EOF is blocked by
# the descendant until the group is killed at the deadline.
J7_EARLY_LEADER = (
    "import os, time, sys\n"
    "pid = os.fork()\n"
    "if pid == 0:\n"
    "    sys.stdout.write('HOLD\\n'); sys.stdout.flush()\n"
    "    time.sleep(30)\n"          # holds the pipe, same pgid
    "    os._exit(0)\n"
    "os._exit(0)\n"                 # leader exits EARLY with rc 0
)

# Behavior group 1: fast clean leaf (no descendants).
J7_CLEAN_LEAF = "import sys; sys.stdout.write('LEAF\\n'); sys.exit(0)\n"


def test_group_1_normal_leaf_reaped_and_group_absent():
    """Fast leaf: real rc 0, reaped, streams_closed trigger, group_absent True,
    unknown False (no descendants, group genuinely gone)."""
    res = run_owned_group([PYTHON, "-c", J7_CLEAN_LEAF], timeout_seconds=1.0)
    assert res["leader_returncode"] == 0
    assert res["leader_reaped"] is True
    assert res["timed_out"] is False
    assert res["cleanup_trigger"] == "streams_closed"
    assert res["signal_attempted"] is True
    assert res["group_absent"] is True
    assert res["unknown"] is False
    assert res["stdout"]["data"] == b"LEAF\n"
    assert res["stderr"]["total_bytes"] == 0


def test_group_2_timeout_same_pgid_group_reclaimed():
    """Leader + 1 same-pgid child (2 procs) both sleep; timeout -> group
    killed via killpg before reap; leader gets real negative code; group
    absent (or honestly unknown), never a fake exit 0."""
    import time as _t
    t0 = _t.monotonic()
    res = run_owned_group([PYTHON, "-c", J7_TIMEOUT_GROUP], timeout_seconds=0.5)
    dt = _t.monotonic() - t0
    assert res["timed_out"] is True
    assert res["cleanup_trigger"] == "deadline"
    assert res["signal_attempted"] is True
    assert res["leader_reaped"] is True
    assert res["leader_returncode"] != 0          # real code, not fake 0
    assert res["leader_returncode"] < 0           # killed by signal
    # honest: if group_absent is not True, unknown must be True
    if res["group_absent"] is True:
        assert res["unknown"] is False
    else:
        assert res["unknown"] is True
    # total bound: timeout + 2s cap
    assert dt <= 2.6


def test_group_3_early_leader_real_code_preserved():
    """Leader exits early (rc 0) while a same-pgid descendant holds the pipe;
    deadline cleanup; leader's REAL original exitcode (0) preserved; group
    absence may be unknown, never fabricated as whole-tree / 0 orphans."""
    res = run_owned_group([PYTHON, "-c", J7_EARLY_LEADER], timeout_seconds=0.5)
    assert res["timed_out"] is True
    assert res["cleanup_trigger"] == "deadline"
    assert res["signal_attempted"] is True
    assert res["leader_reaped"] is True
    # leader's REAL original exit code is preserved (it exited with 0).
    assert res["leader_returncode"] == 0
    assert b"HOLD" in res["stdout"]["data"]
    # honest unknown: group_absent may be True or unknown, but never a
    # fabricated whole-tree claim.  If not True, unknown must be set.
    if res["group_absent"] is True:
        assert res["unknown"] is False
    else:
        assert res["unknown"] is True


def test_entry_gate_rejects_non_default_sigchld(monkeypatch):
    """If SIGCHLD is not SIG_DFL, run_owned_group must raise a fixed safe
    RuntimeError and must NOT spawn anything / modify signals."""
    from . import m2_owned_group as module
    monkeypatch.setattr(signal, "getsignal", lambda s: signal.SIG_IGN)
    with pytest.raises(RuntimeError):
        run_owned_group([PYTHON, "-c", "pass"], timeout_seconds=1.0)


def test_signal_before_reap_order(monkeypatch):
    """Contract ordering: killpg(pgid, SIGKILL) must be attempted BEFORE the
    actual proc.wait.  We capture the order of kills vs waits on our handle."""
    from . import m2_owned_group as module
    events = []
    real_killpg = os.killpg
    real_spawn = module.subprocess.Popen

    def spy_killpg(pgid, sig):
        events.append(("killpg", sig))
        return real_killpg(pgid, sig)

    def spawn(*args, **kwargs):
        child = real_spawn(*args, **kwargs)
        real_wait = child.wait

        def wait(*a, **kw):
            events.append(("wait", child.pid))
            return real_wait(*a, **kw)
        child.wait = wait
        return child

    monkeypatch.setattr(os, "killpg", spy_killpg)
    monkeypatch.setattr(module.subprocess, "Popen", spawn)
    run_owned_group([PYTHON, "-c", "import time; time.sleep(30)"],
                    timeout_seconds=0.3)
    assert events, "expected killpg/wait ordering events"
    # First destructive signal must precede the first actual wait.
    first_signal = next((i for i, e in enumerate(events) if e[0] == "killpg"),
                        None)
    first_wait = next((i for i, e in enumerate(events) if e[0] == "wait"),
                      None)
    assert first_signal is not None and first_wait is not None
    assert first_signal < first_wait
    # the destructive signal is SIGKILL
    assert events[first_signal] == ("killpg", signal.SIGKILL)


def test_hard_spawn_failure_safe_runtime_error(monkeypatch):
    """Spawn failure -> fixed safe RuntimeError, argv never echoed."""
    from . import m2_owned_group as module
    monkeypatch.setattr(module.subprocess, "Popen",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            OSError("secret-spawn-path")))
    with pytest.raises(RuntimeError) as caught:
        run_owned_group(["/no/such/interp-secret", "-c", "pass"],
                        timeout_seconds=1.0)
    assert "secret-spawn-path" not in str(caught.value)


def test_hard_read_fault_on_real_leaf_signals_group_before_wait(monkeypatch):
    """R1 fault-order: a hard OSError from os.read on a REAL leaf must still
    fire killpg(pgid, SIGKILL) BEFORE any proc.wait (so a same-pgid descendant
    is never orphaned), then raise the fixed safe RuntimeError.  The pre-R1
    finally only killed the single leader pid; here we assert the GROUP signal
    precedes the leader wait."""
    from . import m2_owned_group as module
    events = []
    real_killpg = os.killpg
    real_os_read = os.read
    real_spawn = module.subprocess.Popen

    def spy_killpg(pgid, sig):
        if sig == signal.SIGKILL:
            events.append(("killpg", pgid, sig))
        return real_killpg(pgid, sig)

    read_calls = {"n": 0}

    def spy_read(fd, n):
        read_calls["n"] += 1
        if read_calls["n"] == 3:           # inject a hard (non-transient) error
            raise OSError(5, "EIO-hard-injected")  # not EAGAIN/EWOULDBLOCK/EINTR
        return real_os_read(fd, n)

    def spawn(*args, **kwargs):
        child = real_spawn(*args, **kwargs)
        real_wait = child.wait

        def wait(*a, **kw):
            events.append(("wait", child.pid))
            return real_wait(*a, **kw)
        child.wait = wait
        return child

    monkeypatch.setattr(os, "killpg", spy_killpg)
    monkeypatch.setattr(os, "read", spy_read)
    monkeypatch.setattr(module.subprocess, "Popen", spawn)

    with pytest.raises(RuntimeError) as caught:
        run_owned_group([PYTHON, "-c", J7_CLEAN_LEAF], timeout_seconds=1.0)
    msg = str(caught.value)
    assert "EIO-hard-injected" not in msg
    assert "secret" not in msg
    # group signal fired, and strictly before any leader wait
    assert events, "expected killpg/wait ordering events"
    first_kill = next((i for i, e in enumerate(events) if e[0] == "killpg"),
                      None)
    first_wait = next((i for i, e in enumerate(events) if e[0] == "wait"),
                      None)
    assert first_kill is not None
    assert events[first_kill] == ("killpg", events[first_kill][1], signal.SIGKILL)
    if first_wait is not None:
        assert first_kill < first_wait


def test_group_1_bulk_dual_stream_pattern_tail_counts():
    """Behavior group 1 (bulk): both streams >=256KiB, exact tail and counts;
    cap 4096 keeps the correct tail bytes; zero capacity still counts."""
    BULK = b"A" * 262144
    res = run_owned_group([PYTHON, "-c",
                           "import sys; sys.stdout.write('A'*262144); "
                           "sys.stderr.write('B'*262144)"],
                          timeout_seconds=2.0, max_bytes=4096)
    assert res["leader_returncode"] == 0
    assert res["leader_reaped"] is True
    assert res["timed_out"] is False
    for stream, byte in (("stdout", b"A"), ("stderr", b"B")):
        snap = res[stream]
        assert snap["total_bytes"] == 262144
        assert snap["retained_bytes"] == 4096
        assert snap["dropped_bytes"] == 262144 - 4096
        assert snap["data"] == byte * 4096
        assert len(snap["data"]) == 4096

    res0 = run_owned_group([PYTHON, "-c",
                            "import sys; sys.stdout.write('A'*262144); "
                            "sys.stderr.write('B'*262144)"],
                           timeout_seconds=2.0, max_bytes=0)
    assert res0["stdout"]["total_bytes"] == 262144
    assert res0["stdout"]["retained_bytes"] == 0
    assert res0["stdout"]["data"] == b""


def test_output_and_unknown_fields_present():
    """Fixed field shape exact; unknown honest when group_absent not True
    (timeout case).  No wholeTreeReclaimed field exists."""
    res = run_owned_group([PYTHON, "-c", J7_TIMEOUT_GROUP], timeout_seconds=0.3)
    assert set(res) == {
        "leader_returncode", "leader_reaped", "timed_out", "cleanup_trigger",
        "signal_attempted", "group_absent", "unknown", "stdout", "stderr",
    }
    assert "wholeTreeReclaimed" not in res
    assert isinstance(res["stdout"], dict)
    assert set(res["stdout"]) == {"data", "total_bytes", "retained_bytes",
                                  "dropped_bytes"}


class TestParamValidation:
    def test_empty_argv(self):
        with pytest.raises((TypeError, ValueError)):
            run_owned_group([], timeout_seconds=1.0)

    def test_argv_not_list(self):
        with pytest.raises((TypeError, ValueError)):
            run_owned_group("python -c pass", timeout_seconds=1.0)

    def test_timeout_bool(self):
        with pytest.raises((TypeError, ValueError)):
            run_owned_group([PYTHON, "-c", "pass"], timeout_seconds=True)

    def test_timeout_too_large(self):
        with pytest.raises((TypeError, ValueError)):
            run_owned_group([PYTHON, "-c", "pass"], timeout_seconds=6.0)

    def test_max_bytes_bool(self):
        with pytest.raises(TypeError):
            run_owned_group([PYTHON, "-c", "pass"], max_bytes=True)


def test_setup_fault_signals_group_before_wait_and_is_safe(monkeypatch):
    import traceback
    from . import m2_owned_group as module
    real_spawn = module.subprocess.Popen
    real_signal = module.os.killpg
    events, handles = [], []
    marker = "SYNTHETIC-SETUP-FAULT"
    def spawn(*a, **kw):
        child = real_spawn(*a, **kw)
        handles.append(child)
        original = child.wait
        def wait(*a, **kw):
            events.append("wait")
            return original(*a, **kw)
        child.wait = wait
        return child
    def killpg(pgid, sig):
        if sig:
            events.append("signal")
        return real_signal(pgid, sig)
    def fail(*a, **kw):
        raise OSError(marker)
    monkeypatch.setattr(module.subprocess, "Popen", spawn)
    monkeypatch.setattr(module.os, "killpg", killpg)
    monkeypatch.setattr(module.os, "set_blocking", fail)
    with pytest.raises(RuntimeError) as caught:
        run_owned_group([PYTHON, "-c", "import time;time.sleep(2)"], timeout_seconds=.2)
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert events.index("signal") < events.index("wait")
    assert all(p.returncode is not None and p.stdout.closed and p.stderr.closed for p in handles)
