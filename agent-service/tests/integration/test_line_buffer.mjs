// Unit test for createLineBuffer in worker_driver.mjs
// Run: node --test agent-service/tests/integration/test_line_buffer.mjs
import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { createLineBuffer } from '../../app/integration/worker_driver.mjs'

describe('createLineBuffer', () => {
  it('delivers complete lines immediately', () => {
    const lines = []
    const buf = createLineBuffer(l => lines.push(l))
    buf.push('{"type":"op"}\n')
    assert.deepEqual(lines, ['{"type":"op"}'])
    assert.equal(buf.bufferedLength, 0)
  })

  it('buffers split chunks across boundaries until newline arrives', () => {
    const lines = []
    const buf = createLineBuffer(l => lines.push(l))
    buf.push('{"type":"op",')
    assert.deepEqual(lines, [])
    assert.equal(buf.bufferedLength, 13)
    buf.push('"requestId":"r1"}\n')
    assert.deepEqual(lines, ['{"type":"op","requestId":"r1"}'])
    assert.equal(buf.bufferedLength, 0)
  })

  it('handles multiple lines in a single chunk', () => {
    const lines = []
    const buf = createLineBuffer(l => lines.push(l))
    buf.push('line1\nline2\nline3\n')
    assert.deepEqual(lines, ['line1', 'line2', 'line3'])
    assert.equal(buf.bufferedLength, 0)
  })

  it('flushes trailing line without trailing newline on end()', () => {
    const lines = []
    const buf = createLineBuffer(l => lines.push(l))
    buf.push('final-line')
    assert.deepEqual(lines, [])
    buf.end()
    assert.deepEqual(lines, ['final-line'])
    assert.equal(buf.bufferedLength, 0)
  })

  it('ignores empty lines or blank lines gracefully', () => {
    const lines = []
    const buf = createLineBuffer(l => {
      if (l.trim().length > 0) lines.push(l)
    })
    buf.push('\n\n\n')
    buf.end()
    assert.deepEqual(lines, [])
  })

  it('drops oversized buffer and logs error when exceeding maxBytes', () => {
    const lines = []
    const logs = []
    const buf = createLineBuffer(l => lines.push(l), {
      maxBytes: 10,
      onLog: msg => logs.push(msg),
    })
    buf.push('12345')
    assert.equal(lines.length, 0)
    assert.equal(logs.length, 0)
    // Exceed 10 bytes without a newline
    buf.push('678901')
    assert.equal(lines.length, 0)
    assert.equal(logs.length, 1)
    assert.equal(logs[0].level, 'error')
    assert.equal(buf.bufferedLength, 0) // buffer reset
    // Next normal line succeeds
    buf.push('ok\n')
    assert.deepEqual(lines, ['ok'])
  })
})
