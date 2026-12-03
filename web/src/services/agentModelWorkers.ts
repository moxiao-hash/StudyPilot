export async function recycleModelWorkers(token: string, all: boolean): Promise<void> {
  const configuredBase = import.meta.env.VITE_AGENT_API_BASE
  const base = configuredBase || (import.meta.env.DEV ? 'http://localhost:8100/agent/v1' : '/agent/v1')
  const agentBase = new URL(base.replace(/\/$/, ''), window.location.origin)
  const url = new URL(`${agentBase.href}/settings/recycle`)
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
  if (!['http:', 'https:'].includes(url.protocol) || (!loopback && url.origin !== window.location.origin)) return

  const gatewayHeaders = import.meta.env.DEV || import.meta.env.VITE_AGENT_GATEWAY === 'http'
    ? (await import('@/modules/floating-agent/floatingAgentClient')).authHeaders(agentBase.href)
    : {}
  await fetch(url, {
    method: 'POST',
    headers: { ...gatewayHeaders, 'Content-Type': 'application/json', 'X-StudyPilot-Business-Token': token },
    redirect: 'error',
    credentials: 'omit',
    signal: AbortSignal.timeout(4000),
    body: JSON.stringify(all ? { all: true } : {}),
  })
}
