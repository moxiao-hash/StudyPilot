"""M2-Z3: exact accepted plugin pin and explicit m2-deepseek path consumption.

These are RED against the old afb8b62 pin and standalone patch: the reviewed
M2-D1 plugin is a layered sdk-derived bundle whose `studypilot-control` row
must receive the trusted businessSource from the generated profile.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.integration import worker

REVIEWED_PLUGIN_COMMIT = "edc94ffa3f1d6a4b3357d25f764320a956dfe11f"
REVIEWED_PLUGIN_WORKTREE = Path("/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger")
HARNESS_ROOT = Path("/Users/moxiao/Desktop/Deepseek Harness")


def test_worker_and_launcher_pin_the_reviewed_m2_d1_plugin():
    import importlib.util
    script = Path(worker.__file__).resolve().parents[2] / "scripts" / "official_trial.py"
    spec = importlib.util.spec_from_file_location("official_trial_m2_z3", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert worker.ACCEPTED_PLUGIN_COMMIT == module.PLUGIN_COMMIT == REVIEWED_PLUGIN_COMMIT


def test_verify_upstream_rejects_old_pin_and_dirty_plugin(monkeypatch, tmp_path):
    old_pin = "afb8b62e7848286e6a955cefc019f3cfe2d57732"
    from app.runtime.errors import UpstreamFailed

    monkeypatch.setattr(worker, "_git_head", lambda repo: worker.LOCKED_HARNESS_COMMIT if "Harness" in repo else old_pin)
    with pytest.raises(UpstreamFailed, match="accepted"):
        worker.verify_upstream(str(HARNESS_ROOT), str(tmp_path / "plugin"))


def test_build_worker_command_consumes_reviewed_m2_deepseek_bundle(tmp_path, monkeypatch):
    """Generated profile must layer the accepted plugin and configure its control row."""
    monkeypatch.setattr(worker, "verify_upstream", lambda *a: {})
    plugin_root = REVIEWED_PLUGIN_WORKTREE / "agent-plugins" / "studypilot"
    if not (plugin_root / "package.json").exists() or not (HARNESS_ROOT / "apps/cli/lib/bin.js").exists():
        pytest.skip("reviewed plugin / locked harness checkout unavailable")

    command, env = worker.build_worker_command(
        session_id="sess-m2-z3-assembly-001",
        runtime_root=tmp_path / "runtime",
        harness_root=str(HARNESS_ROOT),
        plugin_worktree=str(REVIEWED_PLUGIN_WORKTREE),
        mock_requests=str(tmp_path / "requests.jsonl"),
        mode="offline-mock",
        business_source="java-real",
    )

    profile = tmp_path / "runtime" / "sess-m2-z3-assembly-001" / "home" / "profiles" / "m1z1"
    package = json.loads((profile / "package.json").read_text())
    assert package["dsh"]["profile"]["bundles"] == [
        "@deepseek-ai/dsh-base", "@deepseek-ai/dsh-sdk-app", "@studypilot/m1-control",
    ]
    link = profile / "node_modules" / "@studypilot" / "m1-control"
    assert link.is_symlink() and link.resolve() == plugin_root.resolve()

    patch = (profile / "cordis.patch.yml").read_text()
    # The trusted generated profile must pass businessSource to BOTH the control
    # plugin row and the real worker driver, never inferring it from the model.
    assert re.search(r"- id: studypilot-control[\s\S]*?businessSource: java-real", patch)
    # The reviewed plugin bundle itself declares `- insert: studypilot-control /
    # name: '@studypilot/m1-control'`; the generated profile only replaces the
    # trusted config row. Assert that source package (not a duplicated insert).
    plugin_patch = (plugin_root / "cordis.patch.yml").read_text()
    assert "name: '@studypilot/m1-control'" in plugin_patch
    assert "studypilot-worker-driver" in patch
    assert re.search(r"businessSource: java-real", patch)
    assert env["STUDYPILOT_BUSINESS_SOURCE"] == "java-real"
    assert "plugintree" not in env


def test_launcher_inspect_assembly_accepts_reviewed_upstreams_without_touching_ledger(tmp_path):
    """Side-effect-free inspect_assembly() must validate the exact reviewed trees."""
    import importlib.util
    script = Path(worker.__file__).resolve().parents[2] / "scripts" / "official_trial.py"
    spec = importlib.util.spec_from_file_location("official_trial_m2_z3_inspect", script)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    if not (REVIEWED_PLUGIN_WORKTREE / "agent-plugins/studypilot/package.json").exists():
        pytest.skip("reviewed plugin tree unavailable")
    config = {
        "harness_root": str(HARNESS_ROOT),
        "plugin_worktree": str(REVIEWED_PLUGIN_WORKTREE),
        "runtime_root": str(tmp_path / "runtime"),
        "state_dir": str(tmp_path / "state"),
    }
    report = launcher.inspect_assembly(config)
    assert report["pluginCommit"] == REVIEWED_PLUGIN_COMMIT
    assert report["harnessCommit"] == worker.LOCKED_HARNESS_COMMIT
    assert report["profile"] == [
        "@deepseek-ai/dsh-base", "@deepseek-ai/dsh-sdk-app", "@studypilot/m1-control",
    ]
    assert not (tmp_path / "runtime").exists()
