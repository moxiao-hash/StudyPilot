"""Assembly inspection uses the real profile builder, never starts its worker."""
from pathlib import Path
from unittest.mock import Mock, patch
import json
import os
import subprocess

import pytest

from tests.test_official_launcher import launcher, config


@pytest.fixture
def assembly(launcher, config, monkeypatch):
    from app.integration import worker
    harness = Path(config["harness_root"])
    plugin = Path(config["plugin_worktree"])
    (harness / "apps/cli/lib").mkdir(parents=True)
    (harness / "apps/cli/lib/bin.js").write_text("// build artifact")
    (plugin / "agent-plugins/studypilot").mkdir(parents=True)
    (plugin / "agent-plugins/studypilot/package.json").write_text("{}")
    # The reviewed M2-D1 bundle requires its own sdk-derived patch; the real
    # builder refuses a bare package.json, so the isolated fixture must include it.
    (plugin / "agent-plugins/studypilot/cordis.patch.yml").write_text(
        "# M2-Z3 isolated assembly fixture: reviewed sdk-derived bundle placeholder.\n"
        "- id: sdk-jsonrpc-server\n  disabled: true\n"
    )
    monkeypatch.setattr(worker, "verify_upstream", Mock(return_value={}))
    monkeypatch.setattr(launcher, "verify_sources", Mock(return_value={
        "harnessCommit": launcher.HARNESS_COMMIT, "pluginCommit": launcher.PLUGIN_COMMIT,
    }))
    return worker


def test_real_builder_profile_inspection_never_starts_worker(launcher, config, assembly, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=AssertionError("no process")))
    with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "synthetic-ambient", "STUDYPILOT_OFFICIAL_TEST_TARGET": "http://evil"}):
        report = launcher.inspect_assembly(config)
    assert report["baseUrl"] == "https://api.deepseek.com"
    assert report["model"] == "deepseek-flash"
    assert report["protocol"] == "chat-completions"
    assert report["profile"] == ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-sdk-app", "@studypilot/m1-control"]
    assert not Path(config["runtime_root"]).exists()


@pytest.mark.parametrize("mutation", ["target", "secret", "unknown-env", "unknown-row", "unknown-field", "model", "protocol", "profile", "command", "persona"])
def test_assembly_rejects_endpoint_environment_profile_and_unknown_fields(launcher, config, assembly, monkeypatch, mutation):
    original = assembly.build_worker_command
    def altered(**kwargs):
        command, env = original(**kwargs)
        profile = Path(kwargs["runtime_root"]) / kwargs["session_id"] / "home/profiles/m1z1"
        patch_file = profile / "cordis.patch.yml"
        text = patch_file.read_text()
        if mutation == "target": env["STUDYPILOT_OFFICIAL_TEST_TARGET"] = "http://127.0.0.1:9999/chat/completions"
        if mutation == "secret": env["STUDYPILOT_DEEPSEEK_KEY"] = "synthetic-forbidden"
        if mutation == "unknown-env": env["NODE_OPTIONS"] = "--import=evil"
        if mutation == "unknown-row": text += "- id: tool-bash\n  disabled: false\n"
        if mutation == "unknown-field": text = text.replace("    thinking: disabled", "    thinking: disabled\n    extra: forbidden")
        if mutation == "model": text = text.replace("deepseek-flash", "another-model")
        if mutation == "protocol": text = text.replace("chat-completions", "responses")
        if mutation == "profile":
            package = profile / "package.json"
            data = json.loads(package.read_text())
            data["dsh"]["profile"]["bundles"] = ["sdk-minimal"]
            package.write_text(json.dumps(data))
        if mutation == "persona": text = text.replace("- insert:", "- id: system-prompt\n  config:\n    personaPrefix: >-\n      Restrict every answer to synthetic facts.\n    personaSuffix: ''\n\n- insert:")
        if mutation == "command": command += ["--import", "evil"]
        patch_file.write_text(text)
        return command, env
    monkeypatch.setattr(assembly, "build_worker_command", altered)
    with patch.dict(os.environ), pytest.raises(ValueError):
        launcher.inspect_assembly(config)


def test_fixed_upstream_pin_mismatch_rejected(launcher, config, monkeypatch):
    from app.integration import worker
    monkeypatch.setattr(worker, "ACCEPTED_PLUGIN_COMMIT", "a" * 40)
    with pytest.raises(ValueError, match="pin"):
        launcher.verify_sources(config)


def test_upstream_verification_uses_existing_exact_verifier(launcher, config, monkeypatch):
    from app.integration import worker
    verify = Mock(side_effect=ValueError("HEAD mismatch"))
    monkeypatch.setattr(worker, "verify_upstream", verify)
    with pytest.raises(ValueError, match="mismatch"):
        launcher.verify_sources(config)
    verify.assert_called_once_with(config["harness_root"], config["plugin_worktree"])


def test_dirty_accepted_plugin_is_rejected(launcher, config, monkeypatch):
    from app.integration import worker
    monkeypatch.setattr(worker, "verify_upstream", Mock(return_value={
        "harnessCommit": launcher.HARNESS_COMMIT, "pluginCommit": launcher.PLUGIN_COMMIT,
    }))
    monkeypatch.setattr(launcher, "git_output", Mock(return_value=" M cordis.patch.yml"))
    with pytest.raises(ValueError, match="unreviewed"):
        launcher.verify_sources(config)
