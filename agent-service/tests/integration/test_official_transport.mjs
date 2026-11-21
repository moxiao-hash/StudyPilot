import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createServer } from 'node:http'
import { createGuardedFetch } from '../../app/integration/official_transport.mjs'

const endpoint = 'http://127.0.0.1:12345/chat/completions'
const body = () => JSON.stringify({ model: 'deepseek-flash', messages: [{ role: 'user', content: '合成测试' }], stream: true, stream_options: { include_usage: true }, thinking: { type: 'disabled' }, max_tokens: 2048 })
const options = () => ({ method: 'POST', body: body(), headers: { authorization: 'Bearer fake', 'x-deepseek-harness-session-id': 's1' } })
function setup(response, config = {}) {
  const calls = [], rpcCalls = []
  const fetch = createGuardedFetch({ endpoint, sessionId: 's1', apiKey: 'sk-fake-only', rpc: async (action, payload) => { rpcCalls.push({ action, ...payload }); return action === 'reserve' ? { reservationId: `r${rpcCalls.length}` } : {} }, fetchImpl: async (...args) => { calls.push(args); return response?.() ?? new Response('data: [DONE]\n\n', { headers: { 'content-type': 'text/event-stream' } }) }, ...config })
  return { fetch, calls, rpcCalls }
}

test('each actual fetch has its own reservation and only fixed headers leave', async () => {
  const s = setup()
  for (let i = 0; i < 2; i++) await (await s.fetch(endpoint, options())).text()
  assert.equal(s.calls.length, 2)
  assert.equal(s.rpcCalls.filter(c => c.action === 'reserve').length, 2)
  assert.equal(new Headers(s.calls[0][1].headers).get('authorization'), 'Bearer sk-fake-only')
  assert.equal(new Headers(s.calls[0][1].headers).get('x-deepseek-harness-session-id'), null)
  assert.equal(s.calls[0][1].redirect, 'error')
})

test('reject target, auxiliary, body size, model, output, images and unknown fields BEFORE reserve', async () => {
  const s = setup()
  const mutations = [
    [endpoint + '?redirect=bad', options()],
    ['https://evil.invalid/chat/completions', options()],
    [endpoint, { ...options(), headers: { 'x-deepseek-harness-compact': '1' } }],
    ...[
      { model: 'other' }, { max_tokens: 2049 }, { max_tokens: 0 }, { max_tokens: undefined },
      { messages: [{ role: 'user', content: [{ type: 'image_url', image_url: { url: 'bad' } }] }] },
      { messages: [{ role: 'user', content: 'x'.repeat(100001) }] }, { endpoint: 'bad' },
      { thinking: { type: 'enabled' } },
    ].map(patch => [endpoint, { ...options(), body: JSON.stringify({ ...JSON.parse(body()), ...patch }) }]),
  ]
  for (const [url, init] of mutations) await assert.rejects(s.fetch(url, init))
  assert.equal(s.calls.length, 0)
  assert.equal(s.rpcCalls.length, 0)
})

test('budget refusal prevents any HTTP and native error/redirect has no silent retry', async () => {
  let sent = 0
  const f = createGuardedFetch({ endpoint, sessionId: 's1', apiKey: 'fake', rpc: async () => { throw Error('BUDGET_EXHAUSTED') }, fetchImpl: async () => { sent++; return new Response() } })
  await assert.rejects(f(endpoint, options()), /BUDGET_EXHAUSTED/)
  assert.equal(sent, 0)
  const s = setup(() => new Response('', { status: 302, headers: { location: 'http://evil.invalid' } }))
  await assert.rejects(s.fetch(endpoint, options()), /redirect/)
  assert.equal(s.calls.length, 1)
})

test('real loopback fetch timeout and redirect never release unknown occupancy', async () => {
  const server = createServer((req, res) => {
    req.resume()
    if (req.url === '/chat/completions') {
      res.writeHead(200, { 'content-type': 'text/event-stream' })
      res.write('data: {"choices":[]}\n\n')
    }
  })
  server.listen(0, '127.0.0.1')
  await new Promise(resolve => server.once('listening', resolve))
  const url = `http://127.0.0.1:${server.address().port}/chat/completions`
  const actions = []
  const f = createGuardedFetch({ endpoint: url, sessionId: 's1', apiKey: 'fake', timeoutMs: 50, rpc: async action => { actions.push(action); return { reservationId: 'timeout-r' } }, fetchImpl: globalThis.fetch })
  try {
    await assert.rejects(async () => (await f(url, options())).text())
    assert.deepEqual(actions, ['reserve', 'attempt', 'response', 'failed'])
  } finally {
    server.closeAllConnections()
    await new Promise(resolve => server.close(resolve))
  }
})

test('raw wire usage is associated with its reservation after DONE, missing/error/cancel retains', async () => {
  const usage = { prompt_tokens: 240, completion_tokens: 48, prompt_cache_hit_tokens: 50, prompt_cache_miss_tokens: 190 }
  const s = setup(() => new Response(`data: ${JSON.stringify({ choices: [{ finish_reason: 'stop' }] })}\n\ndata: ${JSON.stringify({ usage })}\n\ndata: [DONE]\n\n`, { headers: { 'content-type': 'text/event-stream' } }))
  await (await s.fetch(endpoint, options())).text()
  assert.deepEqual(s.rpcCalls.find(c => c.action === 'settle'), { action: 'settle', reservationId: 'r1', usage })
  assert.deepEqual(s.rpcCalls.map(c => c.action), ['reserve', 'attempt', 'response', 'settle', 'complete'])
  assert.deepEqual(s.rpcCalls.find(c => c.action === 'response'), { action: 'response', reservationId: 'r1', httpStatus: 200 })
  for (const response of [() => new Response('data: [DONE]\n\n'), () => new Response('data: {}\n\n'), () => new Response('error', { status: 429 })]) {
    const x = setup(response)
    await (await x.fetch(endpoint, options())).text()
    assert.equal(x.rpcCalls.at(-1).action, 'failed')
    assert.equal(x.rpcCalls.some(c => c.action === 'complete'), false)
  }
})

test('M3 advertises only the nine reviewed reads and native question tool with reversible wire names', async () => {
  const mapping = {
    'roadmap.current.get': 'roadmap_current_get', 'roadmap.node.get': 'roadmap_node_get',
    'learning.tasks.list': 'learning_tasks_list', 'assessment.mastery.list': 'assessment_mastery_list',
    'schedule.today.get': 'schedule_today_get', 'schedule.unfinished.get': 'schedule_unfinished_get',
    'settings.learning.get': 'settings_learning_get', 'learning.context.get': 'learning_context_get',
    'assessment.wrong_questions.summary': 'assessment_wrong_questions_summary', 'ask_user_question': 'ask_user_question',
  }
  for (const [internal, external] of Object.entries(mapping)) {
    const s = setup(() => new Response(`data: ${JSON.stringify({ choices: [{ delta: { tool_calls: [{ index: 0, id: 'call-m3', type: 'function', function: { name: external, arguments: '{}' } }] }, finish_reason: 'tool_calls' }] })}\n\ndata: [DONE]\n\n`, { headers: { 'content-type': 'text/event-stream' } }))
    const declarations = Object.keys(mapping).map(name => ({ type: 'function', function: { name, description: 'read or question', parameters: { type: 'object' } } }))
    const output = await (await s.fetch(endpoint, { ...options(), body: JSON.stringify({ ...JSON.parse(body()), tools: declarations }) })).text()
    assert.equal(s.calls.length, 1)
    assert.deepEqual(JSON.parse(s.calls[0][1].body).tools.map(t => t.function.name), Object.values(mapping))
    assert.ok(output.includes(`"name":"${internal}"`))
  }
  for (const forbidden of ['schedule.refresh', 'artifacts.evaluate', 'shell', 'subagent']) {
    const s = setup()
    await assert.rejects(s.fetch(endpoint, { ...options(), body: JSON.stringify({ ...JSON.parse(body()), tools: [{ type: 'function', function: { name: forbidden, parameters: {} } }] }) }))
    assert.equal(s.rpcCalls.length, 0)
  }
})

test('only configured sessions can advertise the governed task preview', async () => {
  const action = { type: 'function', function: { name: 'learning.task.update', parameters: { type: 'object' } } }
  const init = { ...options(), body: JSON.stringify({ ...JSON.parse(body()), tools: [action] }) }
  const disabled = setup()
  await assert.rejects(disabled.fetch(endpoint, init), /official tool rejected/)
  assert.equal(disabled.rpcCalls.length, 0)
  const enabled = setup(undefined, { allowTaskPreview: true })
  await (await enabled.fetch(endpoint, init)).text()
  assert.equal(JSON.parse(enabled.calls[0][1].body).tools[0].function.name, 'learning_task_update')
})
