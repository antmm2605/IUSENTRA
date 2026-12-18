// Apertura della chiamata con Lex: toccando il telefono la segretaria saluta (testo del server) e poi ascolta.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const code = readFileSync(new URL('../../web/static/js/lex-colloquio.js', import.meta.url), 'utf8')
const sorgente = code.slice(code.indexOf('async function saluta()'), code.indexOf("root.querySelector('.lex-apri').onclick"))

function ambiente({portal = null, risposta = {ok: true, text: 'Buongiorno, Avvocato Rossi. Come posso esserle utile?',
  voice: 'Buongiorno, Avvocato Rossi. Come posso esserle utile?', context: 'firmato'}, stato = 200} = {}) {
  const richieste = [], lette = [], fermate = []
  const reply = {textContent: '', dataset: {}}
  const fabbrica = new Function('portal', 'account', 'reply', 'begin', 'stop', 'leggiRisposta', 'played', 'audioContext',
    'fetch', 'document', 'window',
    'let active = null, conversation = "", fraseParlata = "";' + sorgente +
    '; return {saluta, stato: () => ({conversation, fraseParlata})}')
  const modulo = fabbrica(portal, {user: {username: 'avv'}, tenant: {slug: 'studio'}}, reply,
    () => ({aborted: false}), messaggio => fermate.push(messaggio ?? ''),
    (segnale, fine) => { lette.push(reply.textContent); fine() }, (...a) => lette.push(['ascolta', ...a]), () => ({}),
    async (url, opzioni) => { richieste.push([url, JSON.parse(opzioni.body), opzioni.headers]); return {ok: stato === 200, json: async () => risposta} },
    {querySelector: () => ({content: 'csrf'})}, {AudioContext: function () {}, speechSynthesis: {getVoices: () => []}})
  return {modulo, richieste, lette, fermate, reply}
}

test('Toccando il telefono parte il saluto del server e poi l’ascolto', async () => {
  const {modulo, richieste, lette, reply} = ambiente()
  await modulo.saluta()
  assert.equal(richieste.length, 1)
  const [url, corpo, intestazioni] = richieste[0]
  assert.equal(url, '/api/dashboard/lex-colloquio')
  assert.equal(corpo.apertura, true)
  assert.equal(corpo.username, 'avv')
  assert.equal(corpo.tenant, 'studio')
  assert.equal(intestazioni['X-CSRF-Token'], 'csrf')
  assert.equal(reply.textContent, 'Buongiorno, Avvocato Rossi. Come posso esserle utile?')
  assert.equal(modulo.stato().conversation, 'firmato')
  assert.equal(modulo.stato().fraseParlata, reply.textContent)
  // Detto il saluto, si passa all'ascolto senza contare una risposta a domanda.
  assert.deepEqual(lette, [reply.textContent, ['ascolta', false, false]])
})

test('Senza saluto la chiamata resta utilizzabile e nel portale del cliente non si saluta come allo studio', async () => {
  const guasto = ambiente({stato: 503})
  await guasto.modulo.saluta()
  assert.equal(guasto.reply.textContent, '')
  assert.deepEqual(guasto.fermate, [''])
  const portale = ambiente({portal: {dataset: {token: 't'}}})
  await portale.modulo.saluta()
  assert.equal(portale.richieste.length, 0)
})

test('Il pulsante del telefono apre il dialogo e saluta', () => {
  assert.match(code, /\.lex-apri'\)\.onclick = \(\)=>\{\s*dialog\.showModal\(\)\s*void saluta\(\)\s*\}/)
})
