"""M2-J6: Bounded real-PIPE capture of synthetic leaf subprocesses — v1.

Owner: MiniMax Code.  task_id m2-j6-leaf-capture-minimax-20261112.

New, non-overlapping module per contract
m2-leaf-capture-contract-20261112.md.  It reuses the already-verified J5
in-memory component BoundedCapture (tests/integration/m2_bounded_capture.py,
read-only reuse) for the per-stream tail buffer.

Scope: only *leaf* processes spawned by this module's own Popen handles, with
stdout/stderr as real PIPEs drained via fixed-size non-blocking reads on a
single selector loop (Linux/macOS standard library; no threads, no third
party deps, no line-based reads).  This does NOT prove grandchild processes,
re-parenting, root SIGKILL, whole-tree reclamation; there is deliberately NO
wholeTreeReclaimed field.  It does NOT authorize real services or browsers.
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
_KILL_GRACE = 1.5       # upper bound for post-kill wait (in-bound overall)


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
    if isinstance(timeout_seconds, float) and not (
            -1e308 < timeout_seconds < 1e308):
        raise ValueError("timeout_seconds must be finite")
    if not _MIN_TIMEOUT <= timeout_seconds <= _MAX_TIMEOUT:
        raise ValueError(
            f"timeout_seconds must be in [{_MIN_TIMEOUT}, {_MAX_TIMEOUT}]")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise TypeError("max_bytes must be an int")
    if not 0 <= max_bytes <= _MAX_BYTES:
        raise ValueError(f"max_bytes must be in [0, {_MAX_BYTES}]")


def _harvest(proc: subprocess.Popen) -> int:
    """Blockingly wait on OUR OWN handle and return the real returncode.

    If the actual wait fails, no fake result is returned: a fixed safe
    RuntimeError is raised after best-effort cleanup of our own handles.
    """
    try:
        return proc.wait(timeout=_KILL_GRACE)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "m2_leaf_capture: post-kill wait exceeded grace; no fake result")
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            return proc.wait(timeout=_KILL_GRACE)
        except Exception as exc:
            raise RuntimeError(
                "m2_leaf_capture: actual wait failed; no fake result") from exc


def run_leaf_fixture(argv: list, *, timeout_seconds: float = 1.0,
                     max_bytes: int = 65536) -> dict:
    """Spawn one synthetic leaf, drain both PIPE streams boundedly, wait."""
    _validate(argv, timeout_seconds, max_bytes)

    out_cap = BoundedCapture(max_bytes)
    err_cap = BoundedCapture(max_bytes)
    proc = None
    selector = None
    timed_out = False
    deadline = time.monotonic() + timeout_seconds
    returncode = None
    fds_open = set()

    try:
        proc = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout_fd = proc.stdout.fileno()
        stderr_fd = proc.stderr.fileno()
        fds_open = {stdout_fd, stderr_fd}
        selector = selectors.DefaultSelector()
        selector.register(stdout_fd, selectors.EVENT_READ, "stdout")
        selector.register(stderr_fd, selectors.EVENT_READ, "stderr")

        while fds_open:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            for key, _mask in selector.select(remaining):
                fd = key.fileobj
                stream = key.data
                try:
                    chunk = os.read(fd, _CHUNK)
                except BlockingIOError:
                    continue
                except OSError as exc:
                    if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                        continue
                    chunk = b""  # treat as EOF on hard error
                if chunk:
                    if stream == "stdout":
                        out_cap.feed(chunk)
                    else:
                        err_cap.feed(chunk)
                else:
                    selector.unregister(fd)
                    fds_open.discard(fd)
        # Streams drained or deadline hit.
        if fds_open and not timed_out:
            # Hard EOF on both fds removed them from fds_open; if any remain
            # but deadline not reached, this was an unexpected EOF without
            # chunk==b"" path — treat remaining as drained.
            pass
        selector.close()
        selector = None
        # Close our pipe ends; child (if alive) then gets EPIPE/SIGPIPE.
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()

        if timed_out:
            try:
                proc.kill()
            except OSError:
                pass
            returncode = _harvest(proc)
        else:
            returncode = _harvest(proc)
        waited = True
    finally:
        # Only our own handles are cleaned up; never scan/kill other procs.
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
        # If we never reaped (exception path), do a best-effort real wait on
        # our own handle so no zombie is left, but do not fabricate results.
        if proc is not None and returncode is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=_KILL_GRACE)
            except Exception:
                pass

    if returncode is None:
        # Defensive: cannot fabricate a returncode.
        raise RuntimeError(
            "m2_leaf_capture: no actual wait result; no fake result")

    return {
        "returncode": int(returncode),
        "timed_out": bool(timed_out),
        "waited": True,
        "stdout": out_cap.snapshot(),
        "stderr": err_cap.snapshot(),
    }
