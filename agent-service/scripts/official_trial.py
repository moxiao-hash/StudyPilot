#!/usr/bin/env python3
"""Explicit, local development launcher; provider credentials enter through UI only.

Run with --preflight (or --dry-run) first. Both inspect a temporary assembly and
open the existing shared budget without starting an app, worker, or listener.
No endpoint, model, pin, secret, budget-location, or test-mode CLI overrides exist.
"""
from __future__ import annotations

import argparse
import threading
from types import SimpleNamespace
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

HARNESS_COMMIT = "ddefc45fbc7f8e46dd73185e68295696d1297887"
PLUGIN_COMMIT = "edc94ffa3f1d6a4b3357d25f764320a956dfe11f"
SAFE_ENV = frozenset({"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP", "SYSTEMROOT", "WINDIR"})
BUNDLES = ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-sdk-app", "@studypilot/m1-control"]
SERVICE_ROOT = Path(__file__).resolve().parents[1]


class LocalParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes rejected values, which could be credentials.
        self.print_usage(sys.stderr)
        self.exit(2, "official trial: invalid or missing explicit local configuration; see --help\n")


def strip_environment():
    for name in tuple(os.environ):
        if name not in SAFE_ENV:
            del os.environ[name]


def parse_args(argv):
    parser = LocalParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dev", action="store_true", help="acknowledge local development use")
    parser.add_argument("--enable-official-trial", action="store_true", help="explicitly enable the bounded official trial")
    parser.add_argument("--local-direct", action="store_true",
                        help="本机开发直连：经精确 Origin/Host/回环 peer 校验后免 Bearer 配对/比较码")
    parser.add_argument("--owner", required=True)
    parser.add_argument("--origin", action="append", required=True, help="exact local UI Origin, including port")
    parser.add_argument("--host", action="append", required=True, help="exact service Host, including port")
    parser.add_argument("--bind", required=True, choices=("127.0.0.1", "::1"))
    parser.add_argument("--port", required=True, type=int)
    for field in ("harness-root", "plugin-worktree", "runtime-root", "state-dir"):
        parser.add_argument("--" + field, required=True, help="explicit absolute directory")
    parser.add_argument("--preflight", "--dry-run", dest="preflight", action="store_true")
    config = vars(parser.parse_args(argv))
    if not config["dev"] or not config["enable_official_trial"]:
        parser.error("development flags required")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}", config["owner"]):
        parser.error("invalid owner")
    if not 1 <= config["port"] <= 65535:
        parser.error("invalid port")
    for field in ("harness_root", "plugin_worktree", "runtime_root", "state_dir"):
        path = Path(config[field])
        if not path.is_absolute() or any(c in str(path) for c in "\n\r'\x00"):
            parser.error("invalid directory")
        config[field] = str(path.resolve())
    for value in config["origin"]:
        if not valid_authority(value, origin=True):
            parser.error("invalid Origin")
    for value in config["host"]:
        if not valid_authority(value, origin=False, port=config["port"]):
            parser.error("invalid Host")
    return config


def valid_authority(value, *, origin, port=None):
    try:
        parsed = urlsplit(value if origin else "//" + value)
        host = parsed.hostname or ""
        local = host == "localhost" or ipaddress.ip_address(host).is_loopback
        return bool(
            local and parsed.port and (port is None or parsed.port == port)
            and not parsed.username and not parsed.password and not parsed.path
            and not parsed.query and not parsed.fragment and not any(c.isspace() for c in value)
            and (parsed.scheme in ("http", "https") if origin else not parsed.scheme)
            and value == ((parsed.scheme + "://") if origin else "") + parsed.netloc
        )
    except ValueError:
        return False


def load_dependencies():
    sys.path.insert(0, str(SERVICE_ROOT))
    from app.api.main import create_app
    from app.runtime.trial_budget import TrialBudgetManager
    from uvicorn import run
    return create_app, TrialBudgetManager, run


def git_output(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True,
        timeout=10, check=True, env=dict(os.environ),
    )
    return result.stdout.strip()


def verify_sources(config):
    from app.integration import worker
    if worker.LOCKED_HARNESS_COMMIT != HARNESS_COMMIT or worker.ACCEPTED_PLUGIN_COMMIT != PLUGIN_COMMIT:
        raise ValueError("upstream pin requires explicit Codex review")
    versions = worker.verify_upstream(config["harness_root"], config["plugin_worktree"])
    if versions != {"harnessCommit": HARNESS_COMMIT, "pluginCommit": PLUGIN_COMMIT}:
        raise ValueError("upstream pin mismatch")
    if git_output(config["harness_root"], "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("unreviewed Harness changes")
    if git_output(config["plugin_worktree"], "status", "--porcelain", "--untracked-files=all", "--", "agent-plugins/studypilot"):
        raise ValueError("unreviewed control plugin changes")
    return versions


def inspect_assembly(config):
    """Build with an empty key in a disposable directory; never execute command."""
    from app.integration.worker import build_worker_command
    versions = verify_sources(config)
    driver_dir = SERVICE_ROOT / "app/integration"
    with tempfile.TemporaryDirectory(prefix="studypilot-official-preflight-") as directory:
        root = Path(directory)
        command, env = build_worker_command(
            session_id="preflight", runtime_root=root,
            harness_root=config["harness_root"], plugin_worktree=config["plugin_worktree"],
            mock_requests="", api_key=None, mode="deepseek-official",
        )
        profile = root / "preflight/home/profiles/m1z1"
        package = json.loads((profile / "package.json").read_text())
        expected_package = {"name": "dsh-profile-m1z1", "private": True, "dsh": {"profile": {"bundles": BUNDLES}}}
        if package != expected_package:
            raise ValueError("unknown profile fields or incomplete SDK assembly")
        expected_command = [shutil.which("node"), "--import", str(driver_dir / "official_transport.mjs"),
                            str(Path(config["harness_root"]) / "apps/cli/lib/bin.js"), "--profile", "m1z1"]
        expected_env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
        expected_env.update({
            "DSH_HOME": str(root / "preflight/home"), "HOME": str(root / "preflight/home"),
            "DSH_STUDYPILOT_PROJECTION_DIR": str(root / "preflight/projections"),
            "DSH_TELEMETRY_DISABLED": "1", "DEEPSEEK_API_KEY": "", "STUDYPILOT_DEEPSEEK_KEY": "",
            "STUDYPILOT_OFFICIAL_TRANSPORT": "1", "STUDYPILOT_OFFICIAL_SESSION": "preflight",
            "STUDYPILOT_OFFICIAL_TASK_PREVIEW": "0", "STUDYPILOT_OFFICIAL_MODEL": "deepseek-flash",
            "STUDYPILOT_OFFICIAL_MAX_TOKENS": "2048", "STUDYPILOT_OFFICIAL_REASONING_EFFORT": "off",
            "STUDYPILOT_BUSINESS_SOURCE": "synthetic-fixture",
        })
        if command != expected_command or env != expected_env:
            raise ValueError("unknown worker command/environment or credential/test-target override")
        patch = (profile / "cordis.patch.yml").read_text()
        # M2-Z3: reviewed M2-D1 plugin ships the base sdk-derived bundle patch;
        # this generated overlay whole-row replaces the control config (trusted
        # businessSource) and inserts ONLY the real worker driver.
        expected = (
            "# M2-Z3 trusted generated profile overlay (reviewed sdk-derived M2-D1 bundle).\n"
            "- id: llm-deepseek\n  disabled: false\n  config:\n"
            "    protocol: chat-completions\n    baseURL: 'https://api.deepseek.com'\n"
            "    apiKeyEnv: STUDYPILOT_DEEPSEEK_KEY\n    thinking: disabled\n"
            "    reasoningEffort: off\n    maxTokens: 2048\n"
            "    retryPolicy:\n      mode: normal\n      maxRetries: 0\n\n"
            "- id: agent-default-model\n  config:\n    provider: deepseek-official\n    model: 'deepseek-flash'\n\n"
            "- id: compaction-basic\n  config:\n"
            "    maxTokens: 2048\n    compactionRetries: 0\n    maxOverflowRetries: 1\n"
            "- id: studypilot-control\n  config:\n"
            "    provider: deepseek-official\n    model: deepseek-flash\n"
            "    maxTokens: 2048\n    businessSource: synthetic-fixture\n"
            "- insert:\n    - id: studypilot-worker-driver\n"
            f"      name: '{driver_dir / 'worker_driver.mjs'}'\n"
            "      config:\n        transport: official\n        provider: deepseek-official\n        model: 'deepseek-flash'\n"
            "        businessSource: synthetic-fixture\n"
        )
        if patch != expected:
            raise ValueError("unknown provider overlay fields, rows, endpoint, or model")
        link = profile / "node_modules/@studypilot/m1-control"
        if not link.is_symlink() or link.resolve() != Path(config["plugin_worktree"]) / "agent-plugins/studypilot":
            raise ValueError("control plugin assembly mismatch")
    return {**versions, "provider": "deepseek-official", "model": "deepseek-flash",
            "baseUrl": "https://api.deepseek.com", "protocol": "chat-completions", "profile": BUNDLES}


def print_pairing_notice(notice: dict, output_stream=sys.stdout) -> None:
    compare_code = notice.get("compareCode", "")
    origin = notice.get("origin", "")
    host = notice.get("host", "")
    owner = notice.get("owner", "")
    expires_at = notice.get("expiresAt", "")
    output_stream.write(
        f"\n[StudyPilot Local Pairing Request]\n"
        f"  Origin:       {origin}\n"
        f"  Host:         {host}\n"
        f"  Owner:        {owner}\n"
        f"  Compare Code: {compare_code}\n"
        f"  Expires At:   {expires_at}\n"
        f"To approve, enter: approve {compare_code}\n"
        f"To reject, enter:  reject {compare_code}\n\n"
    )
    output_stream.flush()


def pairing_console(manager, server, input_stream=sys.stdin, output_stream=sys.stdout, shutdown_fn=None) -> None:
    output_stream.write("Pairing console active. Type 'approve <compareCode>', 'reject <compareCode>', or 'quit'.\n")
    output_stream.flush()
    while not getattr(server, "should_exit", False):
        try:
            line = input_stream.readline()
        except (IOError, ValueError):
            break
        if not line:  # EOF
            if hasattr(manager, "revoke_all"):
                manager.revoke_all()
            if hasattr(server, "should_exit"):
                server.should_exit = True
            if callable(shutdown_fn):
                try:
                    shutdown_fn()
                except Exception:
                    pass
            break
        parts = line.strip().split()
        if not parts:
            continue
        cmd = parts[0].lower()
        if cmd == "approve" and len(parts) >= 2:
            code = parts[1].strip()
            ok = manager.approve(code) if hasattr(manager, "approve") else False
            if ok:
                output_stream.write(f"Pairing approved for code: {code}\n")
            else:
                output_stream.write("Pairing approval failed or code expired.\n")
            output_stream.flush()
        elif cmd == "reject" and len(parts) >= 2:
            code = parts[1].strip()
            ok = manager.reject(code) if hasattr(manager, "reject") else False
            if ok:
                output_stream.write(f"Pairing rejected for code: {code}\n")
            else:
                output_stream.write("Pairing rejection failed or code expired.\n")
            output_stream.flush()
        elif cmd in ("quit", "exit"):
            if hasattr(manager, "revoke_all"):
                manager.revoke_all()
            if hasattr(server, "should_exit"):
                server.should_exit = True
            output_stream.write("Pairing console exited.\n")
            output_stream.flush()
            if callable(shutdown_fn):
                try:
                    shutdown_fn()
                except Exception:
                    pass
            break
        else:
            output_stream.write("Commands: approve <compareCode> | reject <compareCode> | quit\n")
            output_stream.flush()


def direct_console(server, input_stream=sys.stdin, output_stream=sys.stdout, shutdown_fn=None) -> None:
    output_stream.write("Local-direct console active. Type 'quit' or 'exit' to stop the service.\n")
    output_stream.flush()
    while not getattr(server, "should_exit", False):
        try:
            line = input_stream.readline()
        except (IOError, ValueError):
            break
        if not line:  # EOF
            if hasattr(server, "should_exit"):
                server.should_exit = True
            if callable(shutdown_fn):
                try:
                    shutdown_fn()
                except Exception:
                    pass
            break
        parts = line.strip().split()
        if not parts:
            continue
        cmd = parts[0].lower()
        if cmd in ("quit", "exit"):
            if hasattr(server, "should_exit"):
                server.should_exit = True
            output_stream.write("Local-direct console exited.\n")
            output_stream.flush()
            if callable(shutdown_fn):
                try:
                    shutdown_fn()
                except Exception:
                    pass
            break
        else:
            output_stream.write("Commands: quit | exit\n")
            output_stream.flush()


def main(argv=None):
    strip_environment()
    config = parse_args(argv)
    stage = "dependencies"
    try:
        create_app, budget_factory, run = load_dependencies()
        stage = "assembly (requires accepted clean upstream pins; pending pins require Codex review)"
        assembly = inspect_assembly(config)
        stage = "existing shared ledger (no initialization or reset; reconciliation required if unavailable)"
        budget = budget_factory()
        state = budget.get_state()
        if state.remaining_cny <= 0:
            raise ValueError("budget blocked or exhausted")
        report = {
            "status": "configured-awaiting-ui-key", "realProviderRequestVerified": False,
            "assembly": assembly,
            "budget": {"ledger": str(budget.file_path), "batchId": state.batch_id,
                       "totalCny": str(state.total_budget_cny), "spentCny": str(state.spent_cny),
                       "reservedCny": str(state.reserved_cny), "remainingCny": str(state.remaining_cny),
                       "dispatches": state.dispatches},
        }
        if config["preflight"]:
            print(json.dumps(report, indent=2))
            return 0
        stage = "application assembly"
        app = create_app(
            state_dir=Path(config["state_dir"]),
            integration={"runtime_root": config["runtime_root"], "harness_root": config["harness_root"],
                         "plugin_worktree": config["plugin_worktree"], "mock_requests": ""},
            official_trial={"enabled": True, "owner": config["owner"],
                            "allowed_origins": tuple(config["origin"]), "allowed_hosts": tuple(config["host"])},
            trial_budget_manager=budget,
            official_only=True,
            pairing_enabled=not config["local_direct"],
            local_direct_enabled=config["local_direct"],
        )
        if config["local_direct"]:
            print("Official trial configured in local-direct mode; no pairing/compare code required, "
                  "only verified loopback Origin/Host. No real request verified.")
        else:
            print("Official trial configured in local pairing mode; waiting for browser connection. No real request verified.")
        app_state = getattr(app, "state", None)
        pairing_manager = getattr(app_state, "local_pairing", None) if app_state else None
        if not config["local_direct"] and pairing_manager and hasattr(pairing_manager, "set_notice_callback"):
            pairing_manager.set_notice_callback(lambda n: print_pairing_notice(n, sys.stdout))

        server_state = SimpleNamespace(should_exit=False)
        def _shutdown_listener():
            import signal
            try:
                os.kill(os.getpid(), signal.SIGINT)
            except Exception:
                pass

        if config["local_direct"]:
            # 直连模式不需要配对控制台；仍监听 EOF/quit 以便关闭服务。
            console_thread = threading.Thread(
                target=direct_console,
                args=(server_state, sys.stdin, sys.stdout, _shutdown_listener),
                daemon=True,
            )
        else:
            console_thread = threading.Thread(
                target=pairing_console,
                args=(pairing_manager, server_state, sys.stdin, sys.stdout, _shutdown_listener),
                daemon=True,
            )
        console_thread.start()

        stage = "local listener"
        run(app, host=config["bind"], port=config["port"], reload=False, workers=1,
            access_log=False, log_config=None, log_level="warning", proxy_headers=False, server_header=False)
        server_state.should_exit = True
        return 0
    except (Exception, KeyboardInterrupt):
        print(f"Official trial refused during {stage}.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
