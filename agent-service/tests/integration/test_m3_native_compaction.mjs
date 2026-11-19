import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { mountTestHarness, MockAdapter, textChunks, messageText, withTimeout } from '../../../../m3-j3-durable-ledger/agent-plugins/studypilot/tests/unit/harness.ts'
import TokenMeter from '/Users/moxiao/Desktop/Deepseek Harness/packages/llm/token-meter/src/index.ts'
import BasicCompaction from '/Users/moxiao/Desktop/Deepseek Harness/packages/compaction/compaction-basic/src/index.ts'

const runs = fileURLToPath(new URL('../../../.studypilot-runtime/', import.meta.url))

test('native compactNow summarizes a long conversation and resume uses its checkpoint', { timeout: 20000 }, async () => {
  const root = mkdtempSync(join(runs, 'm3-native-compaction-'))
  const adapter = new MockAdapter(options => textChunks(
    options.purpose === 'compaction' ? '学习偏好：每天30分钟。记忆代号：练习-314。' : '已记录。',
    { inputTokens: 300, outputTokens: 18 },
  ))
  let harness
  try {
    const options = { adapter, persistenceRoot: join(root, 'sessions'), projectionDir: join(root, 'projection') }
    harness = await mountTestHarness(options)
    await harness.ctx.plugin(TokenMeter)
    await harness.ctx.plugin(BasicCompaction, { auto: false, retainTokens: 0 })
    const sid = 'sess-m3-real-compaction'
    await harness.ctx.studyPilotControl.create({ sessionId: sid, configVersion: 'cfg-m3-compaction' })
    async function turn(id, content) {
      const ack = harness.ctx.studyPilotControl.prompt({ sessionId: sid, messageId: id, content })
      assert.equal(ack.status, 'ACCEPTED')
      const end = await withTimeout(harness.ctx.studyPilotControl.waitForTurn(sid, ack.turn.turnId), 5000, id)
      assert.equal(end.endReason, 'COMPLETED')
    }
    for (let i = 0; i < 12; i++) await turn(`msg-compaction-${i}`, `第${i}轮：每天30分钟，练习-314。${'讨论学习路径、任务和复习偏好。'.repeat(80)}`)
    const agent = harness.ctx.agents.get(sid)
    const compacted = await harness.ctx.compaction.compactNow(agent, new AbortController().signal)
    assert.ok(compacted?.shadowedSeqs.length > 0)
    assert.equal(adapter.requests.filter(r => r.purpose === 'compaction').length, 1)
    assert.ok(compacted.summary.map(b => b.text ?? '').join('').includes('练习-314'))
    await turn('msg-after-compact', '我的学习偏好和记忆代号是什么？')
    const replay = adapter.requests.at(-1).messages.map(messageText).join('\n')
    assert.ok(replay.includes('练习-314'))
    assert.ok(!replay.includes('讨论学习路径、任务和复习偏好。'.repeat(5)), 'old surface should be replaced by native checkpoint')
    assert.ok(harness.ctx.studyPilotControl.eventsSince(sid, 0).some(e => e.type === 'PROGRESS' && e.payload?.stage === 'compaction'))
    await harness.flush(sid)
    await harness.dispose(); harness = undefined
    harness = await mountTestHarness(options)
    await harness.ctx.studyPilotControl.resume({ sessionId: sid, configVersion: 'cfg-m3-compaction' })
    await turn('msg-resume-compact', '继续回忆我的学习偏好。')
    assert.ok(adapter.requests.at(-1).messages.map(messageText).join('\n').includes('练习-314'))
    assert.equal(adapter.requests.filter(r => r.purpose === 'compaction').length, 1, 'resume must not reexecute compaction')
  } finally {
    await harness?.dispose()
    rmSync(root, { recursive: true, force: true })
  }
})
