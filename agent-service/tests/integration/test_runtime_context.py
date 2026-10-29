"""Dependency handoff: exact accepted pin and append-only runtime facts, no model request."""
from pathlib import Path
import subprocess

from app.integration import worker

NEW_PIN = 'afb8b62e7848286e6a955cefc019f3cfe2d57732'


def test_worker_and_launcher_share_new_reviewed_exact_pin():
    import importlib.util
    script = Path(__file__).resolve().parents[2] / 'scripts/official_trial.py'
    spec = importlib.util.spec_from_file_location('official_trial_handoff', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert worker.ACCEPTED_PLUGIN_COMMIT == module.PLUGIN_COMMIT == NEW_PIN


def test_driver_appends_trusted_runtime_section_without_replacing_persona():
    driver = Path(worker.__file__).with_name('worker_driver.mjs')
    program = '''
import assert from 'node:assert/strict';
const driver = await import(process.argv[1]);
for (const [transport, provider, model] of [['fake-wire','deepseek-official','deepseek-flash'],['official','deepseek-official','deepseek-flash'],['offline-mock','mock','mock-m1']]) {
  const sections = [];
  driver.registerRuntimeContext({systemPrompt:{section: s => sections.push(s)}}, {transport,provider,model});
  assert.equal(sections.length,1);
  assert.equal(sections[0].name,'studypilot:runtime-source');
  assert.equal(sections[0].complete,undefined);
  assert.ok(sections[0].text.includes(transport));
  assert.ok(sections[0].text.includes(provider));
  assert.ok(sections[0].text.includes(model));
  if (transport === 'fake-wire') assert.ok(sections[0].text.includes('不是真实模型'));
}
assert.throws(() => driver.registerRuntimeContext({systemPrompt:{section(){}}}, {transport:'official',provider:'evil',model:'evil'}));
'''
    result = subprocess.run(['node', '--input-type=module', '-e', program, driver.as_uri()], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
