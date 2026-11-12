"""M2-J7: conservative self-owned process-group reclamation experiment — v1.

Owner: MiniMax Code.  task_id m2-j7-owned-group-minimax-20261112.
branch codex/harness-m2-j7-owned-group; base a6d60428f77bad6da93a8b2e8b0d3e6f376640a1.

This module is NEW and NON-OVERLAPPING with J5/J6/K6/K7.  J5 BoundedCapture
and J6 run_leaf_fixture are imported READ-ONLY and reused as-is; their
internals (incl. J6's Popen, which has no group-ownership semantics) are NOT
modified.  This is deliberately NOT a D6 ctypes/waitid sketch: ECHILD is never
treated as group-absence, P_PGID is never passed as an option, and no ctypes
ABI is authorized.

Scope (shared contract m2-owned-group-contract-20261112.md):
  - run_owned_group(argv, *, timeout_seconds=1.0, max_bytes=65536) -> dict
  - Entry gate: signal.getsignal(SIGCHLD) MUST be SIG_DFL; any other handler
    or SIG_IGN is a fixed safe rejection.  Global signal config is never
    modified.  This experiment is single-threaded with no external waiter.
  - Exactly ONE subprocess.Popen(shell=False, stdin=DEVNULL,
    stdout=PIPE, stderr=PIPE, start_new_session=True) -> a directly-held
    leader whose PGID == leader pid.  The live Popen object is kept; no
    `with` context manager (which would implicitly wait on exit).
  - Identity is preserved by the lifetime of the freshly-created group and the
    not-yet-reaped leader.  We never call proc.poll/is_running/waitpid on the
    leader before sending the destructive group signal; only this call reaps,
    via its own handle.
  - Drain both PIPE streams (J5 BoundedCapture, fixed non-blocking chunk,
    selectors) until BOTH reach EOF or the results deadline is hit.
  - All destructive killpg(pgid, SIGKILL) MUST occur while the leader is still
    NOT reaped (before any proc.wait).  ESRCH is recorded, never treated as a
    success nor as a fake reclamation.  signal_attempted is True once we
    attempt killpg.
  - Only AFTER every destructive signal is sent do we perform the actual
    bounded wait on the leader (real code / leader_reaped).  We never send a
    destructive group signal again after reaping (avoids pgid reuse risk).
  - THEN a read-only os.killpg(pgid, 0) poll, bounded to the SAME absolute
    cleanup boundary: ESRCH -> group_absent True; success -> False;
    permission/unknown -> None.  ECHILD is NOT used as group-absence.  This
    post-wait observation is NOT a stable birth identity and NOT a proof of
    whole-tree reclamation; pgid reuse can cause a conservative False/None.
  - unknown == True whenever (not leader_reaped) OR (group_absent is not True).
    No wholeTreeReclaimed / orphan-0 / fake-exit-0 conclusions are ever made.
  - On hard read / spawn / wait errors: fixed RuntimeError raised `from None`,
    never echoing argv, output, or the underlying exception.  The finally block
    only closes pipes/selector and does a single bounded best-effort reap of
    the leader (proc.kill, single pid — NOT a group signal) when no result was
    ever obtained.
"""

from __future__ import annotations

import errno
import os
import selectors
import signal
import subprocess
import time

from .m2_bounded_capture import BoundedCapture

__all__ = ["run_owned_group"]

_CHUNK = 65536            # fixed-size drain chunk per stream
_MIN_TIMEOUT = 0.05
_MAX_TIMEOUT = 5.0
_MAX_BYTES = 65536
_CLEANUP_BUDGET = 2.0     # total extra budget beyond timeout_seconds (<=2s cap)
_TRANSIENT = frozenset({errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR})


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


def _signal_group(pgid: int) -> None:
    """Destructive SIGKILL to OUR OWN exact pgid. ESRCH recorded as attempted."""
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        # group already empty; we still attempted.
        pass
    except OSError:
        # EPERM or other; we still attempted.  Never echo.
        pass


def _harvest_leader(proc: subprocess.Popen, pgid: int,
                    hard_deadline: float) -> int:
    """Real wait on OUR OWN handle within a hard bound; no fake results."""
    try:
        return proc.wait(timeout=max(hard_deadline - time.monotonic(), 0.0))
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "m2_owned_group: actual wait exceeded bound; no fake result"
        ) from None
    except OSError:
        # wait failed; best-effort single-pid kill (NOT a group signal), retry.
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

    Returns True (ESRCH ever seen), False (group still present at boundary),
    or None (permission/unknown error or never observed).  ECHILD is NOT used.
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
                    max_bytes: int = 65536) -> dict:
    """Spawn ONE self-owned-group leader, drain both PIPEs, conservatively
    reclaim the group, and report fixed-fields only (no fake conclusions)."""
    _validate(argv, timeout_seconds, max_bytes)

    # Entry gate: SIGCHLD MUST be default.  Any other disposition is a safe
    # rejection; we do NOT modify global signal configuration.
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise RuntimeError(
            "m2_owned_group: SIGCHLD not default; safe rejection") from None

    out_cap = BoundedCapture(max_bytes)
    err_cap = BoundedCapture(max_bytes)
    proc = None
    selector = None
    pgid = None
    timed_out = False
    cleanup_trigger = None
    signal_attempted = False
    leader_reaped = False
    leader_returncode = None
    start = time.monotonic()
    deadline = start + timeout_seconds          # results deadline
    cleanup_deadline = deadline + _CLEANUP_BUDGET  # absolute total bound

    def remaining_until(target: float) -> float:
        return target - time.monotonic()

    try:
        proc = _spawn(argv)
        pgid = os.getpgid(proc.pid)            # exact owned pgid (no reap)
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
                    # Hard read error is NOT EOF: fixed safe failure.
                    raise RuntimeError(
                        "m2_owned_group: read failed; no fake result"
                    ) from None
                if chunk:
                    (out_cap if stream == "stdout" else err_cap).feed(chunk)
                else:
                    selector.unregister(fd)
                    fds_open.discard(fd)
        else:
            # loop exited via EOF on both streams (not via break).
            cleanup_trigger = "streams_closed"

        if selector is not None:
            selector.close()
            selector = None
        # Close OUR pipe ends so a lingering child gets EPIPE on write.
        for stream in (proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass

        # Destructive group signal ONLY while leader is still NOT reaped.
        # (We have never called proc.poll/wait on the leader up to here.)
        _signal_group(pgid)
        signal_attempted = True

        # Only NOW perform the actual bounded wait on the leader.
        leader_returncode = _harvest_leader(proc, pgid, cleanup_deadline)
        leader_reaped = True

        # Read-only probe to the SAME absolute cleanup boundary.
        group_absent = _probe_group_absent(pgid, cleanup_deadline)
    finally:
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
            # Single bounded best-effort reap of the LEADER only (single pid,
            # not a group signal) if we never harvested a result.
            if not leader_reaped and leader_returncode is None:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=max(
                        min(remaining_until(cleanup_deadline), 0.2), 0.0))
                except Exception:
                    pass

    if leader_returncode is None or not leader_reaped:
        raise RuntimeError(
            "m2_owned_group: no actual wait result; no fake result") from None

    # unknown: honest whenever not reaped or group_absent is not exactly True.
    unknown = (not leader_reaped) or (group_absent is not True)

    return {
        "leader_returncode": int(leader_returncode),
        "leader_reaped": bool(leader_reaped),
        "timed_out": bool(timed_out),
        "cleanup_trigger": cleanup_trigger,
        "signal_attempted": bool(signal_attempted),
        "group_absent": group_absent,       # True | False | None
        "unknown": bool(unknown),
        "stdout": out_cap.snapshot(),
        "stderr": err_cap.snapshot(),
    }
