/**
 * M3-J4 实际浏览器场景探针库单元测试（纯 Node，不启动浏览器/服务/网络）。
 *
 * 覆盖范围严格限定在派发卡允许的三类：
 *   1) import 零副作用；
 *   2) 冻结接口（runM3Scenario({page,redact}) → {checks, observed}）；
 *   3) 独立 redaction 边界（库不持有自己的凭据表，一切文本交由调用方 redact）。
 *
 * 不使用假 page 冒充真实 E2E 成功：本文件只验证失败路径下的契约与脱敏边界。
 */
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const PROBE_PATH = join(__dirname, 'm3_browser_probe.mjs')

const SENTINEL = 'SENTINEL_CREDENTIAL_ZX91'

/** 构造必然失败的 page 桩：只用于验证失败路径与脱敏边界，不代表任何真实 E2E 结果。 */
function makeFailingPage() {
  const fail = () => {
    throw new Error(`stub page failure carrying ${SENTINEL}`)
  }
  return {
    on: fail,
    off: () => {},
    locator: fail,
    reload: fail,
  }
}

test('importing m3_browser_probe.mjs has zero side effects and exports the frozen interface', async () => {
  const mod = await import('./m3_browser_probe.mjs')
  assert.equal(typeof mod.runM3Scenario, 'function')
  assert.equal(mod.runM3Scenario.length, 1)
  assert.equal(mod.default, mod.runM3Scenario)
})

test('m3_browser_probe.mjs contains no browser/service/network launcher and no independent secret table', async () => {
  const source = await readFile(PROBE_PATH, 'utf8')
  const forbidden = [
    /from\s+['"]playwright/i,
    /require\(['"]playwright/i,
    /child_process/,
    /\bspawn(Sync)?\(/,
    /\bexec(Sync)?\(/,
    /\bfetch\(/,
    /\bhttp\.(request|get)\b/,
    /Bearer\s+/,
    /sk-[A-Za-z0-9]/,
    /process\.env/,
  ]
  for (const pattern of forbidden) {
    assert.equal(pattern.test(source), false, `forbidden pattern matched: ${pattern}`)
  }
})

test('runM3Scenario rejects invalid arguments before touching any page', async () => {
  const { runM3Scenario } = await import('./m3_browser_probe.mjs')

  await assert.rejects(
    () => runM3Scenario({}),
    error => error instanceof TypeError && /page/.test(error.message),
  )

  await assert.rejects(
    () => runM3Scenario({ page: makeFailingPage(), redact: 'not-a-function' }),
    error => error instanceof TypeError && /redact/.test(error.message),
  )
})

test('runM3Scenario routes every observed string through the caller redact and never fabricates checks', async () => {
  const { runM3Scenario } = await import('./m3_browser_probe.mjs')
  const redact = value => String(value).split(SENTINEL).join('[REDACTED]')

  const result = await runM3Scenario({ page: makeFailingPage(), redact })

  assert.equal(typeof result, 'object')
  assert.equal(typeof result.checks, 'object')
  assert.equal(typeof result.observed, 'object')

  const serialized = JSON.stringify(result)
  assert.equal(serialized.includes(SENTINEL), false, 'raw credential leaked into observed')
  assert.equal(serialized.includes('[REDACTED]'), true, 'caller redact was not applied')

  const values = Object.values(result.checks)
  assert.ok(values.length > 0, 'expected declared checks')
  assert.equal(
    values.every(value => value === false),
    true,
    'failed probe must not report any check as true',
  )
  assert.ok(Array.isArray(result.observed.errors))
})
