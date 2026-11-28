import test from 'node:test'
import assert from 'node:assert/strict'
import { filtraArticoli, normalizza, statoDaIndirizzo, unisciGruppi } from '../../frontend/src/components/ricercaUnica/ricercaUnicaDati.ts'
import { isRicercaUnicaRoute } from '../../frontend/src/components/ricercaUnica/rotta.ts'

const ARTICOLI = [
  { id: 1, numero: '126', rubrica: 'Durata e conferma della validità della patente di guida' },
  { id: 2, numero: '126-bis', rubrica: 'Patente a punti' },
  { id: 3, numero: '141', rubrica: 'Velocità' },
  { id: 4, numero: '142', rubrica: 'Limiti di velocità' },
  { id: 5, numero: '186', rubrica: "Guida sotto l'influenza dell'alcool" },
  { id: 6, numero: '186-bis', rubrica: "Guida sotto l'influenza dell'alcool per conducenti di età inferiore a ventuno anni" },
]

test('l’elenco degli articoli si filtra per numero, come nel motore della ricerca', () => {
  assert.deepEqual(filtraArticoli(ARTICOLI, '186').map(a => a.id), [5, 6])
  assert.deepEqual(filtraArticoli(ARTICOLI, 'art. 186').map(a => a.id), [5, 6])
  assert.deepEqual(filtraArticoli(ARTICOLI, '126 bis').map(a => a.id), [2])
  assert.deepEqual(filtraArticoli(ARTICOLI, 'art. 126-bis').map(a => a.id), [2])
  assert.deepEqual(filtraArticoli(ARTICOLI, '999').map(a => a.id), [])
  assert.equal(filtraArticoli(ARTICOLI, '').length, ARTICOLI.length)
})

test('l’elenco degli articoli si filtra per parola della rubrica, accenti esclusi', () => {
  assert.deepEqual(filtraArticoli(ARTICOLI, 'patente').map(a => a.id), [1, 2])
  assert.deepEqual(filtraArticoli(ARTICOLI, 'alcool').map(a => a.id), [5, 6])
  assert.deepEqual(filtraArticoli(ARTICOLI, 'velocità').map(a => a.id), [3, 4])
  assert.deepEqual(filtraArticoli(ARTICOLI, 'velocita').map(a => a.id), [3, 4])
  assert.equal(normalizza('C.P.C.'), 'c p c')
})

test('lo stesso atto in biblioteca e in Gazzetta è una voce fra le norme, con le due fonti', () => {
  const norma = { tipo: 'norme', chiave: 'atto:2023-03-01:32', titolo: 'D.Lgs. 32/2023', fonti: [{ nome: 'Testi vigenti (Normattiva)', link: '' }], dettagli: {} }
  const gu = { tipo: 'gazzetta', chiave: 'atto:2023-03-01:32', titolo: 'DECRETO LEGISLATIVO 1 marzo 2023, n. 32', estremi: 'G.U. SG n. 72 del 25/03/2023', fonti: [{ nome: 'Gazzetta Ufficiale', link: 'https://www.gazzettaufficiale.it/' }], dettagli: {} }
  const altro = { ...gu, chiave: 'atto:2024-01-01:1', titolo: 'Altro' }
  const gruppi = unisciGruppi({ norme: { tipo: 'norme', risultati: [norma] }, gazzetta: { tipo: 'gazzetta', risultati: [gu, altro] } })
  assert.deepEqual(gruppi.norme.risultati[0].fonti.map(f => f.nome), ['Testi vigenti (Normattiva)', 'Gazzetta Ufficiale'])
  assert.deepEqual(gruppi.gazzetta.risultati.map(r => r.titolo), ['Altro'])
  assert.equal(gruppi.gazzetta.uniti_alle_norme, 1)
  assert.equal(norma.fonti.length, 1, 'i dati ricevuti non si modificano')
})

test('domanda, scheda e filtri tornano dall’indirizzo; valori estranei no', () => {
  assert.deepEqual(statoDaIndirizzo('?q=Cassazione+prescrizione&scheda=sentenze&anno=2023&corte=cassazione'), { q: 'Cassazione prescrizione', scheda: 'sentenze', filtri: { corte: 'cassazione', anno: '2023', ente: '' } })
  assert.deepEqual(statoDaIndirizzo('?scheda=altro&anno=23'), { q: '', scheda: 'tutto', filtri: { corte: '', anno: '', ente: '' } })
})

test('la casella unica risponde alla pagina principale e agli indirizzi storici della ricerca', () => {
  for (const rotta of ['/ricerca-legale', '/ricerca-legale/', '/ricerca-legale/ricerca', '/legal-intelligence', '/legal-intelligence/ricerca']) assert.equal(isRicercaUnicaRoute(rotta), true, rotta)
  for (const rotta of ['/ricerca-legale/codici', '/ricerca-legale/news', '/ricerca-legale/mediazione', '/giurisprudenza']) assert.equal(isRicercaUnicaRoute(rotta), false, rotta)
})
