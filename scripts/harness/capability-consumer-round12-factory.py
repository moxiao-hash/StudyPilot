from pathlib import Path
import subprocess, tempfile, shutil, json

r = Path('/Users/moxiao/IdeaProjects/StudyPilot')
z = r.parent / 'project-harness-h02-zcode'
m = r.parent / 'project-harness-h02-minimax'
d = r.parent / 'project-harness-h02-deepseek'
out = Path('/tmp/h02-zcode-round12-factory.json')

with tempfile.TemporaryDirectory(prefix='h02-r12-factory-') as td:
    t = Path(td)
    shutil.copytree(z / 'backend/src/main/java', t / 'backend/src/main/java')
    (t / 'web/src/app').mkdir(parents=True)
    shutil.copy2(z / 'web/src/app/router.ts', t / 'web/src/app/router.ts')
    shutil.copytree(z / 'scripts/harness', t / 'scripts/harness')
    (t / 'docs/verification/harness').mkdir(parents=True)

    coverage = json.loads((z / 'docs/verification/harness/h02-business-coverage.json').read_text())
    results = []

    ctrl = t / 'backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapController.java'
    dto = t / 'backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapMapResponse.java'
    cs = ctrl.read_text()
    ds = dto.read_text()
    tasks = t / 'backend/src/main/java/com/moxiao/studypilot/learning/api/LearningTaskController.java'
    ts = tasks.read_text()
    factory = t / 'backend/src/main/java/com/moxiao/studypilot/learning/api/LearningTaskResponse.java'
    fsrc = factory.read_text()
    assert 'LearningTaskResponse::from' in ts

    def check(name, expected='reject', mut=None, csrc=None, dsrc=None, tsrc=None, fs=None):
        c = json.loads(json.dumps(coverage))
        if mut:
            mut(c)
        cp = t / 'docs/verification/harness/h02-business-coverage.json'
        cp.write_text(json.dumps(c))
        ctrl.write_text(csrc or cs)
        dto.write_text(dsrc or ds)
        tasks.write_text(tsrc or ts)
        factory.write_text(fs or fsrc)
        args = [
            'node',
            str(t / 'scripts/harness/capability-consumer-verify.mjs'),
            '--manifest', str(m / 'contracts/agent-capabilities/generated/manifest.json'),
            '--schema', str(m / 'contracts/agent-capabilities/manifest.schema.json'),
            '--metadata', str(d / 'contracts/agent-capabilities/metadata.yaml'),
            '--coverage', str(cp),
            '--fixtures', str(z / 'scripts/harness/capability-consumer-fixtures.json'),
            '--descriptors', str(m / 'contracts/agent-capabilities/generated/descriptors.json')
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
        print(f"[{'PASS' if passed else 'FAIL'}] {name} -> expected: {expected}, actual: {actual} (exit {x.returncode})", flush=True)

    check('current exact-source baseline', 'accept')
    check('existing DTO nonexistent factory method', 'reject', tsrc=ts.replace('LearningTaskResponse::from', 'LearningTaskResponse::of'))
    check('factory from discards entity and returns null', 'reject', fs=fsrc[:fsrc.index('        return new LearningTaskResponse(')] + '        return null;\n    }\n}\n')

    output_data = {
        'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=z, text=True).strip(),
        'source_mutations': 'isolated disposable Java copies only, no production files modified',
        'results': results
    }
    out.write_text(json.dumps(output_data, ensure_ascii=False, indent=2) + '\n')
    print(f"\nWritten results to {out}")
