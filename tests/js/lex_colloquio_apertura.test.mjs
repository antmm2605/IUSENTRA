// Apertura della chiamata con Lex: toccando il telefono la segretaria saluta (testo del server) e poi ascolta.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const code = readFileSync(new URL('../../web/static/js/lex-colloquio.js', import.meta.url), 'utf8')
const sorgente = code.slice(code.indexOf('async function saluta()'), code.indexOf("root.querySelector('.lex-apri').onclick"))
const foglio = readFileSync(new URL('../../frontend/src/features/lex/LexColloquioSheet.tsx', import.meta.url), 'utf8')
const barra = readFileSync(new URL('../../frontend/src/components/layout/TopBar.tsx', import.meta.url), 'utf8')

function ambiente({portal = null, risposta = {ok: true, text: 'Buongiorno, Avvocato Rossi. Come posso esserle utile?',
  voice: 'Buongiorno, Avvocato Rossi. Come posso esserle utile?', context: 'firmato'}, stato = 200, audioServer = true,
  aperto = false, inCorso = null, giaDetto = ''} = {}) {
  const richieste = [], lette = [], fermate = [], ascolti = [], aperture = []
  const reply = {textContent: giaDetto, dataset: {}}
  const dialog = {open: aperto, showModal() { this.open = true; aperture.push('apri') }}
  const finestra = {AudioContext: function () {}, speechSynthesis: {getVoices: () => []}}
  const fabbrica = new Function('portal', 'account', 'reply', 'begin', 'stop', 'leggiRisposta', 'played', 'audioContext',
    'fetch', 'document', 'window', 'dialog', 'serverAudio', 'android', 'navigator', 'capture', 'status', 'active',
    'let conversation = "", fraseParlata = "";' + sorgente +
    '; return {saluta, listen, apriChiamata, stato: () => ({conversation, fraseParlata})}')
  const modulo = fabbrica(portal, {user: {username: 'avv'}, tenant: {slug: 'studio'}}, reply,
    () => ({aborted: false}), messaggio => fermate.push(messaggio ?? ''),
    (segnale, fine) => { lette.push(reply.textContent); fine() }, (...a) => lette.push(['ascolta', ...a]), () => ({}),
    async (url, opzioni) => { richieste.push([url, JSON.parse(opzioni.body), opzioni.headers]); return {ok: stato === 200, json: async () => risposta} },
    {querySelector: () => ({content: 'csrf'})}, finestra, dialog, audioServer, false, {mediaDevices: {}},
    segnale => { ascolti.push('microfono del server') }, {textContent: ''}, inCorso)
  return {modulo, richieste, lette, fermate, reply, ascolti, aperture, dialog, finestra}
}

const attesa = () => new Promise(risolvi => setTimeout(risolvi, 0))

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
  await attesa()
  assert.equal(guasto.reply.textContent, '')
  // Il saluto mancato non chiude la chiamata: parte l'ascolto.
  assert.deepEqual(guasto.fermate, [])
  assert.deepEqual(guasto.ascolti, ['microfono del server'])
  const portale = ambiente({portal: {dataset: {token: 't'}}})
  await portale.modulo.saluta()
  assert.equal(portale.richieste.length, 0)
})

test('Una sola apertura per ogni punto d’ingresso: apre il dialogo, saluta e poi ascolta', async () => {
  const {modulo, richieste, lette, aperture, reply, finestra} = ambiente()
  modulo.apriChiamata()
  await attesa()
  assert.deepEqual(aperture, ['apri'])
  assert.equal(richieste.length, 1)
  assert.equal(richieste[0][1].apertura, true)
  assert.deepEqual(lette, [reply.textContent, ['ascolta', false, false]])
  // Il pulsante del riepilogo e il telefono della barra in alto usano la stessa funzione.
  assert.match(code, /window\.iusentraApriChiamataLex = apriChiamata\s*root\.querySelector\('\.lex-apri'\)\.onclick = apriChiamata/)
  assert.match(foglio, /window\.iusentraApriChiamataLex\(\)/)
  assert.doesNotMatch(foglio, /Avvia voce/)
  assert.match(barra, /onClick=\{apriColloquioLex\} aria-label="Parla con Lex"/)
  assert.equal(typeof finestra.iusentraApriChiamataLex, 'function')
})

test('A chiamata in corso il telefono non ricomincia; a saluto già detto riparte l’ascolto', async () => {
  const inCorso = ambiente({aperto: true, inCorso: {abort() {}}})
  inCorso.modulo.apriChiamata()
  await attesa()
  assert.deepEqual(inCorso.aperture, [])
  assert.equal(inCorso.richieste.length, 0)
  assert.deepEqual(inCorso.ascolti, [])
  const ripresa = ambiente({aperto: true, giaDetto: 'Buongiorno, Avvocato Rossi. Come posso esserle utile?'})
  ripresa.modulo.apriChiamata()
  await attesa()
  assert.equal(ripresa.richieste.length, 0)
  assert.deepEqual(ripresa.ascolti, ['microfono del server'])
})

test('Sul computer senza riconoscimento del browser si usa l’audio del server, senza messaggio di errore', async () => {
  const conServer = ambiente()
  await conServer.modulo.listen()
  assert.deepEqual(conServer.ascolti, ['microfono del server'])
  assert.deepEqual(conServer.fermate, [])
  const senza = ambiente({audioServer: false})
  await senza.modulo.listen()
  assert.deepEqual(senza.ascolti, [])
  assert.equal(senza.fermate.length, 1)
  assert.match(senza.fermate[0], /Puoi scrivere la domanda/)
})

test('La chiamata si chiude con le parole di chiusura, non con una domanda che le contiene', () => {
  const fine = new Function(code.slice(code.indexOf('const FINE_CHIAMATA'), code.indexOf('function played(')) + '; return FINE_CHIAMATA')()
  for (const frase of ['Termina', 'termina.', 'Chiudi la chiamata', 'Riaggancia, grazie', 'basta così', 'Va bene, termina la telefonata', 'stop'])
    assert.ok(fine.test(frase), frase)
  for (const frase of ['Termine per l’appello', 'Chiudi il fascicolo Rossi', 'Basta il deposito telematico?', 'Fine del termine di impugnazione', 'termina la pratica'])
    assert.ok(!fine.test(frase), frase)
})

test('Sul computer la chiamata ha la stessa presentazione del telefono, in una scheda', () => {
  const chiamata = readFileSync(new URL('../../web/static/js/lex-chiamata.js', import.meta.url), 'utf8')
  const stile = readFileSync(new URL('../../web/static/lex-colloquio.css', import.meta.url), 'utf8')
  assert.match(chiamata, /function apri\(\) \{\s*dialog\.classList\.add\('is-chiamata'\)\s*dialog\.classList\.toggle\('is-scrivania', !telefono\(\)\)/)
  assert.match(stile, /dialog\.is-chiamata\.is-scrivania \{/)
})
