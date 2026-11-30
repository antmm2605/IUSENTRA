// Dati della casella unica «Cerca norme, sentenze e prassi» (API /api/v1/ui/ricerca-legale/cerca, motore
// lex/ricerca_unica: lo stesso che usa Lex). Le date arrivano già in gg/mm/aaaa.
import { ensureJson } from '../../api/client'

export type TipoFonte = 'norme' | 'sentenze' | 'prassi' | 'gazzetta' | 'schede' | 'modelli'
export const TIPI: TipoFonte[] = ['norme', 'sentenze', 'prassi', 'gazzetta', 'schede', 'modelli']
export const ETICHETTE: Record<TipoFonte, string> = {
  norme: 'Norme',
  sentenze: 'Sentenze',
  prassi: 'Prassi',
  gazzetta: 'Gazzetta Ufficiale',
  schede: 'Schede di istituto',
  modelli: 'Modelli d’atto',
}
export type Fonte = { nome: string; link: string }
export type Risultato = {
  tipo: TipoFonte
  chiave: string
  titolo: string
  estremi: string
  data: string
  anno: string
  corte: string
  brano: string
  link: string
  link_ufficiale: string
  fonti: Fonte[]
  dettagli: {
    genere?: 'atto' | 'articolo'
    act_id?: number
    article_id?: number
    numero?: string
    rubrica?: string
    articoli?: number
    sfogliabile?: boolean
    altri_titoli?: string[]
    gazzetta?: string
    [chiave: string]: unknown
  }
}
export type Gruppo = {
  tipo: TipoFonte
  etichetta: string
  stato: 'ok' | 'tempo_scaduto' | 'non_disponibile' | 'in_preparazione'
  risultati: Risultato[]
  totale: number
  avvisi: string[]
  archivio: { etichetta: string; link: string }
  uniti_alle_norme?: number
}
export type Interpretazione = {
  atto: { chiave: string; nome: string; sigla: string; estremi: string; urn: string } | null
  articolo: string
  corte: string
  anno: string
  ente: string
  descrizione: string
  tipi_suggeriti: TipoFonte[]
  parole: string[]
}
export type Esito = { ok: boolean; domanda: string; interpretazione: Interpretazione | null; gruppi: Partial<Record<TipoFonte, Gruppo>>; tempi: Record<string, number> }
export type Filtri = { corte: string; anno: string; ente: string }
export const CORTI: { valore: string; etichetta: string }[] = [
  { valore: '', etichetta: 'Tutte le corti' },
  { valore: 'cassazione', etichetta: 'Corte di cassazione' },
  { valore: 'consulta', etichetta: 'Corte costituzionale' },
  { valore: 'amministrativa', etichetta: 'Giustizia amministrativa (TAR, Consiglio di Stato)' },
  { valore: 'merito', etichetta: 'Giudici di merito' },
]
export const ENTI: { valore: string; etichetta: string }[] = [
  { valore: '', etichetta: 'Agenzia delle Entrate e INPS' },
  { valore: 'Agenzia delle Entrate', etichetta: 'Agenzia delle Entrate' },
  { valore: 'INPS', etichetta: 'INPS' },
]
export const ESEMPI = ['codice della strada', 'art. 2051 c.c.', 'art. 645 c.p.c.', 'cedolare secca', 'Cassazione prescrizione', 'd.lgs. 81/2008']

const base = '/api/v1/ui/ricerca-legale'

export function cerca(domanda: string, tipi: TipoFonte[], filtri: Filtri, signal?: AbortSignal) {
  const params = new URLSearchParams({ q: domanda, tipi: tipi.join(',') })
  for (const [nome, valore] of Object.entries(filtri)) if (valore) params.set(nome, valore)
  return ensureJson<Esito>(`${base}/cerca?${params}`, { signal, activity: 'Ricerca nelle fonti…' })
}

export type VoceArticolo = { id: number; numero: string; rubrica: string }
export function indiceAtto(actId: number, signal?: AbortSignal) {
  return ensureJson<{ ok: boolean; totale: number; articoli: VoceArticolo[] }>(`${base}/normativa/atti/${actId}/indice`, { signal, activity: 'Elenco degli articoli…' })
}

export type Comma = { numero: string; testo: string; note?: string[] }
export type TestoArticolo = { id: number; number: string; title: string; act_label?: string; act_title: string; text: string; text_lettura?: string; intestazione_lettura?: string; commi?: Comma[]; note_aggiornamento?: string; source_url?: string; verified_as_of?: string; aggiornamento_note?: { etichetta: string } | null; refusi_fonte?: { comma: string; stampato: string; lettura: string; nota: string }[] }
export function testoArticolo(articleId: number, signal?: AbortSignal) {
  return ensureJson<{ item: TestoArticolo }>(`${base}/normativa/articoli/${articleId}`, { signal, activity: 'Apertura del testo…' }).then(d => d.item)
}

/** Come lex/ricerca_unica/nomi_atti.normalizza: minuscole senza accenti, punteggiatura → spazio. */
export function normalizza(testo: string) {
  return (testo || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/’/g, "'").toLowerCase().replace(/[^a-z0-9/]+/g, ' ').trim().replace(/\s+/g, ' ')
}

const SUFFISSI = 'octiesdecies|septiesdecies|sexiesdecies|quinquiesdecies|quaterdecies|terdecies|duodecies|undecies|quinquies|quater|sexies|septies|octies|novies|nonies|decies|bis|ter'
const NUMERO = new RegExp(`^(?:art |articolo )?(\\d{1,5})(?: (${SUFFISSI})(?: (\\d{1,3}))?)?$`)

/** Filtro dell'elenco degli articoli (come lex/ricerca_unica/norme.filtra_articoli): numero o parole della rubrica. */
export function filtraArticoli(articoli: VoceArticolo[], filtro: string): VoceArticolo[] {
  const testo = normalizza(filtro)
  if (!testo) return articoli
  const m = NUMERO.exec(testo)
  if (m) {
    const cercato = `${String(Number(m[1]))}${m[2] ? `-${m[2]}${m[3] ? `.${m[3]}` : ''}` : ''}`
    const esatti = articoli.filter(a => a.numero.toLowerCase().replace(/ /g, '-') === cercato)
    if (m[2]) return esatti
    const derivati = articoli.filter(a => !esatti.includes(a) && new RegExp(`^${cercato}[- ]?[a-z]`).test(a.numero.toLowerCase()))
    return [...esatti, ...derivati]
  }
  const vuote = new Set(['art', 'articolo', 'di', 'del', 'della', 'e', 'il', 'la'])
  const parole = testo.split(' ').filter(p => !vuote.has(p))
  return articoli.filter(a => {
    const rubrica = normalizza(a.rubrica)
    const parti = rubrica.split(' ')
    return parole.every(p => parti.some(w => w.startsWith(p)) || rubrica.includes(p))
  })
}

/** Lo stesso atto in biblioteca e in Gazzetta resta una voce fra le norme, con la Gazzetta fra le fonti. */
export function unisciGruppi(gruppi: Partial<Record<TipoFonte, Gruppo>>): Partial<Record<TipoFonte, Gruppo>> {
  const norme = gruppi.norme
  const gazzetta = gruppi.gazzetta
  if (!norme || !gazzetta) return gruppi
  const perChiave = new Map(norme.risultati.filter(r => r.chiave).map(r => [r.chiave, r]))
  const restano: Risultato[] = []
  const risultatiNorme = norme.risultati.map(r => ({ ...r, fonti: [...r.fonti] }))
  const nuove = new Map(risultatiNorme.map(r => [r.chiave, r]))
  for (const r of gazzetta.risultati) {
    const presente = perChiave.has(r.chiave) ? nuove.get(r.chiave) : undefined
    if (!presente) { restano.push(r); continue }
    for (const f of r.fonti) if (!presente.fonti.some(g => g.nome === f.nome)) presente.fonti.push(f)
    presente.dettagli = { ...presente.dettagli, gazzetta: r.estremi }
  }
  return { ...gruppi, norme: { ...norme, risultati: risultatiNorme }, gazzetta: { ...gazzetta, risultati: restano, uniti_alle_norme: gazzetta.risultati.length - restano.length } }
}

export function statoDaIndirizzo(search: string) {
  const p = new URLSearchParams(search)
  const scheda = p.get('scheda') as TipoFonte | 'tutto' | null
  return {
    q: p.get('q') || '',
    scheda: scheda && (scheda === 'tutto' || TIPI.includes(scheda)) ? scheda : 'tutto' as const,
    filtri: { corte: p.get('corte') || '', anno: /^\d{4}$/.test(p.get('anno') || '') ? p.get('anno') || '' : '', ente: p.get('ente') || '' },
  }
}

/** Il brano diviso in parti normali ed evidenziate (le citazioni dell'articolo cercato, «art. 2051 c.c.»). */
export function segmentiEvidenziati(testo: string, evidenzia: unknown): { testo: string; evidenziato: boolean }[] {
  const voci = (Array.isArray(evidenzia) ? evidenzia : []).map(v => String(v || '').trim()).filter(v => v.length > 1)
  if (!testo || !voci.length) return testo ? [{ testo, evidenziato: false }] : []
  const regola = new RegExp(`(${voci.sort((a, b) => b.length - a.length).map(v => v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+')).join('|')})`, 'gi')
  // split con un gruppo di cattura: le parti di posto dispari sono le citazioni trovate.
  return testo.split(regola).map((parte, i) => ({ testo: parte, evidenziato: i % 2 === 1 })).filter(p => p.testo)
}

const ROMANI: [number, string][] = [[10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']]
function romano(n: number) {
  let resto = n, uscita = ''
  for (const [valore, segno] of ROMANI) while (resto >= valore) { uscita += segno; resto -= valore }
  return uscita
}
const TIPI_PROVVEDIMENTO: Record<string, string> = { sentenza: 'sent.', ordinanza: 'ord.', decreto: 'decr.', ordinanza_interlocutoria: 'ord. interl.' }

/** Citazione della sentenza nell'uso forense: «Cass. civ., sez. III, ord. 20/11/2026, n. 29715». */
export function citazioneSentenza(r: Risultato): string {
  const d = r.dettagli || {}
  const m = /n\.\s*(\d+)\/(\d{4})/.exec(r.titolo)
  const numero = m ? m[1].replace(/^0+(?=\d)/, '') : ''
  const tipo = TIPI_PROVVEDIMENTO[String(d.tipo_provvedimento || '').trim().toLowerCase().replace(/\s+/g, '_')] || ''
  const data = r.data || (m ? m[2] : r.anno)
  if (r.corte === 'cassazione') {
    const organo = String(d.organo || '').toLowerCase()
    const ramo = organo.includes('penal') ? 'pen.' : organo.includes('civil') ? 'civ.' : ''
    const sezioneTesto = String(d.sezione || '').trim()
    const sezione = /^\d+$/.test(sezioneTesto) ? `sez. ${romano(Number(sezioneTesto))}` : /^(u|un|unite|su|s\.u\.)/i.test(sezioneTesto) ? 'sez. un.' : sezioneTesto ? `sez. ${sezioneTesto}` : ''
    return [`Cass.${ramo ? ` ${ramo}` : ''}`, sezione, [tipo, data].filter(Boolean).join(' '), numero ? `n. ${numero}` : ''].filter(Boolean).join(', ')
  }
  if (r.corte === 'consulta') return ['Corte cost.', [tipo || 'sent.', data].filter(Boolean).join(' '), numero ? `n. ${numero}` : ''].filter(Boolean).join(', ')
  return [r.titolo, data && !r.titolo.includes(data) ? data : ''].filter(Boolean).join(', ')
}
