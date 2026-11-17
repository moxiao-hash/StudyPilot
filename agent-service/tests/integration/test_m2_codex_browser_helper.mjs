/**
 * M2 Codex isolated browser helper unit & CLI boundary tests (pure Node, no Chrome launch).
 */
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const HELPER_PATH = join(__dirname, 'm2_codex_browser_helper.mjs')

test('importing m2_codex_browser_helper.mjs has zero side effects and exports redaction utilities', async () => {
  const mod = await import('./m2_codex_browser_helper.mjs')
  assert.equal(typeof mod.createRedactor, 'function')
  assert.equal(typeof mod.redactDeep, 'function')
  assert.equal(typeof mod.isCliEntry, 'function')
})

test('redactDeep scrubs multiple secrets across strings, nested objects, arrays, and Error instances', async () => {
  const { redactDeep } = await import('./m2_codex_browser_helper.mjs')
  const secrets = ['SECRET_ALICE_JWT_111', '', 'SECRET_BOB_JWT_222', 'SECRET_CTRL_333', 'SECRET_ALICE_JWT_111']
  const input = {
    msg: 'Bearer SECRET_ALICE_JWT_111 and SECRET_BOB_JWT_222 again SECRET_ALICE_JWT_111',
    nested: ['ok', { err: new Error('failed with SECRET_CTRL_333 inside error') }],
  }
  const cleaned = redactDeep(input, secrets)
  const serialized = JSON.stringify(cleaned)
  assert.equal(serialized.includes('SECRET_ALICE_JWT_111'), false)
  assert.equal(serialized.includes('SECRET_BOB_JWT_222'), false)
  assert.equal(serialized.includes('SECRET_CTRL_333'), false)
  assert.equal(serialized.includes('[REDACTED]'), true)
})

test('CLI with invalid JSON stdin exits 1 before launching browser and emits valid fail report without echoing input', () => {
  const sentinel = 'SENTINEL_BAD_STDIN_8899'
  const proc = spawnSync(process.execPath, [HELPER_PATH], {
    input: `not-json-${sentinel}`,
    encoding: 'utf8',
    timeout: 5000,
  })
  assert.equal(proc.status, 1)
  assert.equal(proc.stdout.includes(sentinel), false)
  assert.equal(proc.stderr.includes(sentinel), false)
  const parsed = JSON.parse(proc.stdout)
  assert.equal(parsed.status, 'fail')
  assert.equal(parsed.passed, 0)
  assert.equal(parsed.total, 1)
  assert.equal(parsed.checks.stdin_contract_valid, false)
})

test('CLI with missing contract fields or sentinel secrets in error path exits 1 and redacts all secrets', () => {
  const aliceSec = 'SENTINEL_ALICE_TOK_7711'
  const bobSec = 'SENTINEL_BOB_TOK_7722'
  const ctrlSec = 'SENTINEL_CTRL_TOK_7733'
  const payload = JSON.stringify({
    aliceToken: aliceSec,
    bobToken: bobSec,
    controlToken: ctrlSec,
    // missing webUrl / agentBaseUrl / javaBaseUrl
  })
  const proc = spawnSync(process.execPath, [HELPER_PATH], {
    input: payload,
    encoding: 'utf8',
    timeout: 5000,
  })
  assert.equal(proc.status, 1)
  for (const s of [aliceSec, bobSec, ctrlSec]) {
    assert.equal(proc.stdout.includes(s), false)
    assert.equal(proc.stderr.includes(s), false)
  }
  const parsed = JSON.parse(proc.stdout)
  assert.equal(parsed.status, 'fail')
  assert.equal(parsed.checks.stdin_contract_valid, false)
})
