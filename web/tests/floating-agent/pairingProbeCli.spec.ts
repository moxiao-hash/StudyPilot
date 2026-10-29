import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import * as http from 'node:http'
import * as childProcess from 'node:child_process'
import * as path from 'node:path'
import { LocalPairingServerFixture } from './fixtures/localPairingServerFixture'

describe('Pairing Probe CLI (Subprocess Interoperability)', () => {
  let httpServer: any
  let port: number
  let fixture: LocalPairingServerFixture
  let cliPath: string

  beforeAll(async () => {
    cliPath = path.resolve(__dirname, 'fixtures/dist/pairingProbeCli.mjs')
    await new Promise<void>((resolve) => {
      httpServer = (http as any).createServer(async (req: any, res: any) => {
        const url = `http://127.0.0.1:${port}${req.url}`
        const chunks: any[] = []
        for await (const chunk of req) {
          chunks.push(chunk)
        }
        const bodyText = Buffer.concat(chunks).toString('utf-8')
        const response = await fixture.handleFetch(url, {
          method: req.method,
          headers: req.headers as Record<string, string>,
          body: bodyText,
        })
        if (response) {
          const text = await response.text()
          res.writeHead(response.status, { 'Content-Type': 'application/json' })
          res.end(text)
        } else {
          res.writeHead(404, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify({ error: 'not found' }))
        }
      })

      httpServer.listen(0, '127.0.0.1', () => {
        const addr = httpServer.address() as { port: number }
        port = addr.port
        fixture = new LocalPairingServerFixture({
          owner: 'probe-tester',
          instanceId: 'inst-probe-01',
          origin: 'http://localhost:5173',
          host: `127.0.0.1:${port}`,
        })
        resolve()
      })
    })
  })

  afterAll(async () => {
    await new Promise<void>((resolve) => httpServer.close(() => resolve()))
  })

  it('spawns probe CLI, conducts full pairing handshake via stdin/stdout without leaking tokens', async () => {
    const child: any = (childProcess as any).spawn('node', [cliPath], {
      env: {
        ...process.env,
        PAIRING_TEST_ORIGIN: 'http://localhost:5173',
      },
    })

    const lines: Record<string, any>[] = []
    child.stdout.on('data', (data: any) => {
      const text = data.toString()
      for (const line of text.split('\n')) {
        const trimmed = line.trim()
        if (trimmed) {
          try {
            lines.push(JSON.parse(trimmed))
          } catch {
            // ignore non-json
          }
        }
      }
    })

    const waitForLine = async (predicate: (item: any) => boolean) => {
      const start = Date.now()
      while (Date.now() - start < 4000) {
        const found = lines.find(predicate)
        if (found) return found
        await new Promise((r) => setTimeout(r, 50))
      }
      throw new Error(`Timeout waiting for output line. Got lines: ${JSON.stringify(lines)}`)
    }

    // 1. Send start command
    child.stdin.write(JSON.stringify({
      cmd: 'start',
      baseUrl: `http://127.0.0.1:${port}/agent/v1`,
      origin: 'http://localhost:5173',
    }) + '\n')

    const startResp = await waitForLine((l) => l.status === 'pending' && l.compareCode)
    expect(startResp.ok).toBe(true)
    expect(startResp.pairId).toBeTruthy()
    expect(startResp.compareCode).toMatch(/^\d{4}-\d{4}$/)
    expect(startResp.owner).toBe('probe-tester')

    // 2. Poll while pending
    child.stdin.write(JSON.stringify({ cmd: 'poll' }) + '\n')
    const pollPending = await waitForLine((l) => l.ok && l.status === 'pending' && l.hasTrialAuthorization === false)
    expect(pollPending).toBeTruthy()

    // 3. Server fixture approves pairing
    await fixture.approve(startResp.pairId, {
      token: 'probe-synthetic-token-999',
    })

    // 4. Poll after approval
    child.stdin.write(JSON.stringify({ cmd: 'poll' }) + '\n')
    const pollApproved = await waitForLine((l) => l.ok && l.status === 'approved' && l.hasTrialAuthorization === true)
    expect(pollApproved).toBeTruthy()

    // Ensure raw token was NEVER sent to stdout
    const allStdout = JSON.stringify(lines)
    expect(allStdout).not.toContain('probe-synthetic-token-999')

    // 5. Exit cleanly
    child.stdin.write(JSON.stringify({ cmd: 'exit' }) + '\n')
    await new Promise((r) => child.on('exit', r))
  })
})
