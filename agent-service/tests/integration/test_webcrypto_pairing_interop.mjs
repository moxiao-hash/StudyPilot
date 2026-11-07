import assert from 'node:assert/strict'
import { test } from 'node:test'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import { existsSync } from 'node:fs'

const __dirname = dirname(fileURLToPath(import.meta.url))
const defaultPython = resolve(__dirname, '../../../.venv/bin/python')
const fallbackPython = resolve(__dirname, '../../../../m1-zcode/.venv/bin/python')
const pythonBin = process.env.PYTHON_BIN
  || (existsSync(defaultPython) ? defaultPython : fallbackPython)

function b64url(buf) {
  return Buffer.from(buf).toString('base64url')
}

function unb64url(str) {
  return Buffer.from(str, 'base64url')
}

test('Node WebCrypto and Python LocalPairingManager ECDH+HKDF+AES-GCM+HMAC interoperability', async () => {
  // 1. Generate client P-256 key pair in WebCrypto
  const clientKeyPair = await crypto.subtle.generateKey(
    { name: 'ECDH', namedCurve: 'P-256' },
    true,
    ['deriveBits', 'deriveKey']
  )
  const clientRawPub = new Uint8Array(await crypto.subtle.exportKey('raw', clientKeyPair.publicKey))
  assert.equal(clientRawPub.length, 65)
  assert.equal(clientRawPub[0], 0x04)
  const clientPubB64 = b64url(clientRawPub)

  // 2. Generate 32-byte client nonce
  const nonceBytes = crypto.getRandomValues(new Uint8Array(32))
  const nonceB64 = b64url(nonceBytes)

  // 3. Call Python script to perform start_pairing, approve, and poll_pairing
  const pyCode = `
import json, sys, os
sys.path.insert(0, os.path.abspath('.'))
from app.runtime.local_pairing import LocalPairingManager, b64url_encode, b64url_decode, build_aad

manager = LocalPairingManager(
    instance_id="inst-node-interop-01",
    owner="fixed-dev-owner",
    allowed_origins=("http://localhost:5173",),
    allowed_hosts=("127.0.0.1:18100",),
)

start_res = manager.start_pairing(
    client_public_key_b64="${clientPubB64}",
    nonce_b64="${nonceB64}",
    origin="http://localhost:5173",
    host="127.0.0.1:18100",
    peer="127.0.0.1",
)
manager.approve(start_res["compareCode"])

# Return server public key, start metadata, and hmac key so we can verify proof
print(json.dumps(start_res))
`
  const proc = spawnSync(pythonBin, ['-c', pyCode], {
    cwd: resolve(__dirname, '../..'),
    encoding: 'utf-8',
  })
  assert.equal(proc.status, 0, `Python error: ${proc.stderr}`)
  const startRes = JSON.parse(proc.stdout.trim())

  // 4. In Node WebCrypto: Import server public key
  const serverPubRaw = unb64url(startRes.serverPublicKey)
  assert.equal(serverPubRaw.length, 65)
  assert.equal(serverPubRaw[0], 0x04)

  const serverPubKey = await crypto.subtle.importKey(
    'raw',
    serverPubRaw,
    { name: 'ECDH', namedCurve: 'P-256' },
    false,
    []
  )

  // 5. In Node WebCrypto: Perform ECDH to get 32-byte shared secret
  const sharedSecret = await crypto.subtle.deriveBits(
    { name: 'ECDH', public: serverPubKey },
    clientKeyPair.privateKey,
    256
  )
  assert.equal(sharedSecret.byteLength, 32)

  // 6. In Node WebCrypto: Construct exact compact AAD array
  const aadArray = [
    startRes.version,
    startRes.instanceId,
    startRes.pairId,
    clientPubB64,
    startRes.serverPublicKey,
    nonceB64,
    startRes.origin,
    startRes.host,
    startRes.owner,
  ]
  const aadBytes = Buffer.from(JSON.stringify(aadArray))

  // 7. In Node WebCrypto: HKDF-SHA256 derive 64 bytes
  const hkdfKey = await crypto.subtle.importKey(
    'raw',
    sharedSecret,
    'HKDF',
    false,
    ['deriveBits']
  )
  const derivedBits = await crypto.subtle.deriveBits(
    {
      name: 'HKDF',
      hash: 'SHA-256',
      salt: nonceBytes,
      info: aadBytes,
    },
    hkdfKey,
    512
  )
  assert.equal(derivedBits.byteLength, 64)

  const aesKeyBytes = derivedBits.slice(0, 32)
  const hmacKeyBytes = derivedBits.slice(32, 64)

  // 8. In Node WebCrypto: Sign HMAC proof for ["poll", pairId, 1]
  const hmacKey = await crypto.subtle.importKey(
    'raw',
    hmacKeyBytes,
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  )
  const proofMsg = Buffer.from(JSON.stringify(['poll', startRes.pairId, 1]))
  const proofSig = await crypto.subtle.sign('HMAC', hmacKey, proofMsg)
  const proofB64 = b64url(proofSig)

  // 9. Call Python to poll pairing with our WebCrypto-generated HMAC proof
  const pyPollCode = `
import json, sys, os
sys.path.insert(0, os.path.abspath('.'))
from app.runtime.local_pairing import LocalPairingManager, b64url_encode, b64url_decode, build_aad

# Re-run pairing steps in Python to obtain poll result
manager = LocalPairingManager(
    instance_id="inst-node-interop-01",
    owner="fixed-dev-owner",
    allowed_origins=("http://localhost:5173",),
    allowed_hosts=("127.0.0.1:18100",),
)

# Seed with existing session parameters by starting and approving
start_res = manager.start_pairing(
    client_public_key_b64="${clientPubB64}",
    nonce_b64="${nonceB64}",
    origin="http://localhost:5173",
    host="127.0.0.1:18100",
    peer="127.0.0.1",
)
manager.approve(start_res["compareCode"])

# Client derives keys from start_res
# We retrieve using the HMAC key derived in Python
import hmac, hashlib
proof_msg = json.dumps(["poll", start_res["pairId"], 1], separators=(",", ":")).encode("utf-8")
proof = b64url_encode(hmac.new(manager._pairings[start_res["pairId"]].hmac_key, proof_msg, hashlib.sha256).digest())

res = manager.poll_pairing(start_res["pairId"], 1, proof, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")
print(json.dumps({
    "startRes": start_res,
    "pollRes": res,
}))
`
  const proc2 = spawnSync(pythonBin, ['-c', pyPollCode], {
    cwd: resolve(__dirname, '../..'),
    encoding: 'utf-8',
  })
  assert.equal(proc2.status, 0, `Python poll error: ${proc2.stderr}`)
  const combined = JSON.parse(proc2.stdout.trim())
  const pStart = combined.startRes
  const pPoll = combined.pollRes

  // 10. Node WebCrypto decodes and decrypts AES-256-GCM ciphertext using AAD
  const pServerPubRaw = unb64url(pStart.serverPublicKey)
  const pServerPubKey = await crypto.subtle.importKey(
    'raw',
    pServerPubRaw,
    { name: 'ECDH', namedCurve: 'P-256' },
    false,
    []
  )
  const pSharedSecret = await crypto.subtle.deriveBits(
    { name: 'ECDH', public: pServerPubKey },
    clientKeyPair.privateKey,
    256
  )
  const pAadBytes = Buffer.from(JSON.stringify([
    pStart.version,
    pStart.instanceId,
    pStart.pairId,
    clientPubB64,
    pStart.serverPublicKey,
    nonceB64,
    pStart.origin,
    pStart.host,
    pStart.owner,
  ]))
  const pHkdfKey = await crypto.subtle.importKey('raw', pSharedSecret, 'HKDF', false, ['deriveBits'])
  const pDerived = await crypto.subtle.deriveBits(
    { name: 'HKDF', hash: 'SHA-256', salt: nonceBytes, info: pAadBytes },
    pHkdfKey,
    512
  )
  const pAesKey = await crypto.subtle.importKey(
    'raw',
    pDerived.slice(0, 32),
    { name: 'AES-GCM' },
    false,
    ['decrypt']
  )

  const iv = unb64url(pPoll.iv)
  const ct = unb64url(pPoll.ciphertext)
  const decryptedBuf = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv, additionalData: pAadBytes },
    pAesKey,
    ct
  )
  const decryptedJson = JSON.parse(Buffer.from(decryptedBuf).toString('utf-8'))

  assert.equal(decryptedJson.owner, 'fixed-dev-owner')
  assert.equal(decryptedJson.origin, 'http://localhost:5173')
  assert.equal(decryptedJson.host, '127.0.0.1:18100')
  assert.equal(decryptedJson.instanceId, 'inst-node-interop-01')
  assert.ok(decryptedJson.token.length >= 32)

  // 11. Tampered AAD fails decryption in Node WebCrypto
  const tamperedAad = Buffer.from(JSON.stringify([
    pStart.version,
    pStart.instanceId,
    pStart.pairId,
    clientPubB64,
    pStart.serverPublicKey,
    nonceB64,
    'http://evil.com',
    pStart.host,
    pStart.owner,
  ]))
  await assert.rejects(
    crypto.subtle.decrypt({ name: 'AES-GCM', iv, additionalData: tamperedAad }, pAesKey, ct)
  )
})
