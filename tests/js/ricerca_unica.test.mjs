import test from 'node:test'
import assert from 'node:assert/strict'
import { loadStudioSearchStats, mapStudioSearchPayload, reindexStudioSearch, searchStudio } from '../../frontend/src/searchData.ts'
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

test('i fogli di stile che usano i gettoni --iu-od-* senza riserva importano il tema che li definisce', async () => {
  // La 2.490.15 mostrava la ricerca unica senza stile: RicercaUnicaPage.css usava var(--iu-od-…) ma il tema
  // arrivava solo se un'altra pagina lo aveva già caricato. Ogni foglio deve portarsi il tema da sé.
  const { readFileSync, readdirSync, statSync } = await import('node:fs')
  const { join, relative } = await import('node:path')
  const radice = new URL('../../frontend/src/', import.meta.url).pathname
  const fogli = []
  const visita = (cartella) => {
    for (const nome of readdirSync(cartella)) {
      const percorso = join(cartella, nome)
      if (statSync(percorso).isDirectory()) visita(percorso)
      else if (nome.endsWith('.css')) fogli.push(percorso)
    }
  }
  visita(radice)
  const senzaTema = fogli.filter((percorso) => {
    const testo = readFileSync(percorso, 'utf8')
    if (percorso.endsWith('impeccable-open-design.css') || testo.includes('impeccable-open-design.css')) return false
    return /var\(--iu-od-[a-z0-9-]+\)/.test(testo)
  }).map((percorso) => relative(radice, percorso))
  assert.deepEqual(senzaTema, [])
  assert.match(readFileSync(join(radice, 'components/RicercaUnicaPage.css'), 'utf8'), /^@import '\.\.\/theme\/impeccable-open-design\.css';/)
})

test('nel passo della sentenza la citazione dell’articolo è evidenziata, il resto no', async () => {
  const { segmentiEvidenziati } = await import('../../frontend/src/components/ricercaUnica/ricercaUnicaDati.ts')
  const parti = segmentiEvidenziati('La responsabilità ex art. 2051 c.c. ha natura oggettiva; l’art.  2051 c.c. non richiede colpa.', ['art. 2051 c.c.'])
  assert.deepEqual(parti.filter(p => p.evidenziato).map(p => p.testo), ['art. 2051 c.c.', 'art.  2051 c.c.'])
  assert.equal(parti.map(p => p.testo).join(''), 'La responsabilità ex art. 2051 c.c. ha natura oggettiva; l’art.  2051 c.c. non richiede colpa.')
  assert.deepEqual(segmentiEvidenziati('testo semplice', []), [{ testo: 'testo semplice', evidenziato: false }])
})

test('«Cita» copia la citazione nell’uso forense, con la data in gg/mm/aaaa', async () => {
  const { citazioneSentenza } = await import('../../frontend/src/components/ricercaUnica/ricercaUnicaDati.ts')
  const base = { tipo: 'sentenze', chiave: '', estremi: '', brano: '', link: '', link_ufficiale: '', fonti: [] }
  assert.equal(citazioneSentenza({ ...base, titolo: 'Cass., sez. 3, ordinanza n. 29715/2026', data: '20/11/2026', anno: '2026', corte: 'cassazione',
    dettagli: { organo: 'Corte di Cassazione — civile', sezione: '3', tipo_provvedimento: 'Ordinanza' } }), 'Cass. civ., sez. III, ord. 20/11/2026, n. 29715')
  assert.equal(citazioneSentenza({ ...base, titolo: 'Cass., sez. U, sentenza n. 12/2024', data: '05/02/2024', anno: '2024', corte: 'cassazione',
    dettagli: { organo: 'Corte di Cassazione — penale', sezione: 'U', tipo_provvedimento: 'sentenza' } }), 'Cass. pen., sez. un., sent. 05/02/2024, n. 12')
  assert.equal(citazioneSentenza({ ...base, titolo: 'Corte cost., sentenza n. 135/2024', data: '18/07/2024', anno: '2024', corte: 'consulta',
    dettagli: { tipo_provvedimento: 'sentenza' } }), 'Corte cost., sent. 18/07/2024, n. 135')
})

test('Ricerca Studio: statistiche riservate assenti, risultati autorizzati conservati', () => {
  const payload = mapStudioSearchPayload({ ok: true, query: 'riscontro', total: 1,
    results: [{ entity_type: 'appuntamento', entity_id: 'A1', title: 'Riscontro', source_url: '/agenda/A1' }] })
  assert.equal(payload.stats, null)
  assert.equal(payload.total, 1)
  assert.equal(payload.results[0].title, 'Riscontro')
  assert.equal(payload.indexingRequired, false)
})

test('Ricerca Studio: indice da preparare distinto da ricerca senza corrispondenze', () => {
  const empty = { ok: true, query: 'riscontro', results: [], total: 0 }
  assert.equal(mapStudioSearchPayload(empty).indexingRequired, false)
  assert.equal(mapStudioSearchPayload({ ...empty, indexing_required: true }).indexingRequired, true)
  assert.equal(mapStudioSearchPayload({ ...empty, stats: { total: 0, per_type: {} } }).stats.total, 0)
})

test('Ricerca Studio: stats403 non impedisce la ricerca e non inventa un indice vuoto', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url) => {
    calls.push(String(url))
    return String(url).endsWith('/stats')
      ? new Response(JSON.stringify({ ok: false, error: 'Permesso richiesto.' }), { status: 403 })
      : new Response(JSON.stringify({ ok: true, total: 1,
        results: [{ entity_type: 'cliente', entity_id: 'C1', title: 'Cliente condiviso', source_url: '/clienti/C1' }] }))
  })
  const [stats, payload] = await Promise.all([loadStudioSearchStats(), searchStudio('cliente', 'all')])
  assert.equal(stats, null)
  assert.equal(payload.ok, true)
  assert.equal(payload.stats, null)
  assert.equal(payload.results[0].title, 'Cliente condiviso')
  assert.equal(calls.length, 2)
})

test('Ricerca Studio: statistiche amministrative realmente vuote restano distinguibili', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({
    ok: true, indexing_required: true, stats: { total: 0, per_type: {}, fts_enabled: false, last_indexed_at: '' },
  })))
  assert.deepEqual(await loadStudioSearchStats(), { total: 0, perType: {}, ftsEnabled: false, lastIndexedAt: '' })
})

test('Ricerca Studio: il diniego di manutenzione spiega il permesso richiesto', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({
    ok: false, error: 'Permesso di configurazione dello studio richiesto.',
  }), { status: 403 }))
  await assert.rejects(reindexStudioSearch(), /Permesso di configurazione dello studio richiesto/)
})
