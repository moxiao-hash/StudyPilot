"""M2-J7: conservative self-owned process-group reclamation experiment — v2 (R1).

Owner: MiniMax Code.  task_id m2-j7-owned-group-minimax-20261112.
branch codex/harness-m2-j7-owned-group; base a6d60428f77bad6da93a8b2e8b0d3e6f376640a1.

R1 fixes (review of 2acae8c — Codex rework m2-j7-r1-dispatch-20261112-01):
  - pgid is registered AT SPAWN as proc.pid (expected_pgid); a successful
    spawn always has a real group to reclaim.
  - UNIFIED cleanup path: one helper `_ensure_group_signaled()` fires
    killpg(expected_pgid, SIGKILL) at most once, strictly BEFORE the first
    proc.wait.  Both the normal flow and EVERY fault path (hard read error,
    hard setup error) go through it, so a crashing child/descendant can never
    be left behind by the finally block (which previously only killed the
    single leader pid).
  - `wait_started` guard: once we actually begin reaping (proc.wait), no
    further destructive group signal is ever sent (avoids pgid-reuse risk
    after reap).
  - Hard read / setup errors still raise fixed RuntimeError `from None`,
    never echoing argv/output/underlying exception.

Scope (shared contract m2-owned-group-contract-20261112.md) unchanged:
  - run_owned_group(argv, *, timeout_seconds=1.0, max_bytes=65536) -> dict
  - Entry gate: signal.getsignal(SIGCHLD) MUST be SIG_DFL; any other handler
    or SIG_IGN is a fixed safe rejection.  Global signal config is never
    modified.  Single-threaded, no external waiter.
  - Exactly ONE subprocess.Popen(shell=False, stdin=DEVNULL,
    stdout=PIPE, stderr=PIPE, start_new_session=True) -> a directly-held
    leader whose PGID == leader pid.  Live Popen object kept; no `with`.
  - Drain both PIPE streams (J5 BoundedCapture, fixed non-blocking chunk,
    selectors) until BOTH EOF or the results deadline.
  - Destructive killpg(pgid, SIGKILL) BEFORE any proc.wait; ESRCH recorded.
    signal_attempted True once attempted.  Only AFTER all destructive signals
    do we actually bounded-wait the leader (real code / leader_reaped).
  - THEN read-only os.killpg(pgid, 0) poll to the SAME absolute cleanup
    boundary: ESRCH -> True, present -> False, perm/unknown -> None.  ECHILD
    is NOT used as group-absence (D6 sketch rejected).
  - unknown == True whenever (not leader_reaped) OR (group_absent is not True).
    No wholeTreeReclaimed / orphan-0 / fake-exit-0 conclusions.
  - This is NOT a D6 ctypes/waitid sketch: ECHILD != group-absence, P_PGID is
    never an option, no ctypes ABI authorized.
"""

from __future__ import annotations

import errno
import os
import selectors
import signal
import subprocess
import time

from .m2_bounded_capture import BoundedCapture
from .m2_group_observer import observe_owned_group

__all__ = ["run_owned_group"]

_CHUNK = 65536            # fixed-size drain chunk per stream
_MIN_TIMEOUT = 0.05
_MAX_TIMEOUT = 5.0
_MAX_BYTES = 65536
_CLEANUP_BUDGET = 2.0     # total extra budget beyond timeout_seconds (<=2s cap)
_TRANSIENT = frozenset({errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR})

# J8 optional diagnostic: the D7 observer spends ps timeouts (1.0s) + J6 cleanup
# (0.5s); reserve that much global cleanup budget before starting one read-only
# ps.  Never extends the original deadline+2s total bound.
_OBSERVE_RESERVE = 1.55

# Fixed four-field "unknown" observation, mirroring D7's _unknown().
_OBSERVE_UNKNOWN = {
    "status": "unknown",
    "member_count": None,
    "live_count": None,
    "zombie_count": None,
}


def _validated_observation(value):
    if type(value) is not dict or set(value) != set(_OBSERVE_UNKNOWN):
        return dict(_OBSERVE_UNKNOWN)
    names = ("member_count", "live_count", "zombie_count")
    if value["status"] == "unknown":
        return dict(_OBSERVE_UNKNOWN)
    if value["status"] != "observed":
        return dict(_OBSERVE_UNKNOWN)
    if any(type(value[name]) is not int or value[name] < 0 for name in names):
        return dict(_OBSERVE_UNKNOWN)
    if (value["member_count"] <= 0
            or value["member_count"] != value["live_count"] + value["zombie_count"]):
        return dict(_OBSERVE_UNKNOWN)
    return dict(value)


def _validate(argv, timeout_seconds, max_bytes):
    if not isinstance(argv, list):
        raise TypeError("argv must be a list, not shell string")
    if not argv:
        raise ValueError("argv must be non-empty")
    for item in argv:
        if not isinstance(item, str):
            raise TypeError("argv items must be str")
        if item == "":
            raise ValueError("argv items must be non-empty str")
    if isinstance(timeout_seconds, bool) or not isinstance(
            timeout_seconds, (int, float)):
        raise TypeError("timeout_seconds must be a finite number")
    if not _MIN_TIMEOUT <= timeout_seconds <= _MAX_TIMEOUT:
        raise ValueError(
            f"timeout_seconds must be in [{_MIN_TIMEOUT}, {_MAX_TIMEOUT}]")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise TypeError("max_bytes must be an int")
    if not 0 <= max_bytes <= _MAX_BYTES:
        raise ValueError(f"max_bytes must be in [0, {_MAX_BYTES}]")


def _spawn(argv):
    """Popen with start_new_session=True; no argv/echo on failure."""
    try:
        return subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except Exception:
        raise RuntimeError(
            "m2_owned_group: spawn failed; no result") from None


def _signal_group_once(state) -> None:
    """Destructive killpg(SIGKILL) to OUR OWN exact pgid, at most once, and
    strictly BEFORE any proc.wait (guard on state['wait_started']).

    Unified cleanup: called from the normal flow AND every fault path, so a
    crashing child/descendant is never left behind (pre-R1 finally only killed
    the single leader pid).  ESRCH/EPERM are recorded, never echoed.
    """
    if state["signal_attempted"]:
        return
    if state["wait_started"]:
        return
    pgid = state["expected_pgid"]
    if pgid is None:
        return
    state["signal_attempted"] = True
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        pass


def _harvest_leader(proc: subprocess.Popen, state, hard_deadline: float) -> int:
    """Real wait on OUR OWN handle within a hard bound; no fake results."""
    state["wait_started"] = True          # guard: no more group signals
    try:
        return proc.wait(timeout=max(hard_deadline - time.monotonic(), 0.0))
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "m2_owned_group: actual wait exceeded bound; no fake result"
        ) from None
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            return proc.wait(timeout=max(hard_deadline - time.monotonic(), 0.0))
        except Exception:
            raise RuntimeError(
                "m2_owned_group: actual wait failed; no fake result"
            ) from None


def _probe_group_absent(pgid: int, cleanup_deadline: float):
    """Read-only os.killpg(pgid, 0) poll to the SAME absolute boundary.

    True (ESRCH ever seen), False (group still present at boundary), or None
    (permission/unknown).  ECHILD is NOT used as group-absence.
    """
    last = None
    while True:
        rem = cleanup_deadline - time.monotonic()
        if rem <= 0:
            return last
        try:
            os.killpg(pgid, 0)
            last = False
        except ProcessLookupError:
            return True
        except OSError:
            return None
        time.sleep(min(0.02, rem))


def run_owned_group(argv: list, *, timeout_seconds: float = 1.0,
                    max_bytes: int = 65536,
                    observe_after_cleanup: bool = False) -> dict:
    """Spawn ONE self-owned-group leader, drain both PIPEs, conservatively
    reclaim the group (signal-before-reap, unified across all paths), report
    fixed-fields only (no fake conclusions).

    observe_after_cleanup (default False, J8 optional diagnostic): when True
    and ONLY after all destructive group signals have landed and the leader
    was actually waited (reaped), run the D7 read-only observer ONCE against
    the saved pgid using the already-verified observe_owned_group.  It sends
    NO new signal to the target and never changes signal-before-firstwait.  If
    the remaining global cleanup budget is < _OBSERVE_RESERVE, the observer is
    NOT started and a fixed four-field unknown observation is returned.  The
    original leader_returncode/reaped/timed_out/signal_attempted/group_absent/
    unknown fields are NEVER overwritten by this diagnostic; live_count 0 does
    NOT claim groupAbsent True.  When False (default), behavior is 100%
    unchanged: no ps is called and no group_observation field is emitted.
    """
    _validate(argv, timeout_seconds, max_bytes)
    if isinstance(observe_after_cleanup, int) and not isinstance(
            observe_after_cleanup, bool):
        raise TypeError("observe_after_cleanup must be a bool")
    if not isinstance(observe_after_cleanup, bool):
        raise TypeError("observe_after_cleanup must be a bool")

    # Entry gate: SIGCHLD MUST be default.  Safe rejection; never modify global
    # signal configuration.
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise RuntimeError(
            "m2_owned_group: SIGCHLD not default; safe rejection") from None

    out_cap = BoundedCapture(max_bytes)
    err_cap = BoundedCapture(max_bytes)
    proc = None
    selector = None
    state = {
        "expected_pgid": None,   # registered at spawn (== proc.pid)
        "signal_attempted": False,
        "wait_started": False,
    }
    timed_out = False
    cleanup_trigger = None
    leader_reaped = False
    leader_returncode = None
    start = time.monotonic()
    deadline = start + timeout_seconds          # results deadline
    cleanup_deadline = deadline + _CLEANUP_BUDGET  # absolute total bound

    def remaining_until(target: float) -> float:
        return target - time.monotonic()

    try:
        proc = _spawn(argv)
        # Register expected_pgid AT SPAWN: a successful spawn always has a real
        # group (PGID == leader pid) to reclaim, even on later fault paths.
        state["expected_pgid"] = proc.pid
        pgid = state["expected_pgid"]
        stdout_fd = proc.stdout.fileno()
        stderr_fd = proc.stderr.fileno()
        os.set_blocking(stdout_fd, False)
        os.set_blocking(stderr_fd, False)
        selector = selectors.DefaultSelector()
        selector.register(stdout_fd, selectors.EVENT_READ, "stdout")
        selector.register(stderr_fd, selectors.EVENT_READ, "stderr")
        fds_open = {stdout_fd, stderr_fd}

        # Drain until BOTH EOF or results deadline.
        while fds_open:
            rem = remaining_until(deadline)
            if rem <= 0:
                timed_out = True
                cleanup_trigger = "deadline"
                break
            for key, _mask in selector.select(rem):
                fd = key.fileobj
                stream = key.data
                try:
                    chunk = os.read(fd, _CHUNK)
                except BlockingIOError:
                    continue
                except OSError as exc:
                    if exc.errno in _TRANSIENT:
                        continue
                    # Hard read error is NOT EOF: unified cleanup (group
                    # signal BEFORE reap), then fixed safe failure.
                    _signal_group_once(state)
                    raise RuntimeError(
                        "m2_owned_group: read failed; no fake result"
                    ) from None
                if chunk:
                    (out_cap if stream == "stdout" else err_cap).feed(chunk)
                else:
                    selector.unregister(fd)
                    fds_open.discard(fd)
        else:
            cleanup_trigger = "streams_closed"

        if selector is not None:
            selector.close()
            selector = None
        for stream in (proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass

        # Destructive group signal BEFORE the first actual wait.
        _signal_group_once(state)

        # Only NOW perform the actual bounded wait on the leader.
        leader_returncode = _harvest_leader(proc, state, cleanup_deadline)
        leader_reaped = True

        # When the optional diagnostic is enabled, tighten the read-only
        # killpg(0) probe to cleanup_deadline - _OBSERVE_RESERVE so one ps has
        # budget remaining.  The absolute total bound never exceeds
        # cleanup_deadline (deadline+2s).
        absence_deadline = (cleanup_deadline - _OBSERVE_RESERVE
                            if observe_after_cleanup else cleanup_deadline)
        group_absent = _probe_group_absent(pgid, absence_deadline)

        # J8 optional diagnostic: read-only observation ONLY after the leader
        # was actually waited (reaped) and all destructive signals have landed.
        # Reserve _OBSERVE_RESERVE of global cleanup budget; if insufficient,
        # return a fixed unknown observation without starting ps.  Never extends
        # the original deadline+2s total bound.
        group_observation = None
        if observe_after_cleanup:
            rem = cleanup_deadline - time.monotonic()
            if rem < _OBSERVE_RESERVE:
                group_observation = dict(_OBSERVE_UNKNOWN)
            else:
                try:
                    group_observation = observe_owned_group(pgid)
                except Exception:
                    group_observation = dict(_OBSERVE_UNKNOWN)
                group_observation = _validated_observation(group_observation)
    except Exception:
        # Unified cleanup on ANY fault path incl. hard read/setup: ensure the
        # owned group was signaled BEFORE we ever reap (wait_started stays
        # False unless a real wait began).
        _signal_group_once(state)
        raise RuntimeError("m2_owned_group: execution failed; no result") from None
    finally:
        # Also protect cancellation/BaseException paths before any wait.
        _signal_group_once(state)
        # Close pipes/selector; ONLY best-effort single-leader reap if we never
        # harvested a result.  The GROUP signal already ran via the unified
        # path above, so descendants are not left behind.
        if selector is not None:
            try:
                selector.close()
            except OSError:
                pass
        if proc is not None:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None and not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass
            if not leader_reaped and leader_returncode is None:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    state["wait_started"] = True
                    proc.wait(timeout=max(
                        min(remaining_until(cleanup_deadline), 0.2), 0.0))
                except Exception:
                    pass

    if leader_returncode is None or not leader_reaped:
        raise RuntimeError(
            "m2_owned_group: no actual wait result; no fake result") from None

    # unknown: honest whenever not reaped or group_absent is not exactly True.
    unknown = (not leader_reaped) or (group_absent is not True)

    result = {
        "leader_returncode": int(leader_returncode),
        "leader_reaped": bool(leader_reaped),
        "timed_out": bool(timed_out),
        "cleanup_trigger": cleanup_trigger,
        "signal_attempted": bool(state["signal_attempted"]),
        "group_absent": group_absent,       # True | False | None
        "unknown": bool(unknown),
        "stdout": out_cap.snapshot(),
        "stderr": err_cap.snapshot(),
    }
    # Only emit group_observation when the optional diagnostic actually ran;
    # default False keeps the original fixed field set exactly unchanged.
    if observe_after_cleanup and group_observation is not None:
        result["group_observation"] = group_observation
    return result
