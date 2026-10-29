// Independent Node WebCrypto server test fixture for local pairing interoperability.
// Implements the frozen protocol: P-256 ECDH, HKDF-SHA256 (512 bits), AES-256-GCM + HMAC-SHA256.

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

const subtle = globalThis.crypto.subtle

export interface ServerSession {
  pairId: string
  instanceId: string
  owner: string
  origin: string
  host: string
  version: string
  clientPublicKey: string
  serverPublicKey: string
  nonce: string
  compareCode: string
  expiresAt: number
  aadString: string
  aadBytes: Uint8Array
  aesKey: CryptoKey
  hmacKey: CryptoKey
  lastCounter: number
  status: 'pending' | 'approved' | 'denied' | 'expired' | 'cancelled'
  approvedPacket?: {
    status: 'approved'
    iv: string
    ciphertext: string
  }
}

export class LocalPairingServerFixture {
  readonly sessions = new Map<string, ServerSession>()
  serverKeyPairPromise: Promise<CryptoKeyPair>
  defaultOwner: string
  defaultInstanceId: string
  defaultOrigin: string
  defaultHost: string

  constructor(options?: {
    owner?: string
    instanceId?: string
    origin?: string
    host?: string
  }) {
    this.defaultOwner = options?.owner ?? 'local-developer'
    this.defaultInstanceId = options?.instanceId ?? 'inst-synthetic-01'
    this.defaultOrigin = options?.origin ?? 'http://localhost:5173'
    this.defaultHost = options?.host ?? 'localhost:8100'
    this.serverKeyPairPromise = subtle.generateKey(
      { name: 'ECDH', namedCurve: 'P-256' },
      true,
      ['deriveBits'],
    )
  }

  async handleStart(
    body: { publicKey: string; nonce: string },
    overrides?: {
      version?: string
      origin?: string
      host?: string
      owner?: string
      instanceId?: string
      compareCode?: string
      expiresAt?: number
    },
  ) {
    const serverKeyPair = await this.serverKeyPairPromise
    const serverPubRaw = new Uint8Array(await subtle.exportKey('raw', serverKeyPair.publicKey))
    const serverPublicKey = base64urlEncode(serverPubRaw)

    const clientPubBytes = base64urlDecode(body.publicKey)
    if (clientPubBytes.length !== 65 || clientPubBytes[0] !== 0x04) {
      throw new Error('Invalid client public key: must be raw 65 bytes P-256 uncompressed point')
    }
    const nonceBytes = base64urlDecode(body.nonce)
    if (nonceBytes.length !== 32) {
      throw new Error('Invalid nonce: must be 32 bytes base64url')
    }

    const version = overrides?.version ?? 'studypilot-local-pairing-v1'
    const pairId = `pair-${crypto.randomUUID().slice(0, 8)}`
    const instanceId = overrides?.instanceId ?? this.defaultInstanceId
    const owner = overrides?.owner ?? this.defaultOwner
    const origin = overrides?.origin ?? this.defaultOrigin
    const host = overrides?.host ?? this.defaultHost
    const compareCode = overrides?.compareCode ?? `${Math.floor(1000 + Math.random() * 9000)}-${Math.floor(1000 + Math.random() * 9000)}`
    const expiresAt = overrides?.expiresAt ?? (Date.now() + 120_000)

    const aadArray = [
      version,
      instanceId,
      pairId,
      body.publicKey,
      serverPublicKey,
      body.nonce,
      origin,
      host,
      owner,
    ]
    const aadString = JSON.stringify(aadArray)
    const aadBytes = new TextEncoder().encode(aadString)

    // Import client public key and derive 256 bits shared secret
    const importedClientKey = await subtle.importKey(
      'raw',
      clientPubBytes,
      { name: 'ECDH', namedCurve: 'P-256' },
      false,
      [],
    )
    const sharedSecretBits = await subtle.deriveBits(
      { name: 'ECDH', public: importedClientKey },
      serverKeyPair.privateKey,
      256,
    )

    // HKDF-SHA256 derive 512 bits (64 bytes)
    const hkdfKey = await subtle.importKey('raw', sharedSecretBits, { name: 'HKDF' }, false, ['deriveBits'])
    const derivedBits = await subtle.deriveBits(
      { name: 'HKDF', hash: 'SHA-256', salt: nonceBytes, info: aadBytes },
      hkdfKey,
      512,
    )

    const aesKeyBytes = derivedBits.slice(0, 32)
    const hmacKeyBytes = derivedBits.slice(32, 64)

    const aesKey = await subtle.importKey('raw', aesKeyBytes, { name: 'AES-GCM' }, false, ['encrypt'])
    const hmacKey = await subtle.importKey('raw', hmacKeyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['verify', 'sign'])

    const session: ServerSession = {
      pairId,
      instanceId,
      owner,
      origin,
      host,
      version,
      clientPublicKey: body.publicKey,
      serverPublicKey,
      nonce: body.nonce,
      compareCode,
      expiresAt,
      aadString,
      aadBytes,
      aesKey,
      hmacKey,
      lastCounter: 0,
      status: 'pending',
    }
    this.sessions.set(pairId, session)

    return {
      version,
      instanceId,
      pairId,
      serverPublicKey,
      compareCode,
      expiresAt,
      owner,
      origin,
      host,
    }
  }

  async approve(
    pairId: string,
    options?: {
      token?: string
      expiresAt?: number
      owner?: string
      instanceId?: string
      origin?: string
      host?: string
      customPlaintext?: string
      tamperAad?: boolean
    },
  ) {
    const session = this.sessions.get(pairId)
    if (!session) throw new Error(`Unknown pairId: ${pairId}`)

    const token = options?.token ?? `dev-token-${crypto.randomUUID()}`
    const expiresAt = options?.expiresAt ?? (Date.now() + 1_800_000)
    const owner = options?.owner ?? session.owner
    const instanceId = options?.instanceId ?? session.instanceId
    const origin = options?.origin ?? session.origin
    const host = options?.host ?? session.host

    const plaintext = options?.customPlaintext ?? JSON.stringify({
      token,
      expiresAt,
      owner,
      instanceId,
      origin,
      host,
    })

    const iv = crypto.getRandomValues(new Uint8Array(12))
    const aad = options?.tamperAad ? new TextEncoder().encode('tampered-aad') : session.aadBytes

    const ciphertext = await subtle.encrypt(
      { name: 'AES-GCM', iv, additionalData: aad },
      session.aesKey,
      new TextEncoder().encode(plaintext),
    )

    session.status = 'approved'
    session.approvedPacket = {
      status: 'approved',
      iv: base64urlEncode(iv),
      ciphertext: base64urlEncode(new Uint8Array(ciphertext)),
    }
    return { token, expiresAt, owner, instanceId, origin, host }
  }

  deny(pairId: string) {
    const session = this.sessions.get(pairId)
    if (!session) throw new Error(`Unknown pairId: ${pairId}`)
    session.status = 'denied'
  }

  expire(pairId: string) {
    const session = this.sessions.get(pairId)
    if (!session) throw new Error(`Unknown pairId: ${pairId}`)
    session.status = 'expired'
    session.expiresAt = Date.now() - 1000
  }

  async verifyProof(action: 'poll' | 'cancel', pairId: string, counter: number, proof: string): Promise<ServerSession> {
    const session = this.sessions.get(pairId)
    if (!session) {
      throw new Error('404: Unknown pairing session')
    }
    if (counter <= session.lastCounter) {
      throw new Error('400: Counter must be strictly increasing')
    }
    session.lastCounter = counter

    const message = JSON.stringify([action, pairId, counter])
    const messageBytes = new TextEncoder().encode(message)
    const proofBytes = base64urlDecode(proof)

    const isValid = await subtle.verify('HMAC', session.hmacKey, proofBytes, messageBytes)
    if (!isValid) {
      throw new Error('401: Invalid proof signature')
    }

    if (Date.now() > session.expiresAt) {
      session.status = 'expired'
    }
    return session
  }

  async handlePoll(body: { pairId: string; counter: number; proof: string }) {
    const session = await this.verifyProof('poll', body.pairId, body.counter, body.proof)
    if (session.status === 'expired') {
      return { status: 'expired' }
    }
    if (session.status === 'denied') {
      return { status: 'denied' }
    }
    if (session.status === 'cancelled') {
      return { status: 'cancelled' }
    }
    if (session.status === 'approved' && session.approvedPacket) {
      return session.approvedPacket
    }
    return { status: 'pending' }
  }

  async handleCancel(body: { pairId: string; counter: number; proof: string }) {
    const session = await this.verifyProof('cancel', body.pairId, body.counter, body.proof)
    session.status = 'cancelled'
    return { status: 'cancelled' }
  }

  /**
   * Dispatches fetch requests for pairing endpoints.
   */
  async handleFetch(url: string, init?: RequestInit): Promise<Response | null> {
    const parsed = new URL(url)
    const path = parsed.pathname

    if (path.endsWith('/pairing/start') && init?.method === 'POST') {
      const body = JSON.parse(String(init.body))
      const res = await this.handleStart(body)
      return new Response(JSON.stringify(res), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }

    if (path.endsWith('/pairing/poll') && init?.method === 'POST') {
      const body = JSON.parse(String(init.body))
      try {
        const res = await this.handlePoll(body)
        return new Response(JSON.stringify(res), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      } catch (err: any) {
        const msg = String(err.message)
        const status = msg.startsWith('401') ? 401 : msg.startsWith('400') ? 400 : msg.startsWith('404') ? 404 : 500
        return new Response(JSON.stringify({ error: { message: msg } }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        })
      }
    }

    if (path.endsWith('/pairing/cancel') && init?.method === 'POST') {
      const body = JSON.parse(String(init.body))
      try {
        const res = await this.handleCancel(body)
        return new Response(JSON.stringify(res), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      } catch (err: any) {
        const msg = String(err.message)
        const status = msg.startsWith('401') ? 401 : msg.startsWith('400') ? 400 : 500
        return new Response(JSON.stringify({ error: { message: msg } }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        })
      }
    }

    return null
  }
}
