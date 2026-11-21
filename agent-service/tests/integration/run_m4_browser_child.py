"""Use the existing M3 browser fixture with its dedicated task-action mode."""
from pathlib import Path
from run_m3_browser_child import assemble, runner

if __name__ == '__main__':
    assemble()
    runner.PLUGIN_WORKTREE = Path('/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger')
    runner.HELPER_PATH = Path(__file__).with_name('m4_codex_browser_helper.mjs')
    runner.TASK_ACTION_FIXTURE = True
    runner.main()
