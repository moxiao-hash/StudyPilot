"""Pytest wrapper for the real-Harness M2-Z3 synthetic business chain.

Skips (does not silently pass) when the locked Harness checkout or the reviewed
M2-D1 plugin tree is not present. The child process is bounded and writes to a
project-contained evidence directory.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = SERVICE_ROOT / "tests" / "integration" / "run_m2_z3_business_chain.py"
HARNESS_ROOT = Path("/Users/moxiao/Desktop/Deepseek Harness")
PLUGIN_ROOT = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek/agent-plugins/studypilot")
EVIDENCE_DIR = SERVICE_ROOT.parent / ".studypilot-runtime" / "m2-z3-pytest-20261111"


def test_real_harness_plugin_driver_python_synthetic_java_chain():
    if not (HARNESS_ROOT / "apps/cli/lib/bin.js").exists() or not (PLUGIN_ROOT / "package.json").exists():
        pytest.skip("locked Harness CLI or accepted M2-D1 plugin tree unavailable")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(EVIDENCE_DIR)],
        cwd=SERVICE_ROOT,
        env={**os.environ, "PYTHONPATH": str(SERVICE_ROOT)},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout[-3000:] + "\n" + result.stderr[-3000:]
    assert '"checks": 26' in result.stdout
    assert '"failed": []' in result.stdout
