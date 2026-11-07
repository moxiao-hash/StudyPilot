import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createBusinessRpcHandler } from '../../app/integration/worker_driver.mjs'

test('studyPilotBusiness service emits business_request and settles upon business_response', async () => {
  const emitted = []
  const emit = (msg) => emitted.push(msg)
  const rpc = createBusinessRpcHandler(emit, { timeoutMs: 2000 })

  // 1. 发起调用
  const promise = rpc.service.invoke('roadmap.current.get', { testArg: 123 })
  assert.equal(emitted.length, 1)
  const req = emitted[0]
  assert.equal(req.type, 'business_request')
  assert.equal(req.toolName, 'roadmap.current.get')
  assert.deepEqual(req.arguments, { testArg: 123 })
  assert.ok(req.requestId)

  // 2. 模拟从 stdin 到达的 business_response
  const simulatedResponse = {
    type: 'business_response',
    requestId: req.requestId,
    ok: true,
    result: { toolName: 'roadmap.current.get', toolVersion: 1, data: { roadmapTitle: 'Real Java' }, truncated: false, action: null },
  }
  const handled = rpc.acceptBusinessResponse(simulatedResponse)
  assert.equal(handled, true)

  const result = await promise
  assert.equal(result.toolName, 'roadmap.current.get')
  assert.equal(result.data.roadmapTitle, 'Real Java')
  assert.equal(result.truncated, false)
})

test('studyPilotBusiness rejects on ok:false response without hang', async () => {
  const emitted = []
  const rpc = createBusinessRpcHandler((msg) => emitted.push(msg), { timeoutMs: 2000 })

  const promise = rpc.service.invoke('roadmap.node.get', {})
  const req = emitted[0]

  rpc.acceptBusinessResponse({
    type: 'business_response',
    requestId: req.requestId,
    ok: false,
    error: { code: 'FORBIDDEN', message: 'Tool access denied' },
  })

  await assert.rejects(promise, /Tool access denied/)
})

test('studyPilotBusiness handles multiple interleaved concurrent requests by requestId', async () => {
  const emitted = []
  const rpc = createBusinessRpcHandler((msg) => emitted.push(msg), { timeoutMs: 2000 })

  const p1 = rpc.service.invoke('roadmap.current.get', { q: 1 })
  const p2 = rpc.service.invoke('learning.tasks.list', { q: 2 })
  assert.equal(emitted.length, 2)

  // 逆序响应（p2 先返回，p1 后返回）
  rpc.acceptBusinessResponse({
    type: 'business_response',
    requestId: emitted[1].requestId,
    ok: true,
    result: { toolName: 'learning.tasks.list', toolVersion: 1, data: 'tasks-data', truncated: false, action: null },
  })
  rpc.acceptBusinessResponse({
    type: 'business_response',
    requestId: emitted[0].requestId,
    ok: true,
    result: { toolName: 'roadmap.current.get', toolVersion: 1, data: 'roadmap-data', truncated: false, action: null },
  })

  const [r1, r2] = await Promise.all([p1, p2])
  assert.equal(r1.data, 'roadmap-data')
  assert.equal(r2.data, 'tasks-data')
})

test('studyPilotBusiness enforces bounded pending limit (MAX_PENDING 64)', async () => {
  const emitted = []
  const rpc = createBusinessRpcHandler((msg) => emitted.push(msg), { timeoutMs: 2000 })

  // 创建 64 个在飞请求
  for (let i = 0; i < 64; i++) {
    rpc.service.invoke('roadmap.current.get', { i }).catch(() => {})
  }
  assert.equal(emitted.length, 64)

  // 第 65 个请求必须立即拒绝 QUEUE_FULL
  await assert.rejects(
    rpc.service.invoke('roadmap.current.get', { overflow: true }),
    /too many pending/
  )

  rpc.dispose()
})

