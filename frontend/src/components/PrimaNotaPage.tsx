import { beginActivity } from '../ui/activity'
import { useBusyActivity } from '../ui/useBusyActivity'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ArrowDownCircle, ArrowUpCircle, Banknote, CheckCircle2, AlertCircle, FileDown, Landmark, Link2, Plus, RefreshCw, RotateCcw, Scale, Sparkles, Upload } from 'lucide-react'
import { FloatingLex } from './FloatingLex'
import { getPrimaNotaPage, type PrimaNotaData, type PrimaNotaMovimento, type RiconciliazioneProposta } from '../primaNotaData'
import { RiepilogoAnnuale } from './prima-nota/RiepilogoAnnuale'
import { formatDateInputIt, formatDateIt, formatEuroIt } from '../formatting'
import { useOperationalRefresh } from '../hooks/useOperationalRefresh'
import { loadPendingCommand, savePendingCommand, clearPendingCommand, type PendingPrimaNotaCommand } from '../primaNotaCommand'
import './PrimaNotaPage.css'
import { LoadingState } from '../ui/LoadingState'
import { CampoData } from '../ui/CampoData'
import { rispostaRiconciliazioneLex } from '../primaNotaRiconciliazioneLex'

const InvoiceReceiptsPanel = lazy(() => import('./InvoiceReceiptsPanel'))

function csrfToken(): string {
  return document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content || ''
}

async function postJson(href: string, body: Record<string, unknown>): Promise<{ ok: boolean; message: string; status: number; movementId?: string }> {
  try {
    const response = await fetch(href, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() },
      body: JSON.stringify(body),
    })
    const payload = await response.json().catch(() => ({})) as { ok?: boolean; message?: string; movimentoId?: string }
    const ok = response.ok && payload.ok === true
    return { ok, status: response.status, movementId: payload.movimentoId, message: payload.message || (ok ? 'Operazione completata.' : 'Esito non confermato. Verifica il salvataggio prima di riprovare.') }
  } catch {
    return { ok: false, status: 0, message: 'Connessione interrotta: verifica il salvataggio per recuperare l’esito senza duplicarlo.' }
  }
}

function manualMovementDraft(options: PrimaNotaData['options']) {
  const marker = '#nuovo-movimento?'
  if (!window.location.hash.startsWith(marker)) return null
  const params = new URLSearchParams(window.location.hash.slice(marker.length))
  const tipo = params.get('tipo')
  const data = params.get('data') ?? ''
  const importo = params.get('importo') ?? ''
  if (tipo !== 'INCASSO' && tipo !== 'PAGAMENTO') return null
  if (!/^\d{4}-\d{2}-\d{2}$/.test(data) || !/^\d{1,10}(?:,\d{1,2})?$/.test(importo) || Number(importo.replace(',', '.')) <= 0) return null
  const categorie = tipo === 'INCASSO' ? options.categorieIncasso : options.categoriePagamento
  const categoria = params.get('categoria') ?? categorie[0]?.value
  const metodo = params.get('metodo') ?? 'banca'
  if (!categoria || !categorie.some(c => c.value === categoria) || !options.metodi.some(m => m.value === metodo)) return null
  return {
    data, tipo, importo, categoria, metodo,
    controparte: (params.get('controparte') ?? '').slice(0, 250),
    causale: (params.get('causale') ?? '').slice(0, 250),
    documento: (params.get('documento') ?? '').slice(0, 250),
  }
}

function NewMovementForm({ data, onDone, onMessage }:{data:PrimaNotaData; onDone:()=>void; onMessage:(text:string, ok?:boolean)=>void}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione in corso…')
  const [form, setForm] = useState(() => ({ data: formatDateInputIt(new Date()), tipo: 'INCASSO', importo: '', categoria: 'onorari', controparte: '', causale: '', metodo: 'banca', documento: '' }))
  const pending = useRef<PendingPrimaNotaCommand | null>(null)
  const submitting = useRef(false)
  const loadedScope = useRef('')
  const [uncertain, setUncertain] = useState(false)
  const [recoveryError, setRecoveryError] = useState('')
  useEffect(() => {
    const scope = data.writeProtocol?.scope
    if (!data.writeProtocol?.persistentCommands || !scope || loadedScope.current === scope) return
    loadedScope.current = scope
    try {
      const command = loadPendingCommand(sessionStorage, scope)
      if (command) {
        pending.current = command
        setForm(command.body as typeof form)
        setOpen(true); setUncertain(true)
      }
    } catch { setRecoveryError('Impossibile recuperare il comando pendente. La registrazione è sospesa per evitare doppioni.') }
  }, [data.writeProtocol?.scope, data.writeProtocol?.persistentCommands])
  useEffect(() => {
    const applyDraft = () => {
      if (pending.current || submitting.current || recoveryError) return
      const draft = manualMovementDraft(data.options)
      if (!draft) return
      setForm(draft)
      setOpen(true)
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
    }
    applyDraft()
    window.addEventListener('hashchange', applyDraft)
    return () => window.removeEventListener('hashchange', applyDraft)
  }, [data.options, recoveryError])
  const retryRecovery = () => {
    const scope = data.writeProtocol?.scope
    if (!scope) return
    try {
      const stored = loadPendingCommand(sessionStorage,scope)
      if (stored) { pending.current = stored; setForm(stored.body as typeof form); setUncertain(true) }
      else if (pending.current) savePendingCommand(sessionStorage,pending.current)
      setRecoveryError('')
    } catch { setRecoveryError('Recupero non riuscito. La bozza resta conservata: riprova quando l’archivio del browser è disponibile.') }
  }
  const update = (key: string, value: string) => setForm((prev) => {
    const next = { ...prev, [key]: value }
    if (key === 'tipo') next.categoria = value === 'INCASSO' ? 'onorari' : 'anticipazioni_clienti'
    return next
  })
  const categorie = form.tipo === 'INCASSO' ? data.options.categorieIncasso : data.options.categoriePagamento
  const submit = async () => {
    if (submitting.current || recoveryError) return
    submitting.current = true; setBusy(true)
    let body: Record<string, unknown> = { ...form, importo: form.importo.replace(',', '.') }
    const protocol = data.writeProtocol
    try {
      if (protocol?.persistentCommands) {
        if (!protocol.scope || protocol.revision === null) throw new Error('Contesto del comando incompleto.')
        if (!pending.current) {
          const command = {scope: protocol.scope, commandKey: crypto.randomUUID(), expectedRevision: protocol.revision,
            body: body as Record<string,string>}
          savePendingCommand(sessionStorage, command)
          pending.current = command
        }
        if (pending.current.scope !== protocol.scope) throw new Error('Comando appartenente a un altro contesto.')
        body = {...pending.current.body, commandKey: pending.current.commandKey, expectedRevision: pending.current.expectedRevision}
        setUncertain(true)
      }
      const result = await postJson(data.actions.registra, body)
      const confirmed = result.ok && (!protocol?.persistentCommands || Boolean(result.movementId))
      const rejected = !result.ok && [400, 401, 403, 409, 428].includes(result.status)
      if (confirmed || rejected) {
        if (pending.current) clearPendingCommand(sessionStorage, pending.current.scope)
        pending.current = null; setUncertain(false)
      }
      onMessage(confirmed ? result.message : result.ok ? 'Risposta incompleta: verifica il salvataggio prima di procedere.' : result.message, confirmed)
      if (confirmed) {
        setOpen(false); setForm(prev => ({...prev, importo: '', controparte: '', causale: '', documento: ''})); onDone()
      } else if (result.status === 409 || result.status === 428) onDone()
    } catch {
      setRecoveryError('Impossibile conservare o recuperare il comando. La bozza resta aperta; la registrazione è sospesa per evitare doppioni.')
    } finally { submitting.current = false; setBusy(false) }
  }

  if (!open) {
    return <button type="button" className="iu-pn-new-toggle" onClick={() => setOpen(true)}><Plus size={16}/> Nuovo movimento</button>
  }
  return (
    <>
    <fieldset className="iu-pn-form" disabled={busy || uncertain || Boolean(recoveryError)} aria-label="Nuovo movimento di prima nota">
      <label><span>Data</span><CampoData value={form.data} onChange={(valore) => update('data', valore)}/></label>
      <label><span>Tipo</span>
        <select value={form.tipo} onChange={(e) => update('tipo', e.target.value)}>
          <option value="INCASSO">Incasso</option>
          <option value="PAGAMENTO">Pagamento</option>
        </select>
      </label>
      <label><span>Importo (€)</span><input inputMode="decimal" value={form.importo} onChange={(e) => update('importo', e.target.value)} placeholder="0,00"/></label>
      <label><span>Categoria</span>
        <select value={form.categoria} onChange={(e) => update('categoria', e.target.value)}>
          {categorie.map((c) => <option value={c.value} key={c.value}>{c.label}</option>)}
        </select>
      </label>
      <label><span>Controparte</span><input value={form.controparte} onChange={(e) => update('controparte', e.target.value)} placeholder="Cliente, fornitore, erario..."/></label>
      <label><span>Metodo</span>
        <select value={form.metodo} onChange={(e) => update('metodo', e.target.value)}>
          {data.options.metodi.map((m) => <option value={m.value} key={m.value}>{m.label}</option>)}
        </select>
      </label>
      <label className="iu-pn-form__full"><span>Causale</span><input value={form.causale} onChange={(e) => update('causale', e.target.value)} placeholder="Es. Saldo parcella 12/2026"/></label>
      <label><span>Documento</span><input value={form.documento} onChange={(e) => update('documento', e.target.value)} placeholder="N. fattura/ricevuta"/></label>
    </fieldset>
    {!busy && (uncertain || recoveryError) ? <p className="iu-pn-command-status" role="status">{recoveryError || 'Salvataggio da verificare. La bozza è conservata: recupera l’esito prima di modificarla.'}</p> : null}
    <div className="iu-pn-form__actions">
      {recoveryError ? <button type="button" onClick={retryRecovery} disabled={busy}><RefreshCw size={15}/> Riprova recupero</button> : null}
      <button type="button" onClick={submit} disabled={busy || Boolean(recoveryError) || !form.importo.trim()}><Banknote size={15}/> {busy ? 'Operazione in corso…' : uncertain ? 'Verifica salvataggio' : 'Registra'}</button>
      <button type="button" className="iu-pn-form__cancel" disabled={busy || uncertain || Boolean(recoveryError)} onClick={() => setOpen(false)}>Annulla</button>
    </div>
    </>
  )
}

function BankReconciliation({ data, onDone, onMessage }:{data:PrimaNotaData; onDone:()=>void; onMessage:(text:string, ok?:boolean)=>void}) {
  const [proposte, setProposte] = useState<RiconciliazioneProposta[]>([])
  const [conteggi, setConteggi] = useState('')
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione in corso…')
  const [scelte, setScelte] = useState<Record<string, string>>({})
  useEffect(() => {
    if (!conteggi || busy) return
    const rispondi = (domanda: string) => rispostaRiconciliazioneLex(domanda, proposte)
    window.iusentraLexRiconciliazione = rispondi
    return () => {
      if (window.iusentraLexRiconciliazione === rispondi) delete window.iusentraLexRiconciliazione
    }
  }, [proposte, conteggi, busy])
  useEffect(() => {
    if (window.location.hash === '#riconciliazione-bancaria') {
      document.getElementById('riconciliazione-bancaria')?.scrollIntoView()
    }
  }, [])
  const analizza = async (file: File) => {
    setBusy(true); setProposte([]); setConteggi(''); setScelte({})
    try {
      const form = new FormData()
      form.append('estratto', file)
      const response = await fetch(data.actions.analizzaEstratto, {
        method: 'POST', credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() },
        body: form,
      })
      const payload = await response.json().catch(() => ({})) as { ok?:boolean; message?:string; proposte?:RiconciliazioneProposta[]; avvisi?:string[]; conteggi?:{abbinamenti:number;ambigui:number;nuovi:number} }
      if (!payload.ok) { onMessage(payload.message || 'Analisi non riuscita.', false); return }
      setProposte(Array.isArray(payload.proposte) ? payload.proposte : [])
      const c = payload.conteggi
      setConteggi(c ? `${c.abbinamenti} abbinamenti proposti · ${c.ambigui} da scegliere · ${c.nuovi} nuovi movimenti` : '')
      if (payload.avvisi?.length) onMessage(`Analisi completata con ${payload.avvisi.length} righe saltate.`)
    } catch { onMessage('Analisi non riuscita.', false) } finally { setBusy(false) }
  }
  const conferma = async (proposta: RiconciliazioneProposta, movimentoId: string) => {
    setBusy(true)
    // Importo e verso della riga viaggiano insieme all'abbinamento: il server
    // li riverifica contro il movimento (il client non e' fidato).
    const result = await postJson(data.actions.confermaRiconciliazione, {
      movimentoId,
      rigaId: proposta.riga.id,
      importoRiga: proposta.riga.importo,
      versoRiga: proposta.riga.verso,
    })
    onMessage(result.message, result.ok)
    setBusy(false)
    if (result.ok) { setProposte((prev) => prev.filter((p) => p.riga.id !== proposta.riga.id)); onDone() }
  }
  const registraNuovo = async (proposta: RiconciliazioneProposta) => {
    setBusy(true)
    const result = await postJson('/prima-nota/riconciliazione/registra-da-riga', {
      rigaId: proposta.riga.id,
      data: proposta.riga.data,
      verso: proposta.riga.verso,
      importo: Math.abs(proposta.riga.importo),
      descrizione: proposta.riga.descrizione,
    })
    onMessage(result.message, result.ok)
    setBusy(false)
    if (result.ok) { setProposte((prev) => prev.filter((p) => p.riga.id !== proposta.riga.id)); onDone() }
  }
  return (
    <section id="riconciliazione-bancaria" className="iu-pn-recon" aria-label="Riconciliazione bancaria">
      <header>
        <span><Landmark size={16}/> Riconciliazione bancaria</span>
        <small>Carica l'estratto conto CSV: il sistema propone gli abbinamenti, confermi tu movimento per movimento. {data.nonRiconciliati ? `${data.nonRiconciliati} movimenti non ancora riconciliati.` : ''}</small>
      </header>
      <label className="iu-pn-recon__upload">
        <Upload size={15}/> {busy ? 'Analisi in corso...' : "Carica estratto conto (CSV)"}
        <input type="file" accept=".csv,.txt" hidden disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; if (file) analizza(file); e.target.value = '' }}/>
      </label>
      {conteggi ? <p className="iu-pn-recon__counts">Analisi del file: {conteggi}. Proposte ancora da gestire: {proposte.filter((p) => p.tipo !== 'gia_riconciliato').length}.</p> : null}
      {proposte.length ? (
        <ul className="iu-pn-recon__list">
          {proposte.map((proposta) => (
            <li id={'riga-bancaria-' + proposta.riga.id} key={proposta.riga.id} className={`iu-pn-recon__item iu-pn-recon__item--${proposta.tipo}`}>
              <div className="iu-pn-recon__row">
                <strong>{formatDateIt(proposta.riga.data)} · {formatEuroIt(proposta.riga.importo)}</strong>
                <span>{proposta.riga.descrizione || '(senza descrizione)'}</span>
              </div>
              <div className="iu-pn-recon__actions">
                {proposta.tipo === 'abbinamento' && proposta.movimento ? (
                  <button type="button" disabled={busy} onClick={() => conferma(proposta, proposta.movimento!.id)}>
                    <Link2 size={14}/> Abbina a: {proposta.movimento.causale || formatDateIt(proposta.movimento.data)}
                  </button>
                ) : null}
                {proposta.tipo === 'ambiguo' ? (
                  <span className="iu-pn-recon__choose">
                    <select value={scelte[proposta.riga.id] || ''} onChange={(e) => setScelte((prev) => ({ ...prev, [proposta.riga.id]: e.target.value }))}>
                      <option value="">Scegli il movimento...</option>
                      {proposta.candidati.map((c) => <option value={c.id} key={c.id}>{formatDateIt(c.data)} · {c.causale || c.id}</option>)}
                    </select>
                    <button type="button" disabled={busy || !scelte[proposta.riga.id]} onClick={() => conferma(proposta, scelte[proposta.riga.id])}><Link2 size={14}/> Abbina</button>
                  </span>
                ) : null}
                {proposta.tipo === 'gia_riconciliato' ? (
                  <>
                    <span>Già riconciliato · movimento {proposta.movimento?.id}</span>
                    <a href="#lex" data-lex-open data-lex-context="prima-nota"
                      data-lex-prefill={`Trova il movimento di Prima nota per riga dell’estratto conto ID ${proposta.riga.id}`}>
                      Leggi l’abbinamento in Lex
                    </a>
                  </>
                ) : null}
                {proposta.tipo === 'nuovo_movimento' ? (
                  <button type="button" disabled={busy} onClick={() => registraNuovo(proposta)}><Plus size={14}/> Registra in prima nota</button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}

type ReversalDraft = { id: string; motivo: string }

function MovementRow({ movimento, evidenziato, onDone, onMessage, activeReversal, setActiveReversal, draft }:{
  movimento: PrimaNotaMovimento
  evidenziato: boolean
  onDone: () => void
  onMessage: (text: string, ok?: boolean) => void
  activeReversal: string
  setActiveReversal: (id: string) => void
  draft?: ReversalDraft
}) {
  const riga = useRef<HTMLTableRowElement>(null)
  useEffect(() => {
    if (evidenziato) riga.current?.scrollIntoView({ block: 'center' })
  }, [evidenziato])
  const [localStorno, setLocalStorno] = useState(false)
  const showStorno = movimento.incassoCollegato ? activeReversal === movimento.id : localStorno
  const setShowStorno = (value: boolean) => movimento.incassoCollegato ? setActiveReversal(value ? movimento.id : '') : setLocalStorno(value)
  const [motivo, setMotivo] = useState('')
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione in corso…')
  useEffect(() => {
    if (!draft || !movimento.stornabile) return
    if (movimento.incassoCollegato) {
      setActiveReversal(movimento.id)
    } else {
      setMotivo(draft.motivo)
      setLocalStorno(true)
    }
  }, [draft, movimento.id, movimento.incassoCollegato, movimento.stornabile, setActiveReversal])
  const storna = async () => {
    setBusy(true)
    const result = await postJson(movimento.actions.storna, { motivo })
    onMessage(result.message, result.ok)
    setBusy(false)
    if (result.ok) { setShowStorno(false); onDone() }
  }
  return (
    <><tr ref={riga} aria-current={evidenziato || undefined} className={movimento.tipo === 'INCASSO' ? 'iu-pn-row--in' : 'iu-pn-row--out'}>
      <td>{formatDateIt(movimento.data)}</td>
      <td>
        <span className="iu-pn-tipo">
          {movimento.tipo === 'INCASSO' ? <ArrowDownCircle size={14}/> : <ArrowUpCircle size={14}/>}
          {movimento.tipo === 'INCASSO' ? 'Incasso' : 'Pagamento'}
        </span>
      </td>
      <td className="iu-pn-amount">{movimento.importoLabel}</td>
      <td>{movimento.categoriaLabel}</td>
      <td className="iu-pn-desc"><strong>{movimento.controparte || '—'}</strong><span>{movimento.causale}</span>
        {movimento.riconciliatoIl && <small>Riconciliato il {formatDateIt(movimento.riconciliatoIl.slice(0, 10))}</small>}
        {evidenziato && <small>Movimento selezionato · {movimento.id}</small>}
        {evidenziato && movimento.rigaEstrattoId && <small>ID riga dell’estratto conto · {movimento.rigaEstrattoId}</small>}
      </td>
      <td>{movimento.metodo}</td>
      <td>
        <a href="#lex" className="iu-pn-storna-btn" data-lex-open data-lex-context="prima-nota"
          aria-label="Leggi il movimento in Lex" title="Leggi il movimento in Lex"
          data-lex-prefill={`Leggi il movimento di Prima nota ID ${movimento.id}`}><Sparkles size={14}/></a>
        {showStorno && movimento.incassoCollegato ? (
          <button type="button" onClick={() => setShowStorno(false)}>Chiudi incassi</button>
        ) : showStorno ? (
          <span className="iu-pn-storno">
            <input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Motivo storno"/>
            <button type="button" disabled={busy || !motivo.trim()} onClick={storna}>Conferma</button>
            <button type="button" className="iu-pn-storno__cancel" onClick={() => setShowStorno(false)}>Annulla</button>
          </span>
        ) : movimento.stornabile ? (
          <button type="button" className="iu-pn-storna-btn" title="Storna con movimento contrario" onClick={() => setShowStorno(true)}><RotateCcw size={14}/></button>
        ) : null}
      </td>
    </tr>
    {showStorno && movimento.incassoCollegato && movimento.parcellaId ? <tr><td colSpan={7}>
      <Suspense fallback={<LoadingState title="Caricamento incassi" message="Lettura del documento collegato." />}>
        <InvoiceReceiptsPanel invoiceId={movimento.parcellaId} reverseMovementId={movimento.id}
          onConfirmed={async () => { onMessage('Storno registrato insieme al saldo del documento.'); onDone() }} />
      </Suspense>
    </td></tr> : null}</>
  )
}

export function PrimaNotaPage() {
  const [reconciliationDraft, setReconciliationDraft] = useState<{ impronta: string; numero: number }>()
  const [reconciling, setReconciling] = useState(false)
  const reconciliationInProgress = useRef(false)
  const [reversalDraft, setReversalDraft] = useState<ReversalDraft>()
  const [activeReversal, setActiveReversal] = useState('')
  const [data, setData] = useState<PrimaNotaData | null>(null)
  const [message, setMessage] = useState('')
  const [messageOk, setMessageOk] = useState(true)
  const showMessage = (text: string, ok = true) => { setMessage(text); setMessageOk(ok) }
  const [loadError, setLoadError] = useState('')
  const requestVersion = useRef(0)
  const [refreshVersion, setRefreshVersion] = useState(0)
  const movimentoRichiesto = new URLSearchParams(window.location.search).get('movimento') ?? ''
  const [filters, setFilters] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    const tipo = params.get('tipo')
    const dal = params.get('dal') ?? ''
    const al = params.get('al') ?? ''
    const isoDate = /^\d{4}-\d{2}-\d{2}$/
    return {
      dal: isoDate.test(dal) ? dal : '',
      al: isoDate.test(al) ? al : '',
      tipo: tipo === 'INCASSO' || tipo === 'PAGAMENTO' ? tipo : '',
      categoria: params.get('categoria') ?? '',
      metodo: params.get('metodo') ?? '',
      da_riconciliare: params.get('da_riconciliare') === '1' ? '1' : '',
    }
  })
  const load = (next = filters, silent = false) => {
    const finish = silent ? () => {} : beginActivity('Aggiornamento della prima nota…')
    const version = ++requestVersion.current
    return getPrimaNotaPage(Object.fromEntries(Object.entries(next).filter(([, v]) => v))).then((result) => {
      if (version !== requestVersion.current) return false
      setData(result)
      setLoadError('')
      setRefreshVersion((previous) => previous + 1)
      return true
    }).catch((error: unknown) => {
      if (version === requestVersion.current) setLoadError(error instanceof Error ? error.message : 'Prima nota non disponibile.')
      return false
    }).finally(finish)
  }
  useOperationalRefresh(['incassi', 'fatturazione'], () => load(filters, true))
  useEffect(() => { load() }, [])
  useEffect(() => {
    const applyReversal = () => {
      const prefix = '#storna?'
      if (!data || !window.location.hash.startsWith(prefix)) return
      const params = new URLSearchParams(window.location.hash.slice(prefix.length))
      const id = params.get('id')
      if (!id || !data.movimenti.some(m => m.id === id && m.stornabile)) return
      setReversalDraft({ id, motivo: (params.get('motivo') ?? '').slice(0, 250) })
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
    }
    applyReversal()
    window.addEventListener('hashchange', applyReversal)
    return () => window.removeEventListener('hashchange', applyReversal)
  }, [data])
  useEffect(() => {
    const applyReconciliation = () => {
      const prefix = '#riconcilia-parcelle?'
      if (!window.location.hash.startsWith(prefix)) return
      const params = new URLSearchParams(window.location.hash.slice(prefix.length))
      const impronta = params.get('anteprima') ?? ''
      const numero = Number(params.get('numero'))
      if (!/^[a-f0-9]{64}$/.test(impronta) || !Number.isSafeInteger(numero) || numero < 1) return
      setReconciliationDraft({ impronta, numero })
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
    }
    applyReconciliation()
    window.addEventListener('hashchange', applyReconciliation)
    return () => window.removeEventListener('hashchange', applyReconciliation)
  }, [])
  const riconcilia = async () => {
    if (!data || reconciliationInProgress.current) return
    reconciliationInProgress.current = true
    setReconciling(true)
    try {
      const result = await postJson(data.actions.riconcilia, reconciliationDraft ? { anteprima: reconciliationDraft.impronta } : {})
      showMessage(result.message, result.ok)
      if (result.ok) {
        setReconciliationDraft(undefined)
        await load()
      }
    } finally {
      reconciliationInProgress.current = false
      setReconciling(false)
    }
  }
  if (loadError && !data) {
    return <main className="iu-pn-page"><section className="iu-pn-load-error" role="alert">
      <h1>Prima nota non disponibile</h1><p>{loadError}</p>
      <p>I saldi non vengono mostrati finché il registro non è leggibile.</p>
      <button type="button" className="iu-pn-new-toggle" onClick={() => load()}><RefreshCw size={16}/> Riprova il caricamento</button>
    </section></main>
  }
  if (!data) {
    return <main className="iu-pn-page"><div className="iu-pn-loading">Caricamento prima nota...</div></main>
  }
  const exportParams = new URLSearchParams(Object.entries(filters).filter(([, valore]) => valore))
  const exportHref = data.actions.esporta + (exportParams.size ? '?' + exportParams.toString() : '')
  return (
    <main className={`iu-pn-page${loadError ? ' iu-pn-page--unavailable' : ''}`}>
      {loadError ? <section className="iu-pn-load-error" role="alert">
        <h1>Prima nota non disponibile</h1><p>{loadError}</p>
        <p>La bozza resta aperta. Saldi e registrazioni sono sospesi fino al recupero del caricamento.</p>
        <button type="button" className="iu-pn-new-toggle" onClick={() => load()}><RefreshCw size={16}/> Riprova il caricamento</button>
      </section> : null}
      <fieldset className="iu-pn-content" disabled={Boolean(loadError)}>
      <section className="iu-pn-hero">
        <div>
          <span className="iu-pn-kicker"><Scale size={16}/> Contabilità di studio</span>
          <h1>Prima nota</h1>
          <p>Registro cronologico di incassi e pagamenti per principio di cassa: storni tracciati, riconciliazione con le parcelle, riepilogo dell'anno, registro delle fatture emesse ed export per il commercialista.</p>
        </div>
        <div className="iu-pn-hero__stats" aria-label="Saldi del periodo">
          <article><strong>{data.summary.incassiLabel}</strong><small>Incassi</small></article>
          <article><strong>{data.summary.pagamentiLabel}</strong><small>Pagamenti</small></article>
          <article className={data.summary.saldo >= 0 ? 'iu-pn-stat--ok' : 'iu-pn-stat--neg'}><strong>{data.summary.saldoLabel}</strong><small>Saldo</small></article>
        </div>
      </section>

      <div className="iu-pn-toolbar">
        <NewMovementForm data={data} onDone={() => load()} onMessage={showMessage} />
        <div className="iu-pn-toolbar__side">
          <label><span>Dal</span><CampoData value={filters.dal} onChange={(valore) => { const next = { ...filters, dal: valore }; setFilters(next); load(next) }}/></label>
          <label><span>Al</span><CampoData value={filters.al} onChange={(valore) => { const next = { ...filters, al: valore }; setFilters(next); load(next) }}/></label>
          <label><span>Tipo movimento</span><select value={filters.tipo} onChange={(event) => {
            const tipo = event.target.value
            const next = { ...filters, tipo: tipo === 'INCASSO' || tipo === 'PAGAMENTO' ? tipo : '' }
            setFilters(next)
            load(next)
          }}>
            <option value="">Tutti</option>
            <option value="INCASSO">Incassi</option>
            <option value="PAGAMENTO">Pagamenti</option>
          </select></label>
          <label><span>Categoria</span><select aria-label="Filtra per categoria" value={filters.categoria} onChange={(event) => {
            const next = { ...filters, categoria: event.currentTarget.value }
            setFilters(next)
            load(next)
          }}>
            <option value="">Tutte</option>
            {[...data.options.categorieIncasso, ...data.options.categoriePagamento].map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select></label>
          <label><span>Metodo</span><select aria-label="Filtra per metodo" value={filters.metodo} onChange={(event) => {
            const next = { ...filters, metodo: event.currentTarget.value }
            setFilters(next)
            load(next)
          }}>
            <option value="">Tutti</option>
            {data.options.metodi.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select></label>
          <label><input type="checkbox" checked={filters.da_riconciliare === '1'} onChange={(event) => {
            const next = { ...filters, da_riconciliare: event.currentTarget.checked ? '1' : '' }
            setFilters(next)
            load(next)
          }}/> Da riconciliare</label>
          {!reconciliationDraft ? <button type="button" onClick={riconcilia} disabled={reconciling}><RefreshCw size={15}/> Riconcilia parcelle</button> : null}
          {!loadError ? <a href={exportHref}><FileDown size={15}/> Esporta CSV</a> : null}
        </div>
      </div>

      {reconciliationDraft ? <section className="iu-pn-form" aria-label="Riconciliazione parcelle">
        <p>Parcelle da importare secondo l’anteprima di Lex: {reconciliationDraft.numero}</p>
        <div className="iu-pn-form__actions">
          <button type="button" disabled={reconciling} onClick={riconcilia}>Conferma riconciliazione</button>
          <button type="button" disabled={reconciling} onClick={() => setReconciliationDraft(undefined)}>Annulla</button>
        </div>
      </section> : null}
      {message ? <p className={`iu-pn-message${messageOk ? '' : ' iu-pn-message--error'}`} role={messageOk ? 'status' : 'alert'}>{messageOk ? <CheckCircle2 size={15}/> : <AlertCircle size={15}/>} {message}</p> : null}

      <RiepilogoAnnuale refreshVersion={refreshVersion}/>

      <BankReconciliation data={data} onDone={() => load()} onMessage={showMessage} />

      {data.summary.perCategoria.length ? (
        <div className="iu-pn-categories" aria-label="Totali per categoria">
          {data.summary.perCategoria.slice(0, 6).map((c) => <span key={c.categoria}>{c.label}: <strong>{c.importoLabel}</strong></span>)}
        </div>
      ) : null}

      {data.filteredSummary ? <section className="iu-pn-categories" aria-label="Totali dei movimenti filtrati">
        <span>Movimenti filtrati <strong>{data.filteredSummary.movimenti}</strong></span>
        <span>Incassi <strong>{data.filteredSummary.incassiLabel}</strong></span>
        <span>Pagamenti <strong>{data.filteredSummary.pagamentiLabel}</strong></span>
        <span>Saldo filtrato <strong>{data.filteredSummary.saldoLabel}</strong></span>
      </section> : null}
      <section className="iu-pn-table-card">
        <div className="iu-pn-table-wrap">
          <table aria-label="Registro cronologico">
            <thead>
              <tr><th>Data</th><th>Tipo</th><th>Importo</th><th>Categoria</th><th>Controparte / causale</th><th>Metodo</th><th><span className="sr-only">Azioni</span></th></tr>
            </thead>
            <tbody>
              {data.movimenti.length ? data.movimenti.map((movimento) => (
                <MovementRow movimento={movimento} evidenziato={movimento.id === movimentoRichiesto} onDone={() => load()} onMessage={showMessage} key={movimento.id} activeReversal={activeReversal} setActiveReversal={setActiveReversal} draft={reversalDraft?.id === movimento.id ? reversalDraft : undefined}/>
              )) : (
                <tr><td colSpan={7} className="iu-pn-empty"><span>Nessun movimento nel periodo: registra il primo o riconcilia le parcelle pagate.</span></td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {data.avvertenza ? <p className="iu-pn-footnote">{data.avvertenza}</p> : null}
      </fieldset>
      <FloatingLex
        context="prima-nota"
        title="Lex AI contabilità"
        body="Posso aiutarti a inquadrare un movimento (onorario, anticipazione art. 15, spesa) e ricordarti cosa portare al commercialista."
        primaryHref="#lex"
        primaryLabel="Apri Lex contabilità"
        secondaryHref="/fatturazione"
        secondaryLabel="Fatturazione"
      />
    </main>
  )
}

export default PrimaNotaPage
