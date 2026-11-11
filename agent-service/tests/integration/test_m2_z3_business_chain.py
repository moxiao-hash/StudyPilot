"""Pytest wrapper for the real-Harness M2-Z3 synthetic business chain.

Each invocation creates a UNIQUE project-contained run directory; the chain
script refuses any existing non-empty evidence directory. This test also proves
two consecutive runs use different paths and leave the first evidence bytes
untouched. Skips (does not silently pass) when the locked Harness or reviewed
plugin is unavailable.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = SERVICE_ROOT / "tests" / "integration" / "run_m2_z3_business_chain.py"
HARNESS_ROOT = Path("/Users/moxiao/Desktop/Deepseek Harness")
PLUGIN_ROOT = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek/agent-plugins/studypilot")
EVIDENCE_PARENT = SERVICE_ROOT.parent / ".studypilot-runtime" / "m2-z3-runs"


def fresh_evidence_dir() -> Path:
    """Unique run directory under the project; never reuse an existing one."""
    EVIDENCE_PARENT.mkdir(parents=True, exist_ok=True)
    candidate = EVIDENCE_PARENT / f"run-{uuid.uuid4().hex}"
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def run_chain(evidence_dir: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(evidence_dir)],
        cwd=SERVICE_ROOT,
        env={**os.environ, "PYTHONPATH": str(SERVICE_ROOT)},
        capture_output=True,
        text=True,
        timeout=300,
    )


def prerequisites_available() -> bool:
    return (HARNESS_ROOT / "apps/cli/lib/bin.js").exists() and (PLUGIN_ROOT / "package.json").exists()


def test_evidence_directories_are_unique_and_never_overwritten():
    if not prerequisites_available():
        pytest.skip("locked Harness CLI or accepted M2-D1 plugin tree unavailable")
    first_dir, second_dir = fresh_evidence_dir(), fresh_evidence_dir()
    assert first_dir != second_dir
    first = run_chain(first_dir)
    assert first.returncode == 0, first.stdout[-3000:] + "\n" + first.stderr[-3000:]
    first_file = first_dir / "m2-z3-chain-evidence.json"
    assert first_file.exists()
    digest_before = hashlib.sha256(first_file.read_bytes()).hexdigest()
    first_node = __import__("json").loads(first_file.read_text())["runUniqueNodeId"]

    second = run_chain(second_dir)
    assert second.returncode == 0, second.stdout[-3000:] + "\n" + second.stderr[-3000:]
    second_node = __import__("json").loads(
        (second_dir / "m2-z3-chain-evidence.json").read_text()
    )["runUniqueNodeId"]
    assert second_node != first_node
    assert hashlib.sha256(first_file.read_bytes()).hexdigest() == digest_before

    # Reusing an existing non-empty evidence directory must fail without changing a byte.
    refused = run_chain(first_dir)
    assert refused.returncode == 3, refused.stdout + "\n" + refused.stderr
    assert "REFUSE" in refused.stderr
    assert hashlib.sha256(first_file.read_bytes()).hexdigest() == digest_before


def test_real_harness_plugin_driver_python_synthetic_java_chain():
    if not prerequisites_available():
        pytest.skip("locked Harness CLI or accepted M2-D1 plugin tree unavailable")
    result = run_chain(fresh_evidence_dir())
    assert result.returncode == 0, result.stdout[-3000:] + "\n" + result.stderr[-3000:]
    assert '"checks": 27' in result.stdout
    assert '"failed": []' in result.stdout
