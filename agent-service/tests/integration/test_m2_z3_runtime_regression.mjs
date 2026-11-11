#!/usr/bin/env node
/**
 * M2-Z3 runtime regression: run the accepted M2-D1 plugin's own ORIGINAL
 * DeepSeek Harness offline evidence (46 checks: multi-turn, Stop, cross-process
 * resume, messageId idempotency, closed terminal, H01 projection), then prove
 * the real worker_driver.mjs late `reflect.provide` registration works on a real
 * Cordis Context without a control-service dependency cycle.
 *
 * No real model, Java, DB, secret, or existing service is touched.
 */
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const SERVICE_ROOT = resolve(HERE, '..', '..')
const REVIEWED_PLUGIN_ROOT = '/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek/agent-plugins/studypilot'
const HARNESS_ROOT = '/Users/moxiao/Desktop/Deepseek Harness'
const EVIDENCE_PARENT = resolve(SERVICE_ROOT, '..', '.studypilot-runtime', 'm2-z3-runtime-runs')
const EVIDENCE_DIR = join(EVIDENCE_PARENT, `run-${randomUUID()}`)
mkdirSync(EVIDENCE_PARENT, { recursive: true })
mkdirSync(EVIDENCE_DIR, { recursive: false }) // refuse to reuse an existing run directory
const H01_VALIDATOR = '/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek/scripts/harness/runtime-contract.mjs'

const checks = []
function record(name, passed, observed) {
  checks.push({ name, passed: boolish(passed), observed })
  console.log(`${passed ? 'PASS' : 'FAIL'}  ${name}  ${JSON.stringify(observed)}`)
}
function boolish(v) { return Boolean(v) }

function run(cmd, args, opts = {}) {
  return spawnSync(cmd, args, { encoding: 'utf8', timeout: 240_000, ...opts })
}

// 1. Accepted plugin's own real-CLI offline evidence (46/46).
const evidence = run(process.execPath, [join(REVIEWED_PLUGIN_ROOT, 'tests', 'run-offline-evidence.mjs')], {
  env: { ...process.env, HARNESS_ROOT, M1D1_EVIDENCE_DIR: EVIDENCE_DIR },
  cwd: REVIEWED_PLUGIN_ROOT,
})
const out = `${evidence.stdout || ''}\n${evidence.stderr || ''}`
const passLines = (out.match(/^PASS\s+/gm) || []).length
const failLines = (out.match(/^FAIL\s+/gm) || []).length
record('accepted_plugin_original_harness_evidence_exit_0', evidence.status === 0, evidence.status)
record('accepted_plugin_original_harness_evidence_46_checks', passLines === 46 && failLines === 0,
  { pass: passLines, fail: failLines })

const reportPath = join(EVIDENCE_DIR, 'scenario-first.json')
const first = existsSync(reportPath) ? JSON.parse(readFileSync(reportPath, 'utf8')) : null
const terminals = first?.turns?.map(t => t.endReason) ?? []
record('multi_turn_terminals_truthful',
  terminals.includes('COMPLETED') && terminals.includes('CANCELLED') && terminals.includes('MAX_TOKENS'), terminals)
const firstEvents = first?.projection?.events ?? []
record('h01_projection_contiguous_and_starts_session_opened',
  firstEvents.length > 0 && firstEvents[0]?.type === 'SESSION_OPENED' &&
  firstEvents.every((e, i) => e.sequence === i + 1), firstEvents.length)
const h01 = await import(pathToFileURL(H01_VALIDATOR).href)
record('h01_contract_validator_accepts_projection', h01.validateScenario(h01.loadContract(), firstEvents).ok === true, 'ok')
record('stop_logged_no_extra_model_dispatch',
  first?.cancel?.requestsAfterCancel === first?.cancel?.requestsBeforeCancel,
  [first?.cancel?.requestsBeforeCancel, first?.cancel?.requestsAfterCancel])

const resumePath = join(EVIDENCE_DIR, 'scenario-resume.json')
const resumed = existsSync(resumePath) ? JSON.parse(readFileSync(resumePath, 'utf8')) : null
record('cross_process_resume_report_ok', resumed?.status === 'ok', resumed?.status)
const retry = resumed?.promptRetry ?? {}
record('message_id_idempotency_present',
  retry.status === 'NO_OP' && retry.requestsBefore === retry.requestsAfter &&
  retry.differentContentErrorCode === 'INVALID_REQUEST',
  retry)

// 2. Real Cordis Context: worker_driver.mjs late provide + plugin source resolution.
const cordisUrl = pathToFileURL(join(HARNESS_ROOT, 'vendor', 'cordis', 'lib', 'index.js')).href
const { Context } = await import(cordisUrl)
const driver = await import(pathToFileURL(join(SERVICE_ROOT, 'app', 'integration', 'worker_driver.mjs')).href)

const ctx = new Context()
const sections = []
// Provide systemPrompt through Cordis reflect (as the real runtime does), never
// overwrite the context proxy accessor directly.
ctx.reflect.provide('systemPrompt', { section: (s) => sections.push(s) })

// Simulate the driver's real main() late registration without launching a process.
const rpc = driver.createBusinessRpcHandler(() => {}, { timeoutMs: 2000, businessSource: 'java-real' })
ctx.reflect.provide('studyPilotBusiness', rpc.service)

const businessTools = await import(pathToFileURL(join(REVIEWED_PLUGIN_ROOT, 'src', 'business-tools.ts')).href)
const resolved = businessTools.resolveBusinessService(ctx)
record('late_reflect_provide_resolves_real_driver_service',
  resolved?.businessSource === 'java-real' && typeof resolved?.invoke === 'function',
  { source: resolved?.businessSource, hasInvoke: typeof resolved?.invoke })
record('late_provide_does_not_form_control_dependency_cycle',
  driver.inject?.includes('studyPilotBusiness') !== true, driver.inject)
record('explicit_source_matches_late_service',
  businessTools.resolveEffectiveBusinessSource(ctx, { businessSource: 'java-real' }) === 'java-real', 'java-real')
record('conflicting_source_fails_closed',
  businessTools.resolveEffectiveBusinessSource(ctx, { businessSource: 'synthetic-fixture' }) === undefined,
  'undefined (rejected)')
record('unknown_source_fails_closed',
  businessTools.resolveEffectiveBusinessSource(ctx, { businessSource: 'unknown' }) === undefined, 'rejected')

// 3. registerRuntimeContext uses the explicit config source, never model inference.
driver.registerRuntimeContext(ctx, { transport: 'official', provider: 'deepseek-official',
  model: 'deepseek-flash', businessSource: 'synthetic-fixture' })
const runtimeText = sections.at(-1)?.text ?? ''
record('official_model_with_fixture_source_is_not_marked_real_java',
  runtimeText.includes('合成只读数据') && !runtimeText.includes('真实 Java 后端只读数据'), runtimeText.slice(-120))
assert.throws(() => driver.registerRuntimeContext(ctx, { transport: 'official', provider: 'deepseek-official',
  model: 'deepseek-flash', businessSource: 'unknown-source' }), /invalid or missing businessSource/)
record('unknown_driver_business_source_rejected', true, 'threw')

const failed = checks.filter(c => !c.passed)
console.log(JSON.stringify({ checks: checks.length, passed: checks.length - failed.length, failed }, null, 2))
process.exit(failed.length === 0 ? 0 : 1)
