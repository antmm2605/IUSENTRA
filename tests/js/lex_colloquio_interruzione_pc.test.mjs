// 24/12/2026, prova con audio vero: sul computer Lex non si poteva interrompere mentre parlava, perché l'ascolto
// sopra la voce era limitato ai telefoni Android. Vale ovunque il browser confermi la cancellazione dell'eco.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const codice = readFileSync(new URL('../../web/static/js/lex-colloquio.js', import.meta.url), 'utf8')

test("l'interruzione mentre Lex parla non dipende dal telefono Android", () => {
  const riga = codice.split('\n').find(r => r.includes('speakWithInterrupt(signal,interrupt)'))
  const condizione = codice.slice(codice.indexOf('const turn = spoken'), codice.indexOf('speakWithInterrupt(signal,interrupt)'))
  assert.ok(riga, 'il turno parlato con interruzione esiste')
  assert.doesNotMatch(condizione, /\bandroid\b/)
  assert.match(condizione, /echoVerified/, "senza cancellazione dell'eco verificata non si ascolta sopra la voce")
})
