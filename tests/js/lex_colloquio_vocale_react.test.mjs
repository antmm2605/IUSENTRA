// Chiamata con Lex nel frontend React (frontend/src/features/lex/colloquioVocale.ts): stessa regola della voce
// di lex-colloquio.js. Con la voce del server (Piper paola) si usa sempre quella, anche se il dispositivo ha voci
// italiane proprie (su Windows la prima è Cosimo, maschile); il dispositivo è solo la riserva e sceglie Elsa.
import './support/resolve_ts_extensionless.mjs'
import test from 'node:test'
import assert from 'node:assert/strict'

const {creaColloquio, sbloccaAudio, voceDiRiserva} = await import('../../frontend/src/features/lex/colloquioVocale.ts')

const VOCI = [
  {name: 'Microsoft Cosimo - Italian (Italy)', lang: 'it-IT', localService: true},
  {name: 'Microsoft Elsa - Italian (Italy)', lang: 'it-IT', localService: true},
  {name: 'Microsoft Diego Online (Natural) - Italian (Italy)', lang: 'it-IT', localService: false},
]
const attesa = () => new Promise(risolvi => setTimeout(risolvi, 0))

function ambiente({rispostaServer = 200} = {}) {
  const dette = [], suonate = [], richieste = []
  globalThis.SpeechSynthesisUtterance = class { constructor(t) { this.text = t } }
  globalThis.window = {
    SpeechRecognition: class { start() {} stop() {} abort() {} },
    speechSynthesis: {getVoices: () => VOCI, speak: u => { dette.push(u); if (u.text) queueMicrotask(() => u.onend?.()) },
      cancel() {}, addEventListener() {}},
    AudioContext: class {
      constructor() { this.state = 'running'; this.destination = {} }
      async resume() {}
      async decodeAudioData(dati) { return dati }
      createBufferSource() {
        return {connect() {}, stop() {}, start() { suonate.push(this.buffer); queueMicrotask(() => this.onended?.()) }}
      }
    },
  }
  globalThis.fetch = async (url, opzioni) => {
    richieste.push([url, opzioni.headers['Content-Type'], opzioni.body])
    return {ok: rispostaServer === 200, status: rispostaServer, arrayBuffer: async () => 'audio:' + opzioni.body}
  }
  sbloccaAudio()
  const fasi = []
  const c = creaColloquio({fase: f => fasi.push(f), stato() {}, parziale() {}, turni() {}})
  return {c, dette, suonate, richieste, fasi}
}

test('Saluto con la voce del server anche con voci italiane maschile e femminile sul dispositivo', async () => {
  const {c, dette, suonate, richieste, fasi} = ambiente()
  assert.equal(c.avvia(), true)
  await attesa(); await attesa()
  assert.equal(richieste.length, 1)
  assert.equal(richieste[0][0], '/api/dashboard/lex-audio')
  assert.equal(richieste[0][1], 'text/plain')
  assert.match(suonate[0], /^audio:(Buongiorno|Buon pomeriggio|Buonasera)\. Come posso esserle utile\?$/)
  // Solo l'enunciato vuoto che sblocca la sintesi nel tocco: nessuna voce del dispositivo ha parlato.
  assert.deepEqual(dette.map(u => u.text), [''])
  assert.equal(fasi.at(-1), 'ascolto')
  c.ferma()
})

test('Server che non risponde: ripiego sulla voce femminile del dispositivo', async () => {
  const {c, dette, suonate} = ambiente({rispostaServer: 503})
  c.avvia()
  await attesa(); await attesa()
  assert.equal(suonate.length, 0)
  const parlate = dette.filter(u => u.text)
  assert.equal(parlate.length, 1)
  assert.match(parlate[0].voice.name, /Elsa/)
  c.ferma()
})

test('La voce di riserva evita le voci maschili note anche se «naturali»', () => {
  assert.match(voceDiRiserva(VOCI).name, /Elsa/)
  const senzaFemminili = [VOCI[0], VOCI[2], {name: 'Italiano Italia', lang: 'it_IT'}]
  assert.equal(voceDiRiserva(senzaFemminili).name, 'Italiano Italia')
  assert.equal(voceDiRiserva([VOCI[0]]).name, VOCI[0].name)
})
