"""Run the isolated M4 browser scenario using a fixed local Git candidate."""
import json
import re
import sys
from pathlib import Path
import subprocess
from run_m3_browser_parent import ROOT, runner, LOCKED_HARNESS_COMMIT, ACCEPTED_PLUGIN_COMMIT

if __name__ == '__main__':
    if len(sys.argv) != 3 or not re.fullmatch(r'[0-9a-f]{40}', sys.argv[1]):
        raise SystemExit('usage: run_m4_browser_parent.py FULL_CANDIDATE_SHA EVIDENCE_DIR')
    paths = ['agent-service/app', 'agent-service/tests/integration', 'backend/src', 'web/src']
    if subprocess.check_output(['git', 'status', '--porcelain', '--', *paths], cwd=ROOT).strip():
        raise SystemExit('Commit the M4 candidate before running the fixture')
    runner.JAVA_WORKTREE = runner.FRONTEND_WORKTREE = ROOT
    runner.PLUGIN_WORKTREE = Path('/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger')
    runner.CHILD_DRIVER = Path(__file__).with_name('run_m4_browser_child.py')
    runner.DEFAULT_RUNS_ROOT = ROOT / '.studypilot-runtime/m4-codex-browser-runs'
    runner.EXPECTED_COMMITS = {
        'frontend': (ROOT, sys.argv[1]), 'java': (ROOT, sys.argv[1]),
        'plugin': (runner.PLUGIN_WORKTREE, ACCEPTED_PLUGIN_COMMIT),
        'harness': (runner.HARNESS_ROOT, LOCKED_HARNESS_COMMIT),
    }
    result = runner.run_parent_orchestration(
        evidence_copy_dir=Path(sys.argv[2]),
        extra_maven_args=('-Dstudypilot.harness.m3=true', '-Dstudypilot.harness.task-actions-enabled=true',
                          '-Dstudypilot.roadmap.schedule-refresh-delay-ms=120000'),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['status'] == 'ok' else 1)
