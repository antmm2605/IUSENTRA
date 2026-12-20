// Registro delle letture del fascicolo: tipi del payload di
// /api/v1/ui/fascicoli/<id>/letture e trasformazioni pure per il pannello.
// Nessun accesso alla rete e nessun DOM: si prova con node --test.

import type { TonoLettura } from './letturaFascicolo'

export type StatoLetturaOggetto = 'letto' | 'da_leggere' | 'da_rileggere' | 'regole_aggiornate' | 'errore' | 'in_corso' | 'non_leggibile'

export interface LettoreStato {
  lettore: string
  etichetta: string
  versione: string
  letti: number
  da_leggere: number
  errori: number
  ultima_lettura: string
  ultima_lettura_it: string
  completa: boolean
}

export interface OggettoLettura {
  tipo: 'documento' | 'pec' | 'allegato_pec'
  oggetto_id: string
  nome: string
  etichetta: string
  sha256: string
  impronta: string
  data_oggetto: string
  letture: Record<string, StatoLetturaOggetto>
}

export interface AnomaliaLettura {
  id: string
  tipo: string
  oggetto_id: string
  oggetto: string
  lettore: string
  lettore_etichetta: string
  campo: string
  valore_letto: string
  valore_proposto: string
  contesto: string
  motivo: string
  codice: string
  gravita: 'alta' | 'media' | 'bassa'
  stato: string
  creata_il_it: string
}

export interface NovitaLetture {
  prima_vista: boolean
  visto_il: string
  visto_il_it: string
  nuovi: OggettoLettura[]
  cambiati: OggettoLettura[]
  rimossi: { tipo: string; oggetto_id: string }[]
}

export interface FattoDaConfermare {
  id: string
  campo: string
  etichetta: string
  valore: string
  valore_letto: string
  oggetto_id: string
  tipo: string
  contesto: string
  prove: { codice: string; esito: string; dettaglio: string }[]
}


export interface DecorrenzaNotifica {
  id: string
  revisione: string
  stato: 'da_qualificare' | 'qualificata'
  data: string
  data_it: string
  istante_it: string
  atto_id: string
  atto: string
  atto_url: string
  destinatario_pec: string
  destinatario_codice_fiscale: string
  message_id: string
  fonte: string
  fonte_url: string
  motivo: string
}

export interface QualificazioniDecorrenza {
  fascicolo_id: string
  items: DecorrenzaNotifica[]
  puo_decidere: boolean
}

export interface ArchivioLetture {
  decorrenze_notifica?: QualificazioniDecorrenza
  totale: number
  per_verifica: Record<'verificata' | 'plausibile' | 'respinta' | 'corretta' | 'ignorata', number>
  udienze: number
  termini: number
  notifiche: number
  prove_notifica: number
  ruoli: number
  eventi: number
  per_motore: { documenti: number; pec: number }
  da_confermare: FattoDaConfermare[]
  lettura_automatica: { stato_coda?: 'idle' | 'pending' | 'running' | 'failed'; tentativi?: number; errore_evento?: string; codice_errore_evento?: string; prossimo_tentativo?: string; prossimo_tentativo_it?: string; in_corso: boolean; errori?: number; da_leggere: number; completa: boolean; ultima_lettura: string; ultima_lettura_it: string; in_attesa?: OggettoInAttesa[]; documenti?: { letti?: number; da_leggere?: number; errori?: number } }
  collaudo_lettore: { eseguito: boolean; superato?: boolean; corretti?: number; totali?: number; eseguito_il_it?: string; casi_falliti?: string[] }
}

// Un oggetto del fascicolo che i motori devono ancora leggere, con il perché.
export interface OggettoInAttesa {
  tipo: string
  oggetto_id: string
  nome: string
  motore: string
  motivo: string
}

export interface LettureFascicolo {
  impronta: string
  oggetti: number
  tutto_letto: boolean
  degradato?: { passo: string; motivo: string }[]
  integritaDocumenti?: import('./DocumentiDifettosiSection').IntegritaDocumenti | null
  lettori: LettoreStato[]
  per_oggetto: OggettoLettura[]
  novita: NovitaLetture
  anomalie: AnomaliaLettura[]
  anomalie_aperte: number
  archivio?: ArchivioLetture
  sintesi?: SintesiRegistro | null
}

// La riga di sintesi del registro delle letture: identità del fascicolo e stato di ogni lettore.
export interface SintesiRegistroLettore {
  etichetta: string
  versione: string
  letti: number
  da_leggere: number
  errori: number
  ultima_lettura: string
  completa: boolean
}

export interface SintesiRegistro {
  fascicolo_id: string
  cliente: string
  tipo_pratica: string
  ufficio: string
  numero_rg: string
  anno_rg: string
  stato: string
  data_apertura: string
  data_definizione: string
  data_archiviazione: string
  prossima_udienza: string
  documenti_presenti: number
  pec_collegate: number
  eml_archiviati?: number
  allegati_pec: number
  da_leggere: number
  aggiornato_il: string
  lettori: Record<string, SintesiRegistroLettore>
}

const STATI_FASCICOLO: Record<string, string> = { APERTO: 'Aperto', IN_CORSO: 'In corso', SOSPESO: 'Sospeso', DEFINITO: 'Definito', ARCHIVIATO: 'Archiviato' }

export function etichettaStatoFascicolo(stato: string): string {
  return STATI_FASCICOLO[String(stato || '').toUpperCase()] || String(stato || '').replace(/_/g, ' ').toLowerCase()
}

// I lettori della sintesi in ordine: prima chi ha ancora da leggere o errori, poi gli altri per nome.
export function lettoriSintesi(sintesi: SintesiRegistro): Array<SintesiRegistroLettore & { id: string }> {
  return Object.entries(sintesi.lettori || {})
    .map(([id, voce]) => ({ id, ...voce }))
    .filter((voce) => voce.letti || voce.da_leggere || voce.errori)
    .sort((a, b) => (Number(b.da_leggere > 0 || b.errori > 0) - Number(a.da_leggere > 0 || a.errori > 0)) || a.etichetta.localeCompare(b.etichetta, 'it'))
}

// Il sommario della riga di sintesi: le letture in attesa sono somme per motore, non documenti. Scritto
// «132 da leggere» accanto a «Tutto letto e collaudato» (archivio) sembrava una contraddizione (collaudo 03/11/2026).
export function riepilogoAttesaSintesi(sintesi: SintesiRegistro): string {
  if (!sintesi.da_leggere) return Object.values(sintesi.lettori || {}).some((voce) => voce.errori > 0) ? 'nessuna lettura in attesa · esiti da verificare' : 'nessuna lettura in attesa'
  const motori = Object.values(sintesi.lettori || {}).filter((voce) => voce.da_leggere > 0).length
  if (!motori) return `${sintesi.da_leggere} letture in attesa`
  return `${sintesi.da_leggere} letture in attesa in ${motori} ${motori === 1 ? 'motore' : 'motori'}`
}

export interface EsitoAggiornamentoLetture {
  messaggio: string
  restano: number
  ocr_accodati: number
  da_leggere_prima: number
}

const CAMPI: Record<string, string> = { udienza: 'data di udienza', termine: 'termine', data: 'data', scadenza: 'scadenza', deposito: 'data di deposito', notifica: 'data di notifica' }
const LETTORI_ARCHIVIO = new Set(['motore_documenti', 'motore_pec'])

export function etichettaCampo(campo: string): string {
  return CAMPI[campo] || campo.replace(/_/g, ' ')
}

export function tonoGravita(gravita: AnomaliaLettura['gravita']): TonoLettura {
  if (gravita === 'alta') return 'danger'
  if (gravita === 'media') return 'warning'
  return 'info'
}

type LetturaAutomatica = ArchivioLetture['lettura_automatica']

// «n di m documenti letti» dal motore documenti: lo stato reale di una lettura fatta a più riprese.
export function avanzamentoDocumenti(automatica: LetturaAutomatica | undefined): string {
  const documenti = automatica?.documenti
  if (!documenti) return ''
  const letti = documenti.letti || 0
  const totale = letti + (documenti.da_leggere || 0) + (documenti.errori || 0)
  return totale ? `${letti} di ${totale} document${totale === 1 ? 'o' : 'i'} lett${letti === 1 ? 'o' : 'i'}` : ''
}

function letturaAPiuRiprese(automatica: LetturaAutomatica | undefined): boolean {
  const documenti = automatica?.documenti
  return Boolean(documenti && (documenti.letti || 0) > 0 && (documenti.da_leggere || 0) > 0)
}

// Il riassunto in una riga: «tutto letto», oppure quanti oggetti aspettano quali lettori.
export function riassuntoLetture(letture: LettureFascicolo): { testo: string; tono: TonoLettura } {
  const automatica = letture.archivio?.lettura_automatica
  if (automatica?.stato_coda === 'failed') return { testo: `Lettura sospesa${avanzamentoDocumenti(automatica) ? `: ${avanzamentoDocumenti(automatica)}` : ''}. Riprende da sola nella notte; i risultati già salvati sono conservati.`, tono: 'warning' }
  if (automatica?.stato_coda === 'pending' && automatica.prossimo_tentativo_it) return { testo: `Nuovo tentativo programmato per ${automatica.prossimo_tentativo_it}.`, tono: 'warning' }
  if ((automatica?.stato_coda === 'pending' || automatica?.stato_coda === 'running') && letturaAPiuRiprese(automatica)) return { testo: `Lettura in corso a più riprese: ${avanzamentoDocumenti(automatica)}.`, tono: 'info' }
  if (letture.degradato?.length) return { testo: 'Verifica delle letture incompleta. Consulta le cause; i risultati già salvati sono conservati.', tono: 'warning' }
  if (!letture.oggetti) return { testo: 'Nessun documento o PEC da leggere.', tono: 'neutral' }
  const erroriArchivio = automatica?.errori || 0
  if (erroriArchivio) {
    return { testo: `Lettura incompleta: ${erroriArchivio} esiti non leggibili. Consulta le cause; i tentativi conclusi non vengono riavviati automaticamente.`, tono: 'danger' }
  }
  if (automatica?.completa) {
    return { testo: `Tutto letto e collaudato: ${letture.oggetti} tra documenti e PEC. Si rilegge solo ciò che cambia.`, tono: 'success' }
  }
  if (automatica?.in_corso) {
    if (!automatica.da_leggere) return { testo: 'Lettura automatica in corso: aggiornamento degli indici e delle verifiche del fascicolo.', tono: 'info' }
    return { testo: `Lettura automatica in corso: ${automatica.da_leggere || 0} oggett${automatica.da_leggere === 1 ? 'o' : 'i'} in lavorazione.`, tono: 'info' }
  }
  if (automatica?.da_leggere) {
    return { testo: `Da leggere nell'archivio: ${automatica.da_leggere} oggett${automatica.da_leggere === 1 ? 'o' : 'i'}.`, tono: 'warning' }
  }
  const inAttesa = letture.lettori.filter((voce) => voce.da_leggere > 0 || voce.errori > 0)
  if (!inAttesa.length) return { testo: `Tutto letto: ${letture.oggetti} tra documenti e PEC, nessuna rilettura necessaria.`, tono: 'success' }
  const errori = inAttesa.reduce((totale, voce) => totale + voce.errori, 0)
  const pezzi = inAttesa.map((voce) => `${voce.da_leggere + voce.errori} per ${voce.etichetta.toLowerCase()}`)
  return { testo: `Da leggere: ${pezzi.join(', ')}${errori ? ` · ${errori} non leggibili` : ''}.`, tono: errori ? 'danger' : 'warning' }
}

// Le novità rispetto all'ultimo inventario consultato da questo utente.
export function fraseNovita(novita: NovitaLetture): string {
  if (novita.prima_vista) return ''
  const pezzi: string[] = []
  const conta = (voci: OggettoLettura[], singolare: string, plurale: string) => {
    if (!voci.length) return
    const documenti = voci.filter((voce) => voce.tipo === 'documento').length
    const pec = voci.length - documenti
    const parti: string[] = []
    if (documenti) parti.push(`${documenti} document${documenti === 1 ? 'o' : 'i'}`)
    if (pec) parti.push(`${pec} PEC`)
    pezzi.push(`${voci.length === 1 ? singolare : plurale} ${parti.join(' e ')}`)
  }
  conta(novita.nuovi, 'nuovo', 'nuovi')
  conta(novita.cambiati, 'cambiato', 'cambiati')
  if (novita.rimossi.length) pezzi.push(`${novita.rimossi.length} rimoss${novita.rimossi.length === 1 ? 'o' : 'i'}`)
  if (!pezzi.length) return `Nessuna novità dall’ultimo inventario consultato${novita.visto_il_it ? ` (${novita.visto_il_it})` : ''}.`
  return `Dall’ultimo inventario consultato${novita.visto_il_it ? ` (${novita.visto_il_it})` : ''}: ${pezzi.join(' · ')}.`
}

// Gli oggetti che aspettano almeno un lettore, con l'elenco dei lettori mancanti.
export function oggettiInAttesa(letture: LettureFascicolo): { oggetto: OggettoLettura; lettori: string[] }[] {
  if (letture.archivio?.lettura_automatica?.completa) return []
  const etichette = new Map(letture.lettori.map((voce) => [voce.lettore, voce.etichetta]))
  return letture.per_oggetto
    .map((oggetto) => ({
      oggetto,
      lettori: Object.entries(oggetto.letture)
        .filter(([, stato]) => stato !== 'letto' && stato !== 'non_leggibile')
        .map(([lettore]) => etichette.get(lettore) || lettore),
    }))
    .filter((voce) => voce.lettori.length)
}

export function lettoriDaMostrare(letture: LettureFascicolo): LettoreStato[] {
  if (!letture.archivio?.lettura_automatica?.completa) return letture.lettori
  const archivio = letture.lettori.filter((voce) => LETTORI_ARCHIVIO.has(voce.lettore))
  return archivio.length ? archivio : letture.lettori.filter((voce) => !voce.da_leggere || voce.letti)
}

export function anomalieOrdinate(anomalie: AnomaliaLettura[]): AnomaliaLettura[] {
  const peso = { alta: 0, media: 1, bassa: 2 }
  return [...anomalie].sort((a, b) => peso[a.gravita] - peso[b.gravita] || a.oggetto.localeCompare(b.oggetto))
}


// L'archivio in una riga: quanti dati i motori hanno letto e verificato, quanti aspettano conferma.
export function riassuntoArchivio(archivio: ArchivioLetture | undefined): { testo: string; tono: TonoLettura } {
  if (!archivio || !archivio.totale) {
    if (archivio?.lettura_automatica?.in_corso) return { testo: 'Lettura automatica in corso: i motori stanno leggendo documenti e PEC.', tono: 'info' }
    if (archivio?.lettura_automatica?.da_leggere) return { testo: `Lettura automatica in attesa: ${archivio.lettura_automatica.da_leggere} oggetti da leggere.`, tono: 'warning' }
    return { testo: 'Nessun dato letto: i motori non hanno ancora trovato date, ruoli o prove di notifica.', tono: 'neutral' }
  }
  const verificati = archivio.per_verifica.verificata + archivio.per_verifica.corretta
  const pezzi: string[] = []
  if (archivio.udienze) pezzi.push(`${archivio.udienze} udienz${archivio.udienze === 1 ? 'a' : 'e'}`)
  if (archivio.termini) pezzi.push(`${archivio.termini} termin${archivio.termini === 1 ? 'e' : 'i'}`)
  if (archivio.prove_notifica) pezzi.push(`${archivio.prove_notifica} prov${archivio.prove_notifica === 1 ? 'a' : 'e'} di notifica`)
  if (archivio.ruoli) pezzi.push(`${archivio.ruoli} numer${archivio.ruoli === 1 ? 'o' : 'i'} di ruolo`)
  const dettaglio = pezzi.length ? ` (${pezzi.join(', ')})` : ''
  const daConfermare = archivio.da_confermare.length
  const esito = `${verificati} ${verificati === 1 ? 'dato verificato' : 'dati verificati'} dal software${dettaglio}`
  if (daConfermare) return { testo: `${esito} · ${daConfermare} da confermare.`, tono: 'warning' }
  return { testo: `${esito}, nessuno da confermare.`, tono: verificati ? 'success' : 'neutral' }
}

export function fraseCollaudo(collaudo: ArchivioLetture['collaudo_lettore'] | undefined): { testo: string; tono: TonoLettura } {
  if (!collaudo || !collaudo.eseguito) return { testo: 'Collaudo del lettore non ancora eseguito: gira ogni notte con l\'OCR reale su pagine di prova.', tono: 'neutral' }
  const quando = collaudo.eseguito_il_it ? ` il ${collaudo.eseguito_il_it}` : ''
  if (collaudo.superato) return { testo: `Collaudo del lettore superato${quando}: ${collaudo.corretti}/${collaudo.totali} pagine di prova lette correttamente.`, tono: 'success' }
  const falliti = collaudo.casi_falliti?.length ? ` Non superato: ${collaudo.casi_falliti.join('; ')}.` : ''
  return { testo: `Collaudo del lettore NON superato${quando}: ${collaudo.corretti}/${collaudo.totali} pagine corrette.${falliti} Le date lette dall'OCR vanno controllate.`, tono: 'danger' }
}

export function fraseLetturaAutomatica(stato: ArchivioLetture['lettura_automatica'] | undefined): string {
  if (!stato) return ''
  if (stato.stato_coda === 'failed') {
    // L'avvocato non deve risolvere nulla: il software riprende da solo e legge solo ciò che manca.
    const avanzamento = avanzamentoDocumenti(stato)
    const motivo = (stato.errore_evento || '').replace(/[.!\s]+$/, '')
    return `Lettura sospesa${avanzamento ? ` con ${avanzamento}` : ''}. Il software la riprende da solo nella fascia notturna, leggendo solo ciò che manca; puoi anche usare «Riprova lettura». I risultati già salvati sono conservati.${motivo ? ` Ultimo motivo registrato: ${motivo}.` : ''}`
  }
  if (stato.stato_coda === 'pending' && stato.prossimo_tentativo_it) return `Ultimo tentativo non riuscito: ${stato.errore_evento || 'elaborazione non completata'}. Nuovo tentativo automatico alle ${stato.prossimo_tentativo_it}.`
  if ((stato.stato_coda === 'pending' || stato.stato_coda === 'running') && letturaAPiuRiprese(stato)) return `Lettura in corso a più riprese: ${avanzamentoDocumenti(stato)}. Ogni ripresa legge solo i documenti mancanti.`
  if (stato.errori) return `Lettura incompleta: ${stato.errori} esiti non leggibili. Consulta le cause registrate.`
  if (stato.in_corso) return 'Lettura automatica in corso.'
  if (stato.da_leggere) {
    // Quale oggetto manca, non solo quanti: «1 oggetto da leggere» non dice all'avvocato che cosa fare.
    const attesa = (stato.in_attesa ?? []).slice(0, 3).map((voce) => `«${voce.nome}» (${voce.motivo})`).join(', ')
    const quali = attesa ? `: ${attesa}${(stato.in_attesa ?? []).length > 3 ? ` e altri ${(stato.in_attesa ?? []).length - 3}` : ''}` : ''
    return `Lettura automatica: ${stato.da_leggere} oggett${stato.da_leggere === 1 ? 'o' : 'i'} ancora da leggere${quali} (il prossimo giro parte da solo).`
  }
  return stato.ultima_lettura_it ? `Tutto letto e collaudato; ultima lettura automatica ${stato.ultima_lettura_it}. Si rilegge solo ciò che cambia.` : 'Tutto letto: si rilegge solo ciò che cambia.'
}
