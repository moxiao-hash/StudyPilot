"""Pinned M3 browser/H2 fixture, with the accepted ownership and secret handoff runner."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[2]
ROOT = SERVICE_ROOT.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))
from app.integration.worker import ACCEPTED_PLUGIN_COMMIT, LOCKED_HARNESS_COMMIT
from tests.integration import run_m2_codex_browser_parent as runner


def run(candidate: str, evidence: Path | None = None) -> dict:
    if not re.fullmatch(r'[0-9a-f]{40}', candidate):
        raise ValueError('M3 requires an explicit full candidate commit')
    paths = ['agent-service/app', 'agent-service/tests/integration', 'backend/src',
             'web/src', 'web/tests/floating-agent', 'contracts/agent-capabilities/generated']
    changed = subprocess.check_output(['git', 'status', '--porcelain', '--', *paths], cwd=ROOT, text=True)
    if changed.strip():
        raise RuntimeError('M3 code or fixture differs from the committed candidate; save/review it before running')
    runner.JAVA_WORKTREE = ROOT
    runner.FRONTEND_WORKTREE = ROOT
    runner.PLUGIN_WORKTREE = ROOT.parent / 'm3-j3-durable-ledger'
    runner.CHILD_DRIVER = Path(__file__).with_name('run_m3_browser_child.py')
    runner.DEFAULT_RUNS_ROOT = ROOT / '.studypilot-runtime/m3-codex-browser-runs'
    runner.EXPECTED_COMMITS = {
        'frontend': (ROOT, candidate), 'java': (ROOT, candidate),
        'plugin': (runner.PLUGIN_WORKTREE, ACCEPTED_PLUGIN_COMMIT),
        'harness': (runner.HARNESS_ROOT, LOCKED_HARNESS_COMMIT),
    }
    result = runner.run_parent_orchestration(
        evidence_copy_dir=evidence,
        timeout_seconds=160.0,
        extra_maven_args=('-Dstudypilot.harness.m3=true',
                          '-Dstudypilot.roadmap.schedule-refresh-delay-ms=120000'),
    )
    after = subprocess.check_output(['git', 'status', '--porcelain', '--', *paths], cwd=ROOT, text=True)
    result.update(phase='M3', candidate=candidate, sourcesUnchanged=not after.strip())
    if after.strip():
        result['status'] = 'fail'
    target = evidence or Path(result['runDir'])
    target.mkdir(parents=True, exist_ok=True)
    (target / 'm3-browser-summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        raise SystemExit('usage: run_m3_browser_parent.py FULL_CANDIDATE_SHA [EVIDENCE_DIR]')
    summary = run(sys.argv[1], Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else None)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if summary['status'] == 'ok' else 1)
