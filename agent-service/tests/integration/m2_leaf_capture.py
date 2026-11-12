"""M2-J6: Bounded real-PIPE capture of synthetic leaf subprocesses — v2 (R1).

Owner: MiniMax Code.  task_id m2-j6-leaf-capture-minimax-20261112.

R1 fixes (review of 3a376df):
  - ONE unified deadline: results deadline = start + timeout_seconds; total
    cleanup bound = deadline + _CLEANUP_BUDGET.  Every select/wait is bounded
    by it; a leaf that closes fd1/fd2 and sleeps still yields a timeout
    result (kill + actual bounded wait), never an extra over-wait error.
  - Explicit os.set_blocking(fd, False) on both pipes before the selector
    loop (no reliance on implicit behavior).
  - Hard read OSError (not EAGAIN/EWOULDBLOCK/EINTR) no longer masquerades
    as EOF: it raises a fixed safe RuntimeError.
  - Spawn failure and wait/read failure raise fixed RuntimeError with
    `from None`: argv / command line / output are never echoed.
  - Single harvest point; the finally block only does a bounded best-effort
    reap when no returncode was ever obtained (no double wait over bound).

Scope unchanged: only leaf processes spawned by our own Popen handles,
stdout/stderr real PIPEs drained via fixed-size non-blocking reads on one
selectors loop, reusing the J5 BoundedCapture (read-only).  No grandchildren,
no whole-tree reclamation field, no services/browsers/legacy runner.
"""

from __future__ import annotations

import errno
import os
import selectors
import subprocess
import time

from .m2_bounded_capture import BoundedCapture

__all__ = ["run_leaf_fixture"]

_CHUNK = 65536          # fixed-size drain chunk per stream
_MIN_TIMEOUT = 0.05
_MAX_TIMEOUT = 5.0
_MAX_BYTES = 65536
_CLEANUP_BUDGET = 0.5   # total extra budget beyond timeout_seconds (<=2s cap)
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
    """Popen with no argv/echo on failure: fixed safe RuntimeError, from None."""
    try:
        return subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except Exception:
        # Never echo argv (which may embed the failing path/command).
        raise RuntimeError(
            "m2_leaf_capture: spawn failed; no result") from None


def _kill(proc):
    try:
        proc.kill()
    except OSError:
        pass


def _harvest(proc: subprocess.Popen, hard_deadline: float) -> int:
    """Real wait on OUR OWN handle within a hard bound; no fake results."""
    try:
        return proc.wait(timeout=max(hard_deadline - time.monotonic(), 0.0))
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "m2_leaf_capture: wait exceeded bound; no fake result") from None
    except OSError:
        _kill(proc)
        try:
            return proc.wait(timeout=max(hard_deadline - time.monotonic(), 0.0))
        except Exception:
            raise RuntimeError(
                "m2_leaf_capture: actual wait failed; no fake result"
            ) from None


def run_leaf_fixture(argv: list, *, timeout_seconds: float = 1.0,
                     max_bytes: int = 65536) -> dict:
    """Spawn one synthetic leaf, drain both PIPE streams boundedly, wait."""
    _validate(argv, timeout_seconds, max_bytes)

    out_cap = BoundedCapture(max_bytes)
    err_cap = BoundedCapture(max_bytes)
    proc = None
    selector = None
    timed_out = False
    returncode = None
    reaped = False
    start = time.monotonic()
    deadline = start + timeout_seconds          # results deadline
    hard_deadline = deadline + _CLEANUP_BUDGET  # absolute total bound

    def remaining_until(target: float) -> float:
        return target - time.monotonic()

    try:
        proc = _spawn(argv)
        stdout_fd = proc.stdout.fileno()
        stderr_fd = proc.stderr.fileno()
        # Explicit non-blocking: no reliance on implicit pipe behavior.
        os.set_blocking(stdout_fd, False)
        os.set_blocking(stderr_fd, False)
        selector = selectors.DefaultSelector()
        selector.register(stdout_fd, selectors.EVENT_READ, "stdout")
        selector.register(stderr_fd, selectors.EVENT_READ, "stderr")
        fds_open = {stdout_fd, stderr_fd}

        while fds_open:
            rem = remaining_until(deadline)
            if rem <= 0:
                timed_out = True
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
                    # Hard read error is NOT EOF: fixed safe failure,
                    # never echoing argv or output.
                    raise RuntimeError(
                        "m2_leaf_capture: read failed; no fake result"
                    ) from None
                if chunk:
                    (out_cap if stream == "stdout" else err_cap).feed(chunk)
                else:
                    # EOF for this stream only: stop watching it.  This
                    # does NOT wait for process exit past the deadline.
                    selector.unregister(fd)
                    fds_open.discard(fd)
        selector.close()
        selector = None
        # Close OUR pipe ends so a lingering child gets EPIPE on write.
        for stream in (proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass

        # Unified wait phase: everything bounded by hard_deadline.
        rem = remaining_until(deadline)
        if timed_out or rem <= 0:
            timed_out = True
            _kill(proc)
            returncode = _harvest(
                proc, hard_deadline)
            reaped = True
        else:
            try:
                returncode = proc.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill(proc)
                returncode = _harvest(
                    proc, hard_deadline)
            except OSError:
                raise RuntimeError(
                    "m2_leaf_capture: actual wait failed; no fake result"
                ) from None
            reaped = True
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
            # Single bounded best-effort reap ONLY if we never harvested;
            # never a second unbounded wait.
            if not reaped and returncode is None:
                _kill(proc)
                try:
                    proc.wait(timeout=max(
                        min(remaining_until(hard_deadline), 0.2), 0.0))
                except Exception:
                    pass

    if returncode is None:
        raise RuntimeError(
            "m2_leaf_capture: no actual wait result; no fake result") from None

    return {
        "returncode": int(returncode),
        "timed_out": bool(timed_out),
        "waited": True,
        "stdout": out_cap.snapshot(),
        "stderr": err_cap.snapshot(),
    }
