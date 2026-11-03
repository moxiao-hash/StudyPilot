"""Official launcher regressions: no listener, worker, provider key, or network."""
from __future__ import annotations

import importlib.util
import json
import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "official_trial.py"


@pytest.fixture
def launcher():
    spec = importlib.util.spec_from_file_location("official_trial", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def config(tmp_path):
    return dict(
        dev=True, enable_official_trial=True, owner="local-reviewer",
        origin=["http://localhost:5173"], host=["127.0.0.1:18100"],
        bind="127.0.0.1", port=18100,
        harness_root=str(tmp_path / "harness"), plugin_worktree=str(tmp_path / "plugin"),
        runtime_root=str(tmp_path / "runtime"), state_dir=str(tmp_path / "state"),
    )


def argv(config, *extra):
    result = []
    for key, value in config.items():
        flag = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            if value:
                result.append(flag)
        elif isinstance(value, list):
            for item in value:
                result.extend((flag, item))
        else:
            result.extend((flag, str(value)))
    return [*result, *extra]


@pytest.fixture
def deps(launcher, monkeypatch):
    state = SimpleNamespace(
        batch_id="deepseek-official-first-trial", total_budget_cny=Decimal("5"),
        spent_cny=Decimal("0.1"), reserved_cny=Decimal("0.25"),
        remaining_cny=Decimal("4.65"), dispatches=2,
    )
    budget = SimpleNamespace(get_state=Mock(return_value=state), file_path=Path("/stable/ledger.json"))
    budget_factory = Mock(return_value=budget)
    create = Mock(return_value=object())
    run = Mock()
    prompt = Mock(return_value="local-control-test-token-0123456789abcdef")
    inspect = Mock(return_value={
        "harnessCommit": launcher.HARNESS_COMMIT, "pluginCommit": launcher.PLUGIN_COMMIT,
        "provider": "deepseek-official", "model": "deepseek-flash",
        "protocol": "chat-completions", "baseUrl": "https://api.deepseek.com",
        "profile": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-sdk-app", "@studypilot/m1-control"],
    })
    monkeypatch.setattr(launcher, "inspect_assembly", inspect)
    monkeypatch.setattr(launcher, "load_dependencies", lambda: (create, budget_factory, run))
    if hasattr(launcher, "getpass"):
        monkeypatch.setattr(launcher.getpass, "getpass", prompt)
    return SimpleNamespace(budget=budget, budget_factory=budget_factory, create=create, run=run, prompt=prompt, inspect=inspect)


def test_preflight_reads_shared_budget_without_token_app_or_listener(launcher, config, deps, capsys):
    before = set(Path(config["runtime_root"]).parent.iterdir())
    with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "ambient-sentinel"}):
        assert launcher.main(argv(config, "--preflight")) == 0
    deps.budget_factory.assert_called_once_with()
    deps.budget.get_state.assert_called_once_with()
    deps.create.assert_not_called()
    deps.run.assert_not_called()
    deps.prompt.assert_not_called()
    assert set(Path(config["runtime_root"]).parent.iterdir()) == before
    output = capsys.readouterr().out
    assert "ambient-sentinel" not in output
    report = json.loads(output)
    assert report["status"] == "configured-awaiting-ui-key"
    assert report["realProviderRequestVerified"] is False
    assert report["budget"]["dispatches"] == 2
    assert report["budget"]["ledger"] == "/stable/ledger.json"


def test_dry_run_is_preflight_alias(launcher, config, deps):
    with patch.dict(os.environ):
        assert launcher.main(argv(config, "--dry-run")) == 0
    deps.run.assert_not_called()
    deps.prompt.assert_not_called()


def test_local_direct_launch_disables_pairing_and_token(launcher, config, deps, capsys):
    with patch.dict(os.environ):
        assert launcher.main(argv(config, "--local-direct")) == 0
    kwargs = deps.create.call_args.kwargs
    assert kwargs["pairing_enabled"] is False
    assert kwargs["local_direct_enabled"] is True
    assert kwargs["official_only"] is True
    output = capsys.readouterr().out
    assert "local-direct" in output
    assert "pairing" not in output.lower() or "no pairing" in output.lower()


def test_launch_uses_real_app_and_uvicorn_with_explicit_fixed_config(launcher, config, deps, capsys):
    with patch.dict(os.environ, {
        "DEEPSEEK_API_KEY": "ambient-sentinel", "STUDYPILOT_DEEPSEEK_KEY": "ambient-sentinel",
        "STUDYPILOT_OFFICIAL_TEST_TARGET": "http://evil/chat/completions", "NODE_OPTIONS": "--import=evil",
        "STUDYPILOT_OFFICIAL_TRIAL_ACCESS_TOKEN": "ambient-sentinel", "HTTPS_PROXY": "http://evil",
        "STUDYPILOT_AGENT_STATE_DIR": "/evil", "PYTHONPATH": "/evil", "HOME": "/evil",
        "STUDYPILOT_HARNESS_ROOT": "/evil", "UVICORN_RELOAD": "1",
    }):
        def check_create(**kwargs):
            assert set(os.environ) <= launcher.SAFE_ENV
            assert not any(key.startswith("STUDYPILOT_") for key in os.environ)
            return "assembled-app"
        deps.create.side_effect = check_create
        assert launcher.main(argv(config)) == 0
        assert set(os.environ) <= launcher.SAFE_ENV
    kwargs = deps.create.call_args.kwargs
    assert kwargs['official_only'] is True
    assert kwargs['pairing_enabled'] is True
    assert kwargs["trial_budget_manager"] is deps.budget
    assert kwargs["state_dir"] == Path(config["state_dir"])
    assert kwargs["integration"] == {
        "runtime_root": config["runtime_root"], "harness_root": config["harness_root"],
        "plugin_worktree": config["plugin_worktree"], "mock_requests": "",
    }
    assert kwargs["official_trial"] == {
        "enabled": True, "owner": config["owner"],
        "allowed_origins": tuple(config["origin"]), "allowed_hosts": tuple(config["host"]),
    }
    deps.run.assert_called_once_with(
        "assembled-app", host="127.0.0.1", port=18100, reload=False, workers=1,
        access_log=False, log_config=None, log_level="warning", proxy_headers=False,
        server_header=False,
    )
    output = capsys.readouterr()
    assert deps.prompt.return_value not in output.out + output.err
    assert "ambient-sentinel" not in output.out + output.err


@pytest.mark.parametrize("change", [
    {"dev": False}, {"enable_official_trial": False}, {"owner": ""}, {"owner": " owner "},
    {"origin": ["http://evil:5173"]}, {"origin": ["http://localhost:5173/"]},
    {"origin": ["http://localhost:5173?q=x"]}, {"origin": ["http://user@localhost:5173"]},
    {"origin": ["http://localhost"]}, {"host": ["testserver"]}, {"host": ["127.0.0.1:18101"]},
    {"host": ["0.0.0.0:18100"]}, {"bind": "0.0.0.0"}, {"port": 0}, {"port": 65536},
    {"runtime_root": "relative"}, {"state_dir": "relative"},
])
def test_invalid_local_authorization_fails_before_inspection(launcher, config, deps, change):
    config.update(change)
    with patch.dict(os.environ), pytest.raises(SystemExit):
        launcher.main(argv(config, "--preflight"))
    deps.inspect.assert_not_called()
    deps.budget_factory.assert_not_called()
    deps.prompt.assert_not_called()
    deps.run.assert_not_called()


@pytest.mark.parametrize("extra", [
    ("--base-url", "http://127.0.0.1:9999"), ("--model", "other"),
    ("--api-key", "synthetic-forbidden"), ("--access-token", "synthetic-forbidden"),
    ("--worker-factory", "fake"), ("--official-test-target", "http://evil"),
    ("--budget-path", "/tmp/new.json"), ("--bootstrap",), ("--reload",),
    ("--de",),
])
def test_unknown_flags_and_abbreviations_fail_closed(launcher, config, deps, extra, capsys):
    with patch.dict(os.environ), pytest.raises(SystemExit):
        launcher.main(argv(config, *extra))
    deps.run.assert_not_called()
    assert "synthetic-forbidden" not in capsys.readouterr().err


def test_default_launch_requires_no_terminal_control_token_input(launcher, config, deps):
    with patch.dict(os.environ):
        assert launcher.main(argv(config)) == 0
    deps.prompt.assert_not_called()


@pytest.mark.parametrize("stage", ["assembly", "ledger", "state", "app"])
def test_failures_are_closed_and_do_not_echo_exception_secrets(launcher, config, deps, stage, capsys):
    failure = RuntimeError("synthetic-exception-secret")
    target = {"assembly": deps.inspect, "ledger": deps.budget_factory,
              "state": deps.budget.get_state, "app": deps.create}[stage]
    target.side_effect = failure
    with patch.dict(os.environ):
        assert launcher.main(argv(config)) == 1
    deps.run.assert_not_called()
    output = capsys.readouterr()
    assert "synthetic-exception-secret" not in output.out + output.err


def test_exhausted_ledger_refuses_launch(launcher, config, deps):
    deps.budget.get_state.return_value.remaining_cny = Decimal("0")
    with patch.dict(os.environ):
        assert launcher.main(argv(config)) == 1
    deps.prompt.assert_not_called()
    deps.create.assert_not_called()
    deps.run.assert_not_called()


def test_missing_default_ledger_is_not_bootstrapped(launcher, config, deps, tmp_path, monkeypatch):
    from app.runtime import trial_budget
    missing = tmp_path / "untouched" / "budget.json"
    monkeypatch.setattr(trial_budget, "DEFAULT_BUDGET_PATH", missing)
    monkeypatch.setattr(launcher, "load_dependencies", lambda: (deps.create, trial_budget.TrialBudgetManager, deps.run))
    with patch.dict(os.environ):
        assert launcher.main(argv(config, "--preflight")) == 1
    assert not missing.parent.exists()
    deps.run.assert_not_called()


def test_ipv6_exact_loopback_authorization(launcher, config, deps):
    config.update(bind="::1", host=["[::1]:18100"], origin=["http://[::1]:5173"])
    with patch.dict(os.environ):
        assert launcher.main(argv(config)) == 0
    assert deps.run.call_args.kwargs["host"] == "::1"


def test_production_source_has_no_test_or_secret_loading_entrypoint(launcher):
    import ast
    tree = ast.parse(SCRIPT.read_text())
    imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    imported += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not any("tests" in name.split(".") or "dotenv" in name for name in imported)
    assert "FakeWireServer" not in SCRIPT.read_text()
    assert "worker_factory" not in SCRIPT.read_text()
