from pathlib import Path
import subprocess, tempfile, shutil, json

r = Path('/Users/moxiao/IdeaProjects/StudyPilot')
z = r / '.worktrees/h02-zcode'
m = r / '.worktrees/h02-minimax'
d = r / '.worktrees/h02-deepseek'
out = z / 'scripts/harness/capability-consumer-final-governance.results.json'

with tempfile.TemporaryDirectory(prefix='h02-fg2-') as td:
    t = Path(td)
    shutil.copytree(z / 'backend/src/main/java', t / 'backend/src/main/java')
    (t / 'web/src/app').mkdir(parents=True)
    shutil.copy2(z / 'web/src/app/router.ts', t / 'web/src/app/router.ts')
    shutil.copytree(z / 'scripts/harness', t / 'scripts/harness')
    (t / 'docs/verification/harness').mkdir(parents=True)

    committed_manifest = m / 'contracts/agent-capabilities/generated/manifest.json'
    committed_descriptors = m / 'contracts/agent-capabilities/generated/descriptors.json'
    committed_schema = m / 'contracts/agent-capabilities/manifest.schema.json'
    committed_metadata = d / 'contracts/agent-capabilities/metadata.yaml'

    coverage = json.loads((z / 'docs/verification/harness/h02-business-coverage.json').read_text())
    results = []

    def check(name, expected='reject', mut_cov=None, mut_man=None, custom_man_path=None):
        c = json.loads(json.dumps(coverage))
        if mut_cov:
            mut_cov(c)
        cp = t / 'docs/verification/harness/h02-business-coverage.json'
        cp.write_text(json.dumps(c))

        if custom_man_path:
            man_path = custom_man_path
        elif mut_man:
            mut_m = json.loads(committed_manifest.read_text())
            mut_man(mut_m)
            mut_p = t / f'mut-{len(results)}.json'
            mut_p.write_text(json.dumps(mut_m))
            man_path = str(mut_p)
        else:
            man_path = str(committed_manifest)

        args = [
            'node',
            str(t / 'scripts/harness/capability-consumer-verify.mjs'),
            '--manifest', man_path,
            '--schema', str(committed_schema),
            '--metadata', str(committed_metadata),
            '--coverage', str(cp),
            '--fixtures', str(z / 'scripts/harness/capability-consumer-fixtures.json'),
            '--descriptors', str(committed_descriptors)
        ]
        x = subprocess.run(args, cwd=z, text=True, capture_output=True)
        actual = 'accept' if x.returncode == 0 else 'reject'
        passed = (expected == actual)
        results.append(dict(
            name=name,
            expected=expected,
            actual=actual,
            passed=passed,
            exit=x.returncode,
            stderr=x.stderr[-1800:]
        ))
        status = 'PASS' if passed else 'FAIL'
        print(f"[{status}] {name} => expected: {expected}, actual: {actual} (exit {x.returncode})", flush=True)

    # 1. Genuine positive baseline with committed MiniMax stage 2 manifest and DeepSeek F-G1 metadata
    check('current exact-source baseline with committed MiniMax and DeepSeek files', 'accept')

    # 2. F-G2 negative controls: Checkin endpoint & handler mutations
    def mut_checkin_ep(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'CHECKIN_SUMMARY_SUBMIT')
        op['endpoint'] = 'POST /api/roadmap/nodes/{id}/checkin'
    check('mismatched checkin endpoint (old fictional POST /api/roadmap/nodes/{id}/checkin)', 'reject', mut_cov=mut_checkin_ep)

    def mut_checkin_handler(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'CHECKIN_SUMMARY_SUBMIT')
        op['controller'] = 'RoadmapLearningLoopController.submitCheckin'
    check('mismatched checkin handler (old fictional submitCheckin)', 'reject', mut_cov=mut_checkin_handler)

    # 3. F-G2 negative controls: Artifact accept handler mutation
    def mut_artifact_handler(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'ACCEPT_ARTIFACT_SUBMISSION')
        op['controller'] = 'RoadmapArtifactController.acceptArtifact'
    check('mismatched artifact accept handler (old fictional acceptArtifact)', 'reject', mut_cov=mut_artifact_handler)

    # 4. F-G2 negative controls: Quiz endpoint & handler mutations
    def mut_quiz_ep(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'QUIZ_SUBMISSION')
        op['endpoint'] = 'POST /api/quizzes/{id}/submit'
    check('mismatched quiz endpoint (old fictional POST /api/quizzes/{id}/submit)', 'reject', mut_cov=mut_quiz_ep)

    def mut_quiz_handler(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'QUIZ_SUBMISSION')
        op['controller'] = 'QuizController.submitQuiz'
    check('mismatched quiz handler (old fictional submitQuiz)', 'reject', mut_cov=mut_quiz_handler)

    # 5. F-G2 negative controls: Grant endpoint & handler mutations
    def mut_grant_ep(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'GOVERNANCE_GRANT_APPROVAL')
        op['endpoint'] = 'POST /api/agent/grants'
    check('mismatched grant endpoint (old fictional POST /api/agent/grants)', 'reject', mut_cov=mut_grant_ep)

    def mut_grant_handler(c):
        op = next(o for o in c['user_exclusive_operations'] if o['action'] == 'GOVERNANCE_GRANT_APPROVAL')
        op['controller'] = 'AgentGrantController.approveGrant'
    check('mismatched grant handler (old fictional approveGrant)', 'reject', mut_cov=mut_grant_handler)

    # 6. F-G2 negative controls: isAgentCallable: true
    def mut_callable(c):
        c['user_exclusive_operations'][0]['isAgentCallable'] = True
    check('user-exclusive action marked isAgentCallable: true', 'reject', mut_cov=mut_callable)

    # 7. F-G2 negative controls: missing required action
    def mut_missing_action(c):
        c['user_exclusive_operations'].pop(0)
    check('omitted user-exclusive operation', 'reject', mut_cov=mut_missing_action)

    # 8. F-G2 negative controls: fabricated defenseMechanism text
    def mut_fabricated_defense(c):
        c['user_exclusive_operations'][0]['defenseMechanism'] = 'magic token bypasses user authentication'
    check('user-exclusive action declares fabricated defense text', 'reject', mut_cov=mut_fabricated_defense)

    # 9. F-G2 negative controls: Java source defense unproven (remove @AuthenticationPrincipal)
    quiz_file = t / 'backend/src/main/java/com/moxiao/studypilot/assessment/api/QuizController.java'
    quiz_src = quiz_file.read_text()
    try:
        quiz_file.write_text(quiz_src.replace('@AuthenticationPrincipal AuthenticatedUser user,', ''))
        check('handler missing @AuthenticationPrincipal in Java source', 'reject')
    finally:
        quiz_file.write_text(quiz_src)

    # 10. F-G2 negative controls: swapped endpoint and controller between actions (QUIZ_SUBMISSION and GOVERNANCE_GRANT_APPROVAL)
    def mut_swap_actions(c):
        q = next(o for o in c['user_exclusive_operations'] if o['action'] == 'QUIZ_SUBMISSION')
        g = next(o for o in c['user_exclusive_operations'] if o['action'] == 'GOVERNANCE_GRANT_APPROVAL')
        tmp_ep = q['endpoint']
        tmp_ctrl = q['controller']
        q['endpoint'] = g['endpoint']
        q['controller'] = g['controller']
        g['endpoint'] = tmp_ep
        g['controller'] = tmp_ctrl
    check('swapped endpoint and controller between QUIZ_SUBMISSION and GOVERNANCE_GRANT_APPROVAL', 'reject', mut_cov=mut_swap_actions)

    # 11. F-G1 governance check: schedule.unfinished.get changed from pending back to allowed (legacy 28/33/4 branch rejected)
    def mut_schedule_allowed(m):
        tool = next(x for x in m['tools'] if x['name'] == 'schedule.unfinished.get')
        tool['exposure'] = {'state': 'allowed', 'reason': 'legacy exposure'}
    check('schedule.unfinished.get changed from pending to allowed (legacy 28/33/4 rejected)', 'reject', mut_man=mut_schedule_allowed)

    # 12. F-G1/F-G2 coverage_summary negative control: stale allowed_tools_count (28 instead of 27)
    def mut_stale_allowed_summary(c):
        c['coverage_summary']['allowed_tools_count'] = 28
    check('stale coverage_summary allowed_tools_count (28 instead of 27)', 'reject', mut_cov=mut_stale_allowed_summary)

    # 13. F-G1/F-G2 coverage_summary negative control: stale pending_tools_count (4 instead of 5)
    def mut_stale_pending_summary(c):
        c['coverage_summary']['pending_tools_count'] = 4
    check('stale coverage_summary pending_tools_count (4 instead of 5)', 'reject', mut_cov=mut_stale_pending_summary)

    # 14. cross_contract_provenance negative control: stale deepseek metadata hash (0c5f...)
    def mut_stale_metadata_prov(c):
        c['cross_contract_provenance']['deepseek']['metadata_sha256'] = '0c5f714d0c28c9788c31cf4ba45d0c945f2c52d91c0610fa8a1a0a6b34d4741a'
    check('stale cross_contract_provenance deepseek metadata_sha256', 'reject', mut_cov=mut_stale_metadata_prov)

    # 15. cross_contract_provenance negative control: stale minimax manifest hash (f1fe...)
    def mut_stale_manifest_prov(c):
        c['cross_contract_provenance']['minimax']['manifest_sha256'] = 'f1fe25dfdd90f2b9cb8abd93b7d9eacc7a246c8aa1dd9fa9006df2db4c761d1c'
    check('stale cross_contract_provenance minimax manifest_sha256', 'reject', mut_cov=mut_stale_manifest_prov)

    # 16. cross_contract_provenance negative control: stale minimax descriptors hash (90fa...)
    def mut_stale_descriptors_prov(c):
        c['cross_contract_provenance']['minimax']['descriptors_sha256'] = '90fa195637ee37c9958d2ccc6d6ab27b6a1dacb22cd8f43c89d014f74502ce9f'
    check('stale cross_contract_provenance minimax descriptors_sha256', 'reject', mut_cov=mut_stale_descriptors_prov)

    # 17. Stale upstream manifest with old metadata_hash
    def mut_stale_manifest_metadata_hash(m):
        m['sources']['metadata_hash'] = '0c5f714d0c28c9788c31cf4ba45d0c945f2c52d91c0610fa8a1a0a6b34d4741a'
    check('stale manifest sources.metadata_hash blocked with ERR_STALE_SOURCE_HASH', 'reject', mut_man=mut_stale_manifest_metadata_hash)

    # 18. cross_contract_provenance negative control: stale head_commit with new hash (d2511d2 with 6c467e...)
    def mut_stale_commit_prov(c):
        c['cross_contract_provenance']['deepseek']['head_commit'] = 'd2511d296f71619270c0e370702d4a8e09f40b1b'
        c['cross_contract_provenance']['deepseek']['semantics_sha256'] = '6c467e699583ad4096532ed82947ebefdfd53702d227b7e2a704c98ecd0d7cd3'
    check('stale head_commit with new hash rejected (d2511d2 with 6c467e...)', 'reject', mut_cov=mut_stale_commit_prov)

    out.write_text(json.dumps({
        'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=z, text=True).strip(),
        'source_mutations': 'isolated disposable Java/manifest copies only, no production files modified',
        'results': results
    }, ensure_ascii=False, indent=2) + '\n')

    assert all(item['passed'] for item in results), 'Unexpected final governance control outcome'
    print(f"\nAll {len(results)}/{len(results)} final governance checks PASSED.")
