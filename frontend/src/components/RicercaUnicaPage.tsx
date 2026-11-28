import { useEffect, useMemo, useRef, useState } from 'react'
import { MessageCircle, Search } from 'lucide-react'
import { Page } from '../ui/Page'
import { Button, ButtonLink } from '../ui/Button'
import { RisultatoVoce } from './ricercaUnica/RisultatoVoce'
import {
  CORTI, ENTI, ESEMPI, ETICHETTE, TIPI, cerca, statoDaIndirizzo, unisciGruppi,
  type Esito, type Filtri, type Gruppo, type TipoFonte,
} from './ricercaUnica/ricercaUnicaDati'
import './RicercaUnicaPage.css'

type Scheda = TipoFonte | 'tutto'
const ALTRI: TipoFonte[] = TIPI.filter(t => t !== 'norme')
const NELLA_SCHEDA_TUTTO = 4

function anniDisponibili() {
  const oggi = new Date().getFullYear()
  return Array.from({ length: oggi - 1989 }, (_, i) => String(oggi - i))
}

/** «Cerca norme, sentenze e prassi»: una casella per tutte le fonti del software, risultati per tipo senza doppioni. */
export function RicercaUnicaPage() {
  const iniziale = useMemo(() => statoDaIndirizzo(window.location.search), [])
  const [testo, setTesto] = useState(iniziale.q)
  const [domanda, setDomanda] = useState(iniziale.q)
  const [scheda, setScheda] = useState<Scheda>(iniziale.scheda)
  const [filtri, setFiltri] = useState<Filtri>(iniziale.filtri)
  const [norme, setNorme] = useState<Esito | null>(null)
  const [altri, setAltri] = useState<Esito | null>(null)
  const [inCorsoNorme, setInCorsoNorme] = useState(false)
  const [inCorsoAltri, setInCorsoAltri] = useState(false)
  const [errore, setErrore] = useState('')
  const casella = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const params = new URLSearchParams()
    if (domanda) params.set('q', domanda)
    if (scheda !== 'tutto') params.set('scheda', scheda)
    for (const [nome, valore] of Object.entries(filtri)) if (valore) params.set(nome, valore)
    window.history.replaceState({}, '', `${window.location.pathname}${params.size ? `?${params}` : ''}`)
  }, [domanda, scheda, filtri])

  // Le norme arrivano subito (un atto o un articolo si trovano in una frazione di secondo); le altre fonti in parallelo.
  useEffect(() => {
    if (!domanda) { setNorme(null); return }
    const controller = new AbortController()
    setInCorsoNorme(true); setErrore('')
    cerca(domanda, ['norme'], filtri, controller.signal).then(setNorme).catch(e => {
      if (!controller.signal.aborted) setErrore(e?.status === 403 ? 'Non hai il permesso per consultare le fonti.' : 'La ricerca non è riuscita. Riprova fra poco.')
    }).finally(() => { if (!controller.signal.aborted) setInCorsoNorme(false) })
    return () => controller.abort()
  }, [domanda]) // eslint-disable-line react-hooks/exhaustive-deps -- i filtri riguardano sentenze, prassi e Gazzetta
  useEffect(() => {
    if (!domanda) { setAltri(null); return }
    const controller = new AbortController()
    setInCorsoAltri(true); setAltri(null)
    cerca(domanda, ALTRI, filtri, controller.signal).then(setAltri).catch(() => {
      if (!controller.signal.aborted) setAltri(null)
    }).finally(() => { if (!controller.signal.aborted) setInCorsoAltri(false) })
    return () => controller.abort()
  }, [domanda, filtri])

  const gruppi = useMemo(() => unisciGruppi({ ...(altri?.gruppi || {}), ...(norme?.gruppi || {}) }), [norme, altri])
  const interpretazione = norme?.interpretazione || altri?.interpretazione || null
  const conteggio = (tipo: TipoFonte) => gruppi[tipo]?.risultati.length ?? 0
  const inAttesa = (tipo: TipoFonte) => (tipo === 'norme' ? inCorsoNorme : inCorsoAltri) && !gruppi[tipo]
  const totale = TIPI.reduce((n, t) => n + conteggio(t), 0)
  // In «Tutto» vengono prima le fonti che la domanda indica («Cassazione prescrizione»: prima le sentenze).
  const suggeriti = (interpretazione?.tipi_suggeriti || []).filter(t => TIPI.includes(t))
  const ordineTipi = [...suggeriti, ...TIPI.filter(t => !suggeriti.includes(t))]

  function avvia(valore: string) {
    const pulito = valore.trim()
    setTesto(pulito)
    setScheda('tutto')
    if (pulito === domanda) { setNorme(null); setAltri(null) }
    setDomanda(pulito)
  }
  function cambiaFiltro(nome: keyof Filtri, valore: string) { setFiltri(f => ({ ...f, [nome]: valore })) }

  const mostraFiltri = Boolean(domanda) && (scheda === 'tutto' || scheda === 'sentenze' || scheda === 'prassi' || scheda === 'gazzetta')
  const schede: Scheda[] = ['tutto', ...TIPI]
  return <Page
    title="Cerca norme, sentenze e prassi"
    subtitle="Una sola casella per codici e leggi, sentenze, prassi, Gazzetta Ufficiale, schede di istituto e modelli d’atto."
    actions={<ButtonLink href="/lex-operativo" tone="neutral"><MessageCircle size={16} aria-hidden="true" />Lex, l’assistente</ButtonLink>}
  >
    <div className="iu-ru-pagina">
      <form className="iu-ru-casella" role="search" onSubmit={e => { e.preventDefault(); avvia(testo) }}>
        <label htmlFor="iu-ru-domanda">Cosa cerchi</label>
        <div className="iu-ru-riga">
          <input id="iu-ru-domanda" ref={casella} type="search" value={testo} onChange={e => setTesto(e.target.value)} autoComplete="off" autoFocus
            placeholder="Nome del codice (codice della strada, c.p.c., TUB), estremi (art. 2051 c.c., d.lgs. 81/2008) o parole" />
          <Button type="submit" disabled={!testo.trim()}><Search size={16} aria-hidden="true" />Cerca</Button>
        </div>
        <div className="iu-ru-esempi" aria-label="Esempi di ricerca">
          <span>Esempi:</span>
          {ESEMPI.map(esempio => <button key={esempio} type="button" onClick={() => avvia(esempio)}>{esempio}</button>)}
        </div>
      </form>

      {errore ? <p role="alert" className="iu-ru-avviso">{errore}</p> : null}
      {interpretazione?.descrizione ? <p className="iu-ru-lettura" role="status"><strong>Ricerca letta come:</strong> {interpretazione.descrizione}</p> : null}

      {domanda ? <>
        <div className="iu-ru-schede" role="tablist" aria-label="Tipo di fonte">
          {schede.map(s => {
            const n = s === 'tutto' ? totale : conteggio(s)
            const attesa = s === 'tutto' ? inCorsoNorme || inCorsoAltri : inAttesa(s)
            return <button key={s} type="button" role="tab" aria-selected={scheda === s} onClick={() => setScheda(s)}>
              {s === 'tutto' ? 'Tutto' : ETICHETTE[s]} <span className="iu-ru-conta">{attesa && !n ? '…' : n}</span>
            </button>
          })}
        </div>
        {mostraFiltri ? <div className="iu-ru-filtri" aria-label="Filtri">
          <label>Anno<select value={filtri.anno} onChange={e => cambiaFiltro('anno', e.target.value)}><option value="">Tutti gli anni</option>{anniDisponibili().map(a => <option key={a}>{a}</option>)}</select></label>
          {scheda !== 'prassi' && scheda !== 'gazzetta' ? <label>Corte<select value={filtri.corte} onChange={e => cambiaFiltro('corte', e.target.value)}>{CORTI.map(c => <option key={c.valore} value={c.valore}>{c.etichetta}</option>)}</select></label> : null}
          {scheda === 'prassi' || scheda === 'tutto' ? <label>Prassi di<select value={filtri.ente} onChange={e => cambiaFiltro('ente', e.target.value)}>{ENTI.map(c => <option key={c.valore} value={c.valore}>{c.etichetta}</option>)}</select></label> : null}
          {filtri.anno || filtri.corte || filtri.ente ? <Button tone="neutral" type="button" onClick={() => setFiltri({ corte: '', anno: '', ente: '' })}>Togli i filtri</Button> : null}
        </div> : null}

        <div className="iu-ru-risultati">
          {(scheda === 'tutto' ? ordineTipi : [scheda]).map(tipo => <GruppoRisultati key={tipo} tipo={tipo} gruppo={gruppi[tipo]} attesa={inAttesa(tipo)} compatto={scheda === 'tutto'}
            onTutti={() => setScheda(tipo)} primoArticoloAperto={tipo === 'norme' && Boolean(interpretazione?.articolo)} />)}
          {scheda === 'tutto' && !inCorsoNorme && !inCorsoAltri && !totale ? <p className="iu-ru-vuoto">Nessun risultato. Prova con il nome del codice o della legge, con gli estremi (art. 2043 c.c.) o con parole diverse.</p> : null}
        </div>
      </> : <section className="iu-ru-guida" aria-label="Come cercare">
        <h2>Come cercare</h2>
        <ul>
          <li><strong>Un codice o una legge</strong>: scrivi il nome o la sigla (codice della strada, c.p.c., TUB, testo unico edilizia). Il primo risultato è l’atto: con «Sfoglia gli articoli» trovi l’articolo per numero o per parola della rubrica.</li>
          <li><strong>Un articolo</strong>: scrivi gli estremi (art. 186 codice della strada, art. 2051 c.c., art. 126 bis cds): si apre il testo vigente.</li>
          <li><strong>Un argomento</strong>: scrivi le parole (cedolare secca, Cassazione prescrizione): trovi norme, sentenze, prassi e Gazzetta nelle schede qui sotto.</li>
        </ul>
      </section>}
    </div>
  </Page>
}

function GruppoRisultati({ tipo, gruppo, attesa, compatto, onTutti, primoArticoloAperto }: { tipo: TipoFonte; gruppo?: Gruppo; attesa: boolean; compatto: boolean; onTutti: () => void; primoArticoloAperto: boolean }) {
  const risultati = gruppo?.risultati || []
  if (compatto && !attesa && !risultati.length && !gruppo?.avvisi.length) return null
  const mostrati = compatto ? risultati.slice(0, NELLA_SCHEDA_TUTTO) : risultati
  return <section className="iu-ru-gruppo" aria-label={ETICHETTE[tipo]} aria-busy={attesa}>
    <header>
      <h2>{ETICHETTE[tipo]}</h2>
      {gruppo && gruppo.totale > risultati.length ? <span className="iu-ru-piccolo">i primi {risultati.length} di {gruppo.totale >= 1000 ? 'oltre 1.000' : gruppo.totale.toLocaleString('it-IT')}</span> : null}
    </header>
    {attesa ? <p role="status" className="iu-ru-attesa">Ricerca in {ETICHETTE[tipo].toLowerCase()}…</p> : null}
    {gruppo?.avvisi.map(a => <p key={a} className="iu-ru-avviso">{a}</p>)}
    {!attesa && gruppo && !risultati.length && !gruppo.avvisi.length ? <p className="iu-ru-piccolo">Nessun risultato in questa fonte.</p> : null}
    {gruppo?.uniti_alle_norme ? <p className="iu-ru-piccolo">{gruppo.uniti_alle_norme === 1 ? 'Un atto della Gazzetta è già fra le norme' : `${gruppo.uniti_alle_norme} atti della Gazzetta sono già fra le norme`}: compare una volta sola, con la Gazzetta fra le fonti.</p> : null}
    <div className="iu-ru-voci">{mostrati.map((r, i) => <RisultatoVoce key={r.chiave || `${tipo}-${i}`} risultato={r} apriTesto={primoArticoloAperto && i === 0 && r.dettagli?.genere === 'articolo'} />)}</div>
    <div className="iu-ru-azioni">
      {compatto && risultati.length > NELLA_SCHEDA_TUTTO ? <Button tone="neutral" type="button" onClick={onTutti}>Mostra tutti i risultati in {ETICHETTE[tipo]} ({risultati.length})</Button> : null}
      {!compatto && gruppo?.archivio.link ? <ButtonLink href={gruppo.archivio.link} tone="neutral">{gruppo.archivio.etichetta}</ButtonLink> : null}
    </div>
  </section>
}
