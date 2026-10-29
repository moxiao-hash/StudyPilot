// Test probe CLI for external Python/test-runner interoperability testing.
// Runs headless pairing with the frozen protocol, driving startLocalPairing from Node.
// Reads commands line-by-line from stdin (JSON RPC-like) and emits JSON responses to stdout.
// Private keys remain non-extractable in memory; raw bearer tokens are NEVER logged or written to disk.

import * as readline from 'node:readline'
import {
  startLocalPairing,
  type LocalPairingHandle,
} from '../../../src/modules/floating-agent/localPairing'
import {
  hasTrialAuthorization,
  forgetTrialAuthorization,
} from '../../../src/modules/floating-agent/floatingAgentClient'

// Ensure crypto and location are available in headless Node
if (typeof globalThis.location === 'undefined') {
  Object.defineProperty(globalThis, 'location', {
    value: { origin: process.env.PAIRING_TEST_ORIGIN || 'http://localhost:5173' },
    writable: true,
    configurable: true,
  })
}

let currentHandle: LocalPairingHandle | null = null
let currentBaseUrl: string | null = null

const rl = readline.createInterface({
  input: process.stdin,
  output: process.stdout,
  terminal: false,
})

function send(obj: Record<string, unknown>) {
  process.stdout.write(JSON.stringify(obj) + '\n')
}

rl.on('line', async (line: string) => {
  const trimmed = line.trim()
  if (!trimmed) return

  let msg: { cmd: string; baseUrl?: string; origin?: string }
  try {
    msg = JSON.parse(trimmed)
  } catch {
    // Also accept simple text commands: "start http://localhost:8100/agent/v1", "poll", "cancel", "status", "exit"
    const parts = trimmed.split(/\s+/)
    msg = { cmd: parts[0]!, baseUrl: parts[1] }
  }

  try {
    switch (msg.cmd) {
      case 'start': {
        const baseUrl = msg.baseUrl || 'http://localhost:8100/agent/v1'
        currentBaseUrl = baseUrl
        if (msg.origin) {
          Object.defineProperty(globalThis, 'location', {
            value: { origin: msg.origin },
            writable: true,
            configurable: true,
          })
        }
        currentHandle = await startLocalPairing(baseUrl)
        send({
          ok: true,
          status: 'pending',
          version: currentHandle.version,
          pairId: currentHandle.pairId,
          instanceId: currentHandle.instanceId,
          owner: currentHandle.owner,
          origin: currentHandle.origin,
          host: currentHandle.host,
          compareCode: currentHandle.compareCode,
          expiresAt: currentHandle.expiresAt,
        })
        break
      }

      case 'poll': {
        if (!currentHandle) {
          send({ ok: false, error: 'No active pairing session. Call start first.' })
          return
        }
        const res = await currentHandle.poll()
        send({
          ok: true,
          status: res.status,
          hasTrialAuthorization: currentBaseUrl ? hasTrialAuthorization(currentBaseUrl) : false,
        })
        break
      }

      case 'cancel': {
        if (currentHandle) {
          await currentHandle.cancel()
        }
        send({ ok: true, status: 'cancelled' })
        break
      }

      case 'check-auth': {
        const baseUrl = msg.baseUrl || currentBaseUrl || 'http://localhost:8100/agent/v1'
        send({
          ok: true,
          hasTrialAuthorization: hasTrialAuthorization(baseUrl),
        })
        break
      }

      case 'forget-auth': {
        const baseUrl = msg.baseUrl || currentBaseUrl || 'http://localhost:8100/agent/v1'
        forgetTrialAuthorization(baseUrl)
        send({ ok: true, hasTrialAuthorization: false })
        break
      }

      case 'exit':
      case 'quit': {
        if (currentHandle && !currentHandle.isClosed()) {
          await currentHandle.cancel()
        }
        send({ ok: true, exiting: true })
        process.exit(0)
        break
      }

      default:
        send({ ok: false, error: `Unknown command: ${msg.cmd}` })
    }
  } catch (err: unknown) {
    send({
      ok: false,
      error: err instanceof Error ? err.message : String(err),
    })
  }
})
