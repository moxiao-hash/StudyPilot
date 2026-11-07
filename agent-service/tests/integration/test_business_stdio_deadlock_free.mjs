import assert from 'node:assert/strict'
import { test } from 'node:test'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const __dirname = dirname(fileURLToPath(import.meta.url))
const driverPath = resolve(__dirname, '../../app/integration/worker_driver.mjs')

test('real stdio child process executes concurrent business RPC and control ops without deadlock', async () => {
  // 派生子进程，模拟 Node worker 运行环境，加载 line buffer 和 business rpc
  const childScript = `
    import { createLineBuffer, createBusinessRpcHandler } from '${driverPath}';

    const emit = (msg) => process.stdout.write(JSON.stringify(msg) + '\\n');
    const rpc = createBusinessRpcHandler(emit, { timeoutMs: 5000 });

    const lineBuffer = createLineBuffer((line) => {
      const msg = JSON.parse(line.trim());
      if (rpc.acceptBusinessResponse(msg)) return;
      if (msg.type === 'op' && msg.op === 'long_prompt') {
        // 模拟长耗时 prompt 正在执行
        setTimeout(() => {
          emit({ type: 'response', requestId: msg.requestId, ok: true, result: { status: 'PROMPT_DONE' } });
        }, 300);
      }
    });

    process.stdin.setEncoding('utf8');
    process.stdin.on('data', (chunk) => lineBuffer.push(String(chunk)));

    // 立即发起业务工具 RPC，不等待 prompt 结束
    rpc.service.invoke('roadmap.current.get', { arg: 'test' }).then((res) => {
      emit({ type: 'test_evidence', toolResult: res });
    });
  `

  const child = spawn('node', ['--input-type=module', '-e', childScript], {
    stdio: ['pipe', 'pipe', 'inherit'],
  })

  let businessRequestReceived = false
  let promptFinished = false
  let toolFinished = false

  const lines = []
  let buf = ''

  await new Promise((resolveTest, rejectTest) => {
    const timer = setTimeout(() => {
      child.kill('SIGKILL')
      rejectTest(new Error('Deadlock detected: child process did not settle within 4 seconds'))
    }, 4000)

    child.stdout.setEncoding('utf8')
    child.stdout.on('data', (chunk) => {
      buf += chunk
      let idx
      while ((idx = buf.indexOf('\n')) !== -1) {
        const line = buf.slice(0, idx).trim()
        buf = buf.slice(idx + 1)
        if (!line) continue
        const msg = JSON.parse(line)

        if (msg.type === 'business_request') {
          businessRequestReceived = true
          // 发送并发的 long_prompt 操作给子进程（此时工具 RPC 尚未得到响应）
          child.stdin.write(JSON.stringify({ type: 'op', op: 'long_prompt', requestId: 'prompt-req-1' }) + '\n')

          // 回复 business_response（证明在 long_prompt 正在处理期间，RPC 能够被立即接收并 resolve）
          setTimeout(() => {
            child.stdin.write(JSON.stringify({
              type: 'business_response',
              requestId: msg.requestId,
              ok: true,
              result: { toolName: 'roadmap.current.get', toolVersion: 1, data: 'real-java-ok', truncated: false, action: null },
            }) + '\n')
          }, 50)
        } else if (msg.type === 'test_evidence') {
          toolFinished = true
          assert.equal(msg.toolResult.data, 'real-java-ok')
          if (promptFinished && toolFinished) {
            clearTimeout(timer)
            child.kill()
            resolveTest()
          }
        } else if (msg.type === 'response' && msg.requestId === 'prompt-req-1') {
          promptFinished = true
          assert.equal(msg.result.status, 'PROMPT_DONE')
          if (promptFinished && toolFinished) {
            clearTimeout(timer)
            child.kill()
            resolveTest()
          }
        }
      }
    })

    child.on('error', (err) => {
      clearTimeout(timer)
      rejectTest(err)
    })
  })

  assert.equal(businessRequestReceived, true)
  assert.equal(promptFinished, true)
  assert.equal(toolFinished, true)
})
