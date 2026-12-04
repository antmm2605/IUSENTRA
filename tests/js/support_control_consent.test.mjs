import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { AgentScreenRelay } from '../../frontend/src/components/supportCustomer/agentScreenRelay.ts'
import { acquireCustomerMedia } from '../../frontend/src/components/supportCustomer/customerMedia.ts'

test('il controllo richiede consenso e resta disattivato durante la revoca', async () => {
  const calls = []
  const replies = []
  let releaseDisarm
  const relay = new AgentScreenRelay({
    agent: {
      async fetchAgent(path) {
        calls.push(path)
        if (path === '/disarm') await new Promise(resolve => { releaseDisarm = resolve })
        return { ok: true, image: path === '/screenshot' ? 'data:image/jpeg;base64,AAA=' : undefined }
      },
    },
    publicId: 'sessione-sintetica',
    token: 'token-sintetico',
    send(message) {
      replies.push(message)
      return true
    },
    onStatus() {},
    isClosed: () => false,
  })
  relay.restartTimer = () => {}

  const message = { type: 'remote_control', id: 'prova' }
  await relay.executeRemoteCommand(message, false)
  assert.deepEqual(calls, [])
  assert.equal(replies.at(-1).ok, false)

  await assert.rejects(relay.ensureControl(), /condividere il desktop/)
  assert.deepEqual(calls, [])
  await relay.ensureScreenShare()
  await relay.ensureControl()
  await relay.executeRemoteCommand(message, false)
  assert.deepEqual(calls, ['/status', '/arm', '/status', '/arm'])
  await relay.executeRemoteCommand(message, true)
  assert.equal(replies.at(-1).ok, false)
  await relay.captureAndRelay()
  await relay.executeRemoteCommand(message, true)
  assert.equal(replies.at(-1).ok, true)

  const revocation = relay.disarm()
  await relay.executeRemoteCommand(message, true)
  assert.equal(replies.at(-1).ok, false)
  assert.deepEqual(calls, ['/status', '/arm', '/status', '/arm', '/screenshot', '/execute', '/disarm'])
  releaseDisarm()
  await revocation
})

test('annullare il selettore del browser non condivide il desktop', async (context) => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis.navigator, 'mediaDevices')
  Object.defineProperty(globalThis.navigator, 'mediaDevices', {
    configurable: true,
    value: {
      async getDisplayMedia() { throw new DOMException('Annullato', 'NotAllowedError') },
    },
  })
  context.after(() => {
    if (descriptor) Object.defineProperty(globalThis.navigator, 'mediaDevices', descriptor)
    else delete globalThis.navigator.mediaDevices
  })
  const start = context.mock.fn(async () => {})
  const options = {
    consent: { screen: true, audio: false, chat: true },
    shareDesktop: false,
    micMuted: false,
    relay: { start },
    isActive: () => false,
    onStatus() {},
    onNotice() {},
    onMicMuted() {},
  }
  await assert.rejects(acquireCustomerMedia(options), /Condivisione schermo non disponibile/)
  assert.equal(start.mock.callCount(), 0)
  await acquireCustomerMedia({ ...options, shareDesktop: true })
  assert.equal(start.mock.callCount(), 1)
})
