"""M2 Codex isolated browser parent orchestrator (picks random loopback ports, runs Java J2 + child driver)."""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

_SERVICE_ROOT = Path(__file__).resolve().parents[2]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

from tests.integration.run_m2_codex_browser_child import (
    DEFAULT_RUNS_ROOT,
    FORBIDDEN_PORTS,
    FRONTEND_WORKTREE,
    HARNESS_ROOT,
    PLUGIN_WORKTREE,
    SERVICE_ROOT,
)

JAVA_WORKTREE = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-java-minimax")
PYTHON_EXECUTABLE = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python")
CHILD_DRIVER = Path(__file__).resolve().parent / "run_m2_codex_browser_child.py"

EXPECTED_COMMITS = {
    "frontend": (FRONTEND_WORKTREE, "d32fca5752a2e94e4ff6bf942e35617a557fd51d"),
    "java": (JAVA_WORKTREE, "107fbf94b2b035a9c1fca966a0559fb3505a638c"),
    "plugin": (PLUGIN_WORKTREE, "edc94ffa3f1d6a4b3357d25f764320a956dfe11f"),
    "harness": (HARNESS_ROOT, "ddefc45fbc7f8e46dd73185e68295696d1297887"),
}


def pick_isolated_loopback_ports() -> tuple[int, int]:
    """Select two distinct unused loopback ports excluding FORBIDDEN_PORTS."""
    chosen: list[int] = []
    socks: list[socket.socket] = []
    try:
        while len(chosen) < 2:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
            if port in FORBIDDEN_PORTS or port in chosen:
                s.close()
                continue
            chosen.append(port)
            socks.append(s)
    finally:
        for s in socks:
            try:
                s.close()
            except OSError:
                pass
    return chosen[0], chosen[1]


def verify_pinned_worktrees() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for name, (wt_path, expected_sha) in EXPECTED_COMMITS.items():
        actual_sha = subprocess.check_output(
            ["git", "-C", str(wt_path), "rev-parse", "HEAD"],
            text=True,
        ).strip()
        out[name] = {
            "path": str(wt_path),
            "expected": expected_sha,
            "actual": actual_sha,
            "matched": actual_sha == expected_sha,
        }
    return out


def run_parent_orchestration(
    *,
    evidence_copy_dir: Path | None = None,
    timeout_seconds: float = 160.0,
    extra_maven_args: tuple[str, ...] = (),
) -> dict:
    DEFAULT_RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    run_dir = DEFAULT_RUNS_ROOT / f"run-{uuid.uuid4().hex}"
    run_dir.mkdir(parents=False, exist_ok=False)

    pins = verify_pinned_worktrees()
    if not all(item["matched"] for item in pins.values()):
        raise RuntimeError(f"worktree commit mismatch: {pins}")

    web_port, agent_port = pick_isolated_loopback_ports()
    web_origin = f"http://127.0.0.1:{web_port}"

    env = dict(os.environ)
    env.update({
        "M2_BROWSER_WEB_PORT": str(web_port),
        "M2_BROWSER_AGENT_PORT": str(agent_port),
        "M2_BROWSER_WEB_ORIGIN": web_origin,
        "M2_BROWSER_EVIDENCE_DIR": str(run_dir),
    })

    mvn_cmd = [
        "./mvnw",
        "-q",
        "-o",
        "-Dtest=M2HarnessHttpFixtureIT",
        "-Dsurefire.failIfNoSpecifiedTests=true",
        f"-Dstudypilot.cors.allowed-origins={web_origin}",
        f"-Dstudypilot.harness.pythonDriver={CHILD_DRIVER}",
        f"-Dstudypilot.harness.pythonExecutable={PYTHON_EXECUTABLE}",
        *extra_maven_args,
        "test",
    ]

    started_at = time.monotonic()
    proc = subprocess.Popen(
        mvn_cmd,
        cwd=str(JAVA_WORKTREE / "backend"),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        text=True,
    )
    pgid = proc.pid
    try:
        stdout_text, stderr_text = proc.communicate(timeout=timeout_seconds)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass
        stdout_text, stderr_text = proc.communicate(timeout=5.0)
        returncode = -9
    finally:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError as exc:
            if exc.errno != errno.ESRCH:
                pass

    elapsed_seconds = round(time.monotonic() - started_at, 3)
    child_evidence_file = run_dir / "m2-codex-browser-child-evidence.json"
    child_evidence = (
        json.loads(child_evidence_file.read_text())
        if child_evidence_file.exists()
        else None
    )

    parent_summary = {
        "status": "ok" if returncode == 0 and child_evidence and child_evidence.get("status") == "ok" else "fail",
        "mavenReturnCode": returncode,
        "elapsedSeconds": elapsed_seconds,
        "runDir": str(run_dir),
        "webPort": web_port,
        "agentPort": agent_port,
        "pins": pins,
        "childStatus": child_evidence.get("status") if isinstance(child_evidence, dict) else None,
        "childPassed": child_evidence.get("passed") if isinstance(child_evidence, dict) else None,
        "childTotal": child_evidence.get("total") if isinstance(child_evidence, dict) else None,
    }
    (run_dir / "m2-codex-browser-parent-summary.json").write_text(
        json.dumps(parent_summary, ensure_ascii=False, indent=2) + "\n"
    )
    (run_dir / "maven-stdout.txt").write_text(stdout_text or "")
    (run_dir / "maven-stderr.txt").write_text(stderr_text or "")

    if evidence_copy_dir is not None:
        evidence_copy_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "m2-codex-browser-parent-summary.json",
            "m2-codex-browser-child-evidence.json",
            "mock-requests.jsonl",
            "isolated-trial-ledger.json",
        ):
            src = run_dir / name
            if src.exists():
                shutil.copy2(src, evidence_copy_dir / name)

    return parent_summary


if __name__ == "__main__":
    copy_target = (
        Path(sys.argv[1]).resolve()
        if len(sys.argv) > 1
        else SERVICE_ROOT.parent / "docs" / "verification" / "harness" / "m2-codex-browser-evidence-20261118-01"
    )
    summary = run_parent_orchestration(evidence_copy_dir=copy_target)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["status"] != "ok":
        raise SystemExit(1)
