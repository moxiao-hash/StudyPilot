// Local Pairing Protocol: P-256 ECDH + HKDF-SHA256 + AES-256-GCM + HMAC-SHA256
// Frozen protocol: version 'studypilot-local-pairing-v1'
// Browser private key is non-extractable and never leaves page memory.

import { installPairedAuthorization } from './floatingAgentClient'

export const PAIRING_PROTOCOL_VERSION = 'studypilot-local-pairing-v1'
export const PAIRING_PENDING_TTL_MS = 120_000
export const BEARER_TTL_MS = 1_800_000

export function base64urlEncode(bytes: Uint8Array): string {
  let binary = ''
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]!)
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=/g, '')
}

export function base64urlDecode(str: string): Uint8Array {
  let base64 = str.replace(/-/g, '+').replace(/_/g, '/')
  while (base64.length % 4 !== 0) {
    base64 += '='
  }
  const binary = atob(base64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes
}

function getSubtle(): SubtleCrypto {
  if (typeof window !== 'undefined' && window.crypto?.subtle) {
    return window.crypto.subtle
  }
  if (typeof globalThis !== 'undefined' && globalThis.crypto?.subtle) {
    return globalThis.crypto.subtle
  }
  throw new Error('WebCrypto subtle is not available in current environment')
}

function getExpectedOrigin(): string {
  if (typeof window !== 'undefined' && window.location?.origin && window.location.origin !== 'null') {
    return window.location.origin
  }
  return 'http://localhost:5173'
}

function validateLoopbackUrl(baseUrl: string): URL {
  const url = new URL(baseUrl)
  if (!['http:', 'https:'].includes(url.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
    throw new Error('本地配对仅支持回环地址 (localhost / 127.0.0.1 / [::1])')
  }
  return url
}

export interface PairingStartResponse {
  version: string
  instanceId: string
  pairId: string
  serverPublicKey: string
  compareCode: string
  expiresAt: number | string
  owner: string
  origin: string
  host: string
}

export interface PairingPollResult {
  status: 'pending' | 'approved' | 'denied' | 'expired' | 'cancelled'
}

export interface LocalPairingHandle {
  version: string
  pairId: string
  instanceId: string
  owner: string
  origin: string
  host: string
  compareCode: string
  expiresAt: number
  poll(): Promise<PairingPollResult>
  cancel(): Promise<void>
  isClosed(): boolean
}

/**
 * Initiates the local pairing handshake with the local agent service.
 * The browser generates a non-extractable P-256 ECDH keypair and 32-byte nonce.
 * Upon successful pairing approval, the temporary bearer token is decrypted
 * and stored strictly in internal client memory via installPairedAuthorization.
 */
export async function startLocalPairing(baseUrl: string): Promise<LocalPairingHandle> {
  const targetUrl = validateLoopbackUrl(baseUrl)
  const subtle = getSubtle()

  // 1. Generate non-extractable ECDH P-256 keypair
  const clientKeyPair = await subtle.generateKey(
    { name: 'ECDH', namedCurve: 'P-256' },
    false, // extractable: false -> private key can never be exported or leave memory
    ['deriveBits'],
  )

  const clientPubRaw = new Uint8Array(await subtle.exportKey('raw', clientKeyPair.publicKey))
  if (clientPubRaw.length !== 65 || clientPubRaw[0] !== 0x04) {
    throw new Error('Failed to export uncompressed P-256 public key (expected 65 bytes starting with 0x04)')
  }
  const clientPublicKey = base64urlEncode(clientPubRaw)

  // 2. Generate 32-byte cryptographic random nonce
  const nonceBytes = crypto.getRandomValues(new Uint8Array(32))
  const nonce = base64urlEncode(nonceBytes)

  // 3. POST /agent/v1/pairing/start
  const expectedOrigin = getExpectedOrigin()
  const startEndpoint = `${baseUrl.replace(/\/+$/, '')}/pairing/start`
  const startResp = await fetch(startEndpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Origin: expectedOrigin,
    },
    redirect: 'error',
    credentials: 'omit',
    body: JSON.stringify({
      publicKey: clientPublicKey,
      nonce,
    }),
  })

  if (!startResp.ok) {
    const text = await startResp.text().catch(() => '')
    throw new Error(`配对初始化失败 (${startResp.status}): ${text || startResp.statusText}`)
  }

  const startData = (await startResp.json()) as PairingStartResponse

  // 4. Validate protocol version and binding environment
  if (startData.version !== PAIRING_PROTOCOL_VERSION) {
    throw new Error(`不支持的配对协议版本: ${startData.version} (期望: ${PAIRING_PROTOCOL_VERSION})`)
  }

  if (startData.origin !== expectedOrigin) {
    throw new Error(`配对 Origin 不匹配 (期望: ${expectedOrigin}, 服务端返回: ${startData.origin})`)
  }

  if (startData.host !== targetUrl.host) {
    throw new Error(`配对 Host 不匹配 (期望: ${targetUrl.host}, 服务端返回: ${startData.host})`)
  }

  if (!startData.pairId || typeof startData.pairId !== 'string') {
    throw new Error('配对服务端返回无效 pairId')
  }

  if (!startData.compareCode || typeof startData.compareCode !== 'string') {
    throw new Error('配对服务端未返回人工核对比较码')
  }

  const expiresAtMs = typeof startData.expiresAt === 'number'
    ? (startData.expiresAt < 10_000_000_000 ? startData.expiresAt * 1000 : startData.expiresAt)
    : Date.parse(String(startData.expiresAt))
  if (isNaN(expiresAtMs) || expiresAtMs <= Date.now()) {
    throw new Error('配对服务端返回已过期的会话')
  }

  // Validate server public key
  const serverPubBytes = base64urlDecode(startData.serverPublicKey)
  if (serverPubBytes.length !== 65 || serverPubBytes[0] !== 0x04) {
    throw new Error('服务端返回的公钥格式无效 (必须为 65 字节原始未压缩 P-256 公钥)')
  }

  // 5. Compute exact AAD
  const aadArray = [
    startData.version,
    startData.instanceId,
    startData.pairId,
    clientPublicKey,
    startData.serverPublicKey,
    nonce,
    startData.origin,
    startData.host,
    startData.owner,
  ]
  const aadString = JSON.stringify(aadArray)
  const aadBytes = new TextEncoder().encode(aadString)

  // 6. Derive shared secret (256 bits) using ECDH
  const importedServerKey = await subtle.importKey(
    'raw',
    serverPubBytes,
    { name: 'ECDH', namedCurve: 'P-256' },
    false,
    [],
  )

  const sharedSecretBits = await subtle.deriveBits(
    { name: 'ECDH', public: importedServerKey },
    clientKeyPair.privateKey,
    256,
  )

  // 7. HKDF-SHA256 derive 512 bits (64 bytes): first 32 bytes AES-256-GCM, next 32 bytes HMAC-SHA256
  const hkdfKey = await subtle.importKey('raw', sharedSecretBits, { name: 'HKDF' }, false, ['deriveBits'])
  const derivedBits = await subtle.deriveBits(
    { name: 'HKDF', hash: 'SHA-256', salt: nonceBytes, info: aadBytes },
    hkdfKey,
    512,
  )

  const aesKeyBytes = derivedBits.slice(0, 32)
  const hmacKeyBytes = derivedBits.slice(32, 64)

  const aesKey = await subtle.importKey('raw', aesKeyBytes, { name: 'AES-GCM' }, false, ['decrypt'])
  const hmacKey = await subtle.importKey('raw', hmacKeyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'])

  // 8. State machine for poll / cancel
  let counter = 0
  let closed = false
  let settledStatus: PairingPollResult['status'] | null = null

  async function signProof(action: 'poll' | 'cancel', currentCounter: number): Promise<string> {
    const message = JSON.stringify([action, startData.pairId, currentCounter])
    const messageBytes = new TextEncoder().encode(message)
    const sig = await subtle.sign('HMAC', hmacKey, messageBytes)
    return base64urlEncode(new Uint8Array(sig))
  }

  const handle: LocalPairingHandle = {
    version: startData.version,
    pairId: startData.pairId,
    instanceId: startData.instanceId,
    owner: startData.owner,
    origin: startData.origin,
    host: startData.host,
    compareCode: startData.compareCode,
    expiresAt: expiresAtMs,

    isClosed() {
      return closed
    },

    async poll(): Promise<PairingPollResult> {
      if (settledStatus) return { status: settledStatus }
      if (closed) return { status: 'cancelled' }
      if (Date.now() > expiresAtMs) {
        settledStatus = 'expired'
        closed = true
        return { status: 'expired' }
      }

      counter += 1
      const proof = await signProof('poll', counter)

      const pollResp = await fetch(`${baseUrl.replace(/\/+$/, '')}/pairing/poll`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Origin: startData.origin,
        },
        redirect: 'error',
        credentials: 'omit',
        body: JSON.stringify({
          pairId: startData.pairId,
          counter,
          proof,
        }),
      })

      if (!pollResp.ok) {
        if (pollResp.status === 403 || pollResp.status === 401) {
          settledStatus = 'denied'
          closed = true
          return { status: 'denied' }
        }
        if (pollResp.status === 410) {
          settledStatus = 'expired'
          closed = true
          return { status: 'expired' }
        }
        const text = await pollResp.text().catch(() => '')
        throw new Error(`轮询配对状态失败 (${pollResp.status}): ${text || pollResp.statusText}`)
      }

      const body = (await pollResp.json()) as {
        status: 'pending' | 'approved' | 'denied' | 'expired' | 'cancelled'
        iv?: string
        ciphertext?: string
      }

      if (body.status === 'pending') {
        return { status: 'pending' }
      }

      if (body.status === 'denied' || body.status === 'expired' || body.status === 'cancelled') {
        settledStatus = body.status
        closed = true
        return { status: body.status }
      }

      if (body.status === 'approved') {
        if (!body.iv || !body.ciphertext) {
          throw new Error('批准报文缺少 iv 或 ciphertext 密文')
        }

        const ivBytes = base64urlDecode(body.iv)
        const ciphertextBytes = base64urlDecode(body.ciphertext)

        // Decrypt AES-256-GCM using AAD
        let decryptedBytes: ArrayBuffer
        try {
          decryptedBytes = await subtle.decrypt(
            { name: 'AES-GCM', iv: ivBytes, additionalData: aadBytes },
            aesKey,
            ciphertextBytes,
          )
        } catch {
          throw new Error('配对凭据密文解密失败 (AAD 绑定验证失败或密文被篡改)')
        }

        const plaintext = new TextDecoder().decode(decryptedBytes)
        let grant: {
          token?: string
          expiresAt?: number
          owner?: string
          instanceId?: string
          origin?: string
          host?: string
        }
        try {
          grant = JSON.parse(plaintext)
        } catch {
          throw new Error('解密后的凭据内容不是有效的 JSON 结构')
        }

        // Validate all grant fields
        if (typeof grant.token !== 'string' || !grant.token) {
          throw new Error('解密凭据中未包含有效 token')
        }
        const grantExpiresAtMs = typeof grant.expiresAt === 'number'
          ? (grant.expiresAt < 10_000_000_000 ? grant.expiresAt * 1000 : grant.expiresAt)
          : Date.parse(String(grant.expiresAt))
        if (isNaN(grantExpiresAtMs) || grantExpiresAtMs <= Date.now()) {
          throw new Error('解密凭据已过期')
        }
        if (grant.owner !== startData.owner) {
          throw new Error(`解密凭据 owner (${grant.owner}) 与配对会话 (${startData.owner}) 不匹配`)
        }
        if (grant.instanceId !== startData.instanceId) {
          throw new Error(`解密凭据 instanceId (${grant.instanceId}) 与配对会话 (${startData.instanceId}) 不匹配`)
        }
        if (grant.origin !== startData.origin) {
          throw new Error(`解密凭据 origin (${grant.origin}) 与配对会话 (${startData.origin}) 不匹配`)
        }
        if (grant.host !== startData.host) {
          throw new Error(`解密凭据 host (${grant.host}) 与配对会话 (${startData.host}) 不匹配`)
        }

        // Install token strictly into client memory with its server-bound expiry
        installPairedAuthorization(baseUrl, grant.token, grantExpiresAtMs)
        settledStatus = 'approved'
        closed = true
        return { status: 'approved' }
      }

      return { status: 'pending' }
    },

    async cancel(): Promise<void> {
      if (closed) return
      closed = true
      settledStatus = 'cancelled'

      try {
        counter += 1
        const proof = await signProof('cancel', counter)
        await fetch(`${baseUrl.replace(/\/+$/, '')}/pairing/cancel`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Origin: startData.origin,
          },
          redirect: 'error',
          credentials: 'omit',
          body: JSON.stringify({
            pairId: startData.pairId,
            counter,
            proof,
          }),
        })
      } catch {
        // cancellation is best-effort over network
      }
    },
  }

  return handle
}
