"""M3 fixture assembly, reusing the accepted M2 bounded ownership/stdio runner."""
from pathlib import Path
import sys

SERVICE_ROOT = Path(__file__).resolve().parents[2]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))
from tests.integration import run_m2_codex_browser_child as runner


def assemble():
    runner.PLUGIN_WORKTREE = SERVICE_ROOT.parent.parent / 'm3-j3-durable-ledger'
    runner.FRONTEND_WORKTREE = SERVICE_ROOT.parent
    runner.HELPER_PATH = Path(__file__).with_name('m3_codex_browser_helper.mjs')
    runner.DEFAULT_RUNS_ROOT = SERVICE_ROOT.parent / '.studypilot-runtime/m3-codex-browser-runs'
    correlate_m2 = runner.correlate_b1_b2_evidence

    def correlate(*, expected_node_id, alice_events, bob_events, mock_requests):
        first_question = next((e['sequence'] for e in alice_events if e.get('type') == 'CALL_STARTED'
                               and e.get('payload', {}).get('toolName') == 'ask_user_question'), None)
        base_events = [e for e in alice_events if first_question is None or e['sequence'] < first_question]
        result = correlate_m2(expected_node_id=expected_node_id, alice_events=base_events,
                              bob_events=bob_events, mock_requests=mock_requests)
        extra = [e for e in alice_events if first_question is not None and e['sequence'] >= first_question]
        started = [e for e in extra if e.get('type') == 'CALL_STARTED']
        finished = [e for e in extra if e.get('type') == 'CALL_FINISHED']
        names_by_id = {e.get('callId'): e.get('payload', {}).get('toolName') for e in started}
        names = set(names_by_id.values())
        finished_ids = {e.get('callId') for e in finished}
        required = {'ask_user_question', 'schedule.today.get', 'schedule.unfinished.get',
                    'assessment.wrong_questions.summary', 'learning.context.get'}
        result['checks']['m3_new_native_tool_loop_succeeded'] = (
            required <= names and None not in names_by_id
            and len(started) == len(finished) == len(names_by_id) == len(finished_ids)
            and finished_ids == names_by_id.keys()
            and all(e.get('payload', {}).get('status') == 'SUCCEEDED' for e in finished)
        )
        result['summary']['m3ToolNames'] = sorted(name for name in names if isinstance(name, str))
        result['summary']['m3CallResults'] = [{'toolName': names_by_id.get(e.get('callId')),
                                             'status': e.get('payload', {}).get('status')} for e in finished]
        result['all_passed'] = all(result['checks'].values())
        return result

    runner.correlate_b1_b2_evidence = correlate


if __name__ == '__main__':
    assemble()
    runner.main()
