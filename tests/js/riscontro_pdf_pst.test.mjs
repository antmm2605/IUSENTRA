import './support/resolve_ts_extensionless.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { confrontaOriginalePst } from '../../frontend/src/services/riscontroPdfPst.ts'

const download = '/fascicoli/F1/documenti/D1/visualizza?impronta=verificata'
const id = 'MINISTERIALE-1'

function originale(contenuto, idDocumento = id) {
  return { files: [{ original_documento_portale: true, id_documento_portale: idDocumento,
    contenuto_b64: Buffer.from(contenuto).toString('base64') }], failures: [] }
}

test('confronta esattamente i byte dei due PDF', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url, opzioni) => {
    assert.equal(url, download)
    assert.equal(opzioni.cache, 'no-store')
    assert.equal(opzioni.redirect, 'error')
    return new Response('%PDF-1.7\ncontenuto A')
  })
  assert.deepEqual(await confrontaOriginalePst(download, id, async () => originale('%PDF-1.7\ncontenuto A')), { identici: true, p7m: false })
  assert.deepEqual(await confrontaOriginalePst(download, id, async () => originale('%PDF-1.7\ncontenuto B')), { identici: false, p7m: false })
  assert.deepEqual(await confrontaOriginalePst(download, id, async () => originale('%PDF-1.7\ncontenuto AB')), { identici: false, p7m: false })
  await assert.rejects(confrontaOriginalePst(download, id, async () => originale('%PDF-1.7\ncontenuto A', 'ALTRO')),
    /identificativo richiesto/)
  await assert.rejects(confrontaOriginalePst(download, id, async () => originale('originale p7m')), /P7M/)
})

test('una modifica al PDF archiviato ferma il confronto prima dello scarico dal registro', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 409 }))
  const scarica = t.mock.fn()
  await assert.rejects(confrontaOriginalePst(download, id, scarica), /PDF archiviato è cambiato/)
  assert.equal(scarica.mock.calls.length, 0)
})

test('ricontrolla l’impronta al termine dello scarico ministeriale', async (t) => {
  let scaricato = false
  t.mock.method(globalThis, 'fetch', async (_url, opzioni) => {
    if (opzioni.method === 'HEAD') {
      assert.equal(scaricato, true)
      return new Response(null, { status: 409 })
    }
    assert.equal(scaricato, false)
    return new Response('%PDF-1.7\ncontenuto A')
  })
  await assert.rejects(confrontaOriginalePst(download, id, async () => {
    scaricato = true
    return originale('%PDF-1.7\ncontenuto A')
  }), /PDF archiviato è cambiato/)
})

test('invia il contenitore P7M al confronto del contenuto senza attribuire una firma verificata', async (t) => {
  const confrontaP7m = '/fascicoli/F1/documenti/D1/confronta-p7m?impronta=verificata'
  t.mock.method(globalThis, 'fetch', async (url, opzioni) => {
    if (url === download) return new Response('%PDF-1.7\ncontenuto A')
    assert.equal(url, confrontaP7m)
    assert.equal(opzioni.method, 'POST')
    assert.equal(opzioni.headers['Content-Type'], 'application/pkcs7-mime')
    assert.equal(Buffer.from(opzioni.body).toString(), 'busta p7m')
    return Response.json({ ok: true, identici: true, firma_busta: "assente" })
  })
  assert.deepEqual(await confrontaOriginalePst(download, id, async () => originale('busta p7m'), confrontaP7m),
    { identici: true, p7m: true, firmaBusta: "assente" })
})
