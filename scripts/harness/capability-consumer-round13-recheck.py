from pathlib import Path
import subprocess, tempfile, shutil, json
r=Path('/Users/moxiao/IdeaProjects/StudyPilot');z=r.parent/'project-harness-h02-zcode';m=r.parent/'project-harness-h02-minimax';d=r.parent/'project-harness-h02-deepseek'
out=z/'scripts/harness/capability-consumer-round13-recheck.results.json'
with tempfile.TemporaryDirectory(prefix='h02-r8-') as td:
 t=Path(td);shutil.copytree(z/'backend/src/main/java',t/'backend/src/main/java');(t/'web/src/app').mkdir(parents=True);shutil.copy2(z/'web/src/app/router.ts',t/'web/src/app/router.ts');shutil.copytree(z/'scripts/harness',t/'scripts/harness');(t/'docs/verification/harness').mkdir(parents=True)
 coverage=json.loads((z/'docs/verification/harness/h02-business-coverage.json').read_text());results=[]
 ctrl=t/'backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapController.java';dto=t/'backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapMapResponse.java';cs=ctrl.read_text();ds=dto.read_text()
 def check(name,expected='reject',mut=None,csrc=None,dsrc=None):
  c=json.loads(json.dumps(coverage))
  if mut:mut(c)
  cp=t/'docs/verification/harness/h02-business-coverage.json';cp.write_text(json.dumps(c));ctrl.write_text(csrc or cs);dto.write_text(dsrc or ds)
  args=['node',str(t/'scripts/harness/capability-consumer-verify.mjs'),'--manifest',str(m/'contracts/agent-capabilities/generated/manifest.json'),'--schema',str(m/'contracts/agent-capabilities/manifest.schema.json'),'--metadata',str(d/'contracts/agent-capabilities/metadata.yaml'),'--coverage',str(cp),'--fixtures',str(z/'scripts/harness/capability-consumer-fixtures.json'),'--descriptors',str(m/'contracts/agent-capabilities/generated/descriptors.json')]
  x=subprocess.run(args,cwd=z,text=True,capture_output=True);actual='accept' if x.returncode==0 else 'reject';results.append(dict(name=name,expected=expected,actual=actual,passed=expected==actual,exit=x.returncode,stderr=x.stderr[-1800:]));print(name,actual,flush=True)
 check('current exact-source baseline','accept')
 check('old wrong endpoint',mut=lambda c:c['authoritative_facts_sources'][0].update(endpoint='GET /api/roadmaps/current/nodes/{nodeId}'))
 check('old invented field',mut=lambda c:c['authoritative_facts_sources'][0].update(keyFields=['invented_progress_value']))
 check('empty authoritative fields',mut=lambda c:c['authoritative_facts_sources'][0].update(keyFields=[]))
 check('omitted roadmap fact',mut=lambda c:c['authoritative_facts_sources'].pop(0))
 assert 'return queryService.currentMap(user.id());' in cs
 check('wrong receiver for same method',csrc=cs.replace('return queryService.currentMap(user.id());','return unrelatedService.currentMap(user.id());'))
 check('generic get bypasses expected delegation',csrc=cs.replace('return queryService.currentMap(user.id());','return unrelatedService.get(user.id());'))
 check('ignored serialized metric field',dsrc=ds.replace('int completedRequiredNodes,','@com.fasterxml.jackson.annotation.JsonIgnore int completedRequiredNodes,'))
 check('renamed serialized metric field',dsrc=ds.replace('int completedRequiredNodes,','@com.fasterxml.jackson.annotation.JsonProperty("actualCompleted") int completedRequiredNodes,'))
 out.write_text(json.dumps({'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=z,text=True).strip(),'source_mutations':'isolated disposable Java copies only, no production files modified','results':results},ensure_ascii=False,indent=2)+'\n')

assert all(item['passed'] for item in results), 'Unexpected CLI control outcome'
