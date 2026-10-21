from pathlib import Path
import subprocess, tempfile, shutil, json

r = Path('/Users/moxiao/IdeaProjects/StudyPilot')
z = r.parent / 'project-harness-h02-zcode'
m = r.parent / 'project-harness-h02-minimax'
d = r.parent / 'project-harness-h02-deepseek'
out = z / 'scripts/harness/capability-consumer-final-governance.results.json'

with tempfile.TemporaryDirectory(prefix='h02-fg2-') as td:
    t = Path(td)
    shutil.copytree(z / 'backend/src/main/java', t / 'backend/src/main/java')
    (t / 'web/src/app').mkdir(parents=True)
    shutil.copy2(z / 'web/src/app/router.ts', t / 'web/src/app/router.ts')
    shutil.copytree(z / 'scripts/harness', t / 'scripts/harness')
    (t / 'docs/verification/harness').mkdir(parents=True)

    # Use candidate descriptors from fixed commit 6f131ec (hash: 90fa1956...)
    candidate_desc = t / 'candidate-descriptors.json'
    with open(candidate_desc, 'wb') as f_desc:
        subprocess.run(['git', '-C', str(m), 'show', '6f131ec:contracts/agent-capabilities/generated/descriptors.json'], stdout=f_desc, check=True)

    # Deterministically compile a valid manifest using minimax compiler and latest deepseek metadata in temporary directory
    temp_manifest = t / 'compiled-manifest.json'
    js_compile = f"""
    import {{ compileCapabilities }} from '{m}/scripts/compile-agent-capabilities.mjs';
    compileCapabilities({{
      descriptorsPath: '{candidate_desc}',
      metadataPath: '{d}/contracts/agent-capabilities/metadata.yaml',
      outputPath: '{temp_manifest}',
      sourceRoot: '{m}'
    }});
    """
    subprocess.run(['node', '--input-type=module', '-e', js_compile], cwd=m, check=True, capture_output=True)

    coverage = json.loads((z / 'docs/verification/harness/h02-business-coverage.json').read_text())
    results = []

    def check(name, expected='reject', mut_cov=None, mut_man=None, use_stale_manifest=False):
        c = json.loads(json.dumps(coverage))
        if mut_cov:
            mut_cov(c)
        cp = t / 'docs/verification/harness/h02-business-coverage.json'
        cp.write_text(json.dumps(c))

        if use_stale_manifest:
            man_path = str(m / 'contracts/agent-capabilities/generated/manifest.json')
        elif mut_man:
            mut_m = json.loads(temp_manifest.read_text())
            mut_man(mut_m)
            mut_p = t / f'mut-{len(results)}.json'
            mut_p.write_text(json.dumps(mut_m))
            man_path = str(mut_p)
        else:
            man_path = str(temp_manifest)

        args = [
            'node',
            str(t / 'scripts/harness/capability-consumer-verify.mjs'),
            '--manifest', man_path,
            '--schema', str(m / 'contracts/agent-capabilities/manifest.schema.json'),
            '--metadata', str(d / 'contracts/agent-capabilities/metadata.yaml'),
            '--coverage', str(cp),
            '--fixtures', str(z / 'scripts/harness/capability-consumer-fixtures.json'),
            '--descriptors', str(candidate_desc)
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

    # 1. Genuine positive baseline with F-G1 governance and F-G2 verified user-exclusive operations
    check('current exact-source baseline with F-G1/F-G2', 'accept')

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

    # 11. F-G1 governance check: uncompiled / stale upstream manifest explicitly blocked
    check('uncompiled upstream manifest blocked with ERR_STALE_SOURCE_HASH', 'reject', use_stale_manifest=True)

    # 12. F-G1 governance check: schedule.unfinished.get changed from pending back to allowed (legacy 28/33/4 branch rejected)
    def mut_schedule_allowed(m):
        t = next(x for x in m['tools'] if x['name'] == 'schedule.unfinished.get')
        t['exposure'] = {'state': 'allowed', 'reason': 'legacy exposure'}
    check('schedule.unfinished.get changed from pending to allowed (legacy 28/33/4 rejected)', 'reject', mut_man=mut_schedule_allowed)

    out.write_text(json.dumps({
        'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=z, text=True).strip(),
        'source_mutations': 'isolated disposable Java/manifest copies only, no production files modified',
        'results': results
    }, ensure_ascii=False, indent=2) + '\n')

    assert all(item['passed'] for item in results), 'Unexpected final governance control outcome'
    print(f"\nAll {len(results)}/{len(results)} final governance checks PASSED.")
