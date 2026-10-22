from pathlib import Path
import subprocess, tempfile, shutil, json
r=Path('/Users/moxiao/IdeaProjects/StudyPilot');z=r.parent/'project-harness-h02-zcode';m=r.parent/'project-harness-h02-minimax';d=r.parent/'project-harness-h02-deepseek'
out=z/'scripts/harness/capability-consumer-round13-factory-source.results.json'
with tempfile.TemporaryDirectory(prefix='h02-r8-') as td:
 t=Path(td);shutil.copytree(z/'backend/src/main/java',t/'backend/src/main/java');(t/'web/src/app').mkdir(parents=True);shutil.copy2(z/'web/src/app/router.ts',t/'web/src/app/router.ts');shutil.copytree(z/'scripts/harness',t/'scripts/harness');(t/'docs/verification/harness').mkdir(parents=True)
 coverage=json.loads((z/'docs/verification/harness/h02-business-coverage.json').read_text());results=[]
 ctrl=t/'backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapController.java';dto=t/'backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapMapResponse.java';cs=ctrl.read_text();ds=dto.read_text();tasks=t/'backend/src/main/java/com/moxiao/studypilot/learning/api/LearningTaskController.java';ts=tasks.read_text();factory=t/'backend/src/main/java/com/moxiao/studypilot/learning/api/LearningTaskResponse.java';fsrc=factory.read_text();assert 'LearningTaskResponse::from' in ts
 def check(name,expected='reject',mut=None,csrc=None,dsrc=None,tsrc=None,fs=None):
  c=json.loads(json.dumps(coverage))
  if mut:mut(c)
  cp=t/'docs/verification/harness/h02-business-coverage.json';cp.write_text(json.dumps(c));ctrl.write_text(csrc or cs);dto.write_text(dsrc or ds);tasks.write_text(tsrc or ts);factory.write_text(fs or fsrc)
  args=['node',str(t/'scripts/harness/capability-consumer-verify.mjs'),'--manifest',str(m/'contracts/agent-capabilities/generated/manifest.json'),'--schema',str(m/'contracts/agent-capabilities/manifest.schema.json'),'--metadata',str(d/'contracts/agent-capabilities/metadata.yaml'),'--coverage',str(cp),'--fixtures',str(z/'scripts/harness/capability-consumer-fixtures.json'),'--descriptors',str(m/'contracts/agent-capabilities/generated/descriptors.json')]
  x=subprocess.run(args,cwd=z,text=True,capture_output=True);actual='accept' if x.returncode==0 else 'reject';results.append(dict(name=name,expected=expected,actual=actual,passed=expected==actual,exit=x.returncode,stderr=x.stderr[-1800:]));print(name,actual,flush=True)
 check('current exact-source baseline','accept')
 check('commented constructor is not returned representation',fs=fsrc.replace('        return new LearningTaskResponse(', '        /* return new LearningTaskResponse(').replace('        );','        ); */\n        return null;'))
 check('factory conditional null path must fail closed',fs=fsrc.replace('        return new LearningTaskResponse(', '        if (System.nanoTime() > 0) return null;\n        return new LearningTaskResponse('))
 check('bare CR ends line comment before conditional path', fs=fsrc.replace('        return new', '        // comment\r if (entity == null) return null;\n        return new'))
 check('legal renamed source with inert comments', 'accept', fs=fsrc.replace('entity', 'source').replace('        return new', '        /* } return null; */ return new'))
 check('legal single-line complete factory', 'accept', fs=' '.join(fsrc.split()))
 check('partial constant field mapping', fs=fsrc.replace('entity.getTitle()', '"entity.getTitle()"'))
 check('wrong field mapping', fs=fsrc.replace('entity.getTitle()', 'entity.getId()'))
 check('source reassignment before construction', fs=fsrc.replace('        return new', '        entity = null;\n        return new'))
 check('string cannot provide fake constructor', fs=fsrc[:fsrc.index('        return new LearningTaskResponse(')] + '        String s = "return new LearningTaskResponse(entity.getId());";\n        return null;\n    }\n}\n')
 out.write_text(json.dumps({'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=z,text=True).strip(),'source_mutations':'isolated disposable Java copies only, no production files modified','results':results},ensure_ascii=False,indent=2)+'\n')

assert all(item['passed'] for item in results), 'Unexpected CLI control outcome'
