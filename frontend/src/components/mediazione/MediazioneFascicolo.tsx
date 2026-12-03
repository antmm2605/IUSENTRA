import { useBusyActivity } from '../../ui/useBusyActivity'
import { useEffect, useRef, useState } from 'react'
import { useOperationalRefresh } from '../../hooks/useOperationalRefresh'
import { Plus, Save, RefreshCw } from 'lucide-react'
import { apiPostJson, ensureJson } from '../../lib/apiClient'
import { formatDateTimeIt } from '../../formatting'
import { ActionButton as Button } from './ActionButton'
import { OrganismoScelta } from './OrganismoScelta'
import { ProcedimentoForm } from './ProcedimentoForm'
import { ModuliAcquisiti } from './ModuliAcquisiti'
import { PdfModulo } from './PdfModulo'
import { text } from './types'
import { newProcedure, states } from './types'
import type { Data, Preview, Procedure } from './types'
import './mediazione.css'
import { hasProcedureDraftChanges, mergeProcedureRefresh } from './mergeProcedureRefresh'

const conflictValue = (value: unknown): string => typeof value === 'string' ? value || 'Non compilato' : typeof value === 'boolean' ? value ? 'Sì' : 'No' : Array.isArray(value) ? `${value.length} elementi: verifica le righe nel modulo.` : 'Verifica il valore nel modulo.'

const campiDocumentoLex = new Set([
  'istanza_documento', 'ricevuta_documento', 'verbale_documento', 'accordo_documento',
  'ordinanza_documento', 'delega_documento', 'pagamento_documento',
])

export default function MediazioneFascicolo({ id, preview, onDocuments, procedimentoLex = '', nuovaLex = null, incontroLex = null, documentoLex = null, parteLex = null, prorogaLex = null, esitoLex = null, depositoLex = null, apriStorico = false }: {
  id: string; preview: (doc: Preview) => void; onDocuments: () => void; procedimentoLex?: string; nuovaLex?: URLSearchParams | null; incontroLex?: URLSearchParams | null; documentoLex?: URLSearchParams | null; parteLex?: URLSearchParams | null; prorogaLex?: URLSearchParams | null; esitoLex?: URLSearchParams | null; depositoLex?: URLSearchParams | null; apriStorico?: boolean
}) {
  const base = `/api/fascicoli/${encodeURIComponent(id)}/mediazioni`
  const readBase = apriStorico && procedimentoLex ? `${base}?procedimento_storico=${encodeURIComponent(procedimentoLex)}` : base
  const liveSequence = useRef(0)
  const [data, setData] = useState<Data | null>(null)
  const [selected, setSelected] = useState<Procedure | null>(null)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Salvataggio del procedimento di mediazione…')
  const [moduleDirty, setModuleDirty] = useState(false)
  const [moduleOpen, setModuleOpen] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [conflicts, setConflicts] = useState<string[]>([])
  const liveGuard = useRef({ dirty, busy, moduleDirty, selectedId: selected?.id, selected })
  liveGuard.current = { dirty, busy, moduleDirty, selectedId: selected?.id, selected }
  const refresh = async () => {
    if (!data || liveGuard.current.busy || liveGuard.current.moduleDirty) return false
    const sequence = ++liveSequence.current
    const selectedId = liveGuard.current.selectedId
    const result = await ensureJson<Data>(readBase, { activity: false })
    if (sequence !== liveSequence.current || liveGuard.current.busy
      || liveGuard.current.moduleDirty || liveGuard.current.selectedId !== selectedId) return false
    if (!result.ok || result.id_fascicolo !== id) throw new Error('Aggiornamento della mediazione non confermato.')
    setData(result)
    const incoming = result.procedimenti.find(procedure => procedure.id === selectedId)
    const previous = data.procedimenti.find(procedure => procedure.id === selectedId)
    const current = liveGuard.current.selected
    if (current?.id && !incoming) setError('Il procedimento non è più disponibile: la bozza è conservata.')
    if (current?.id && incoming && previous) {
      const merged = mergeProcedureRefresh(current, previous, incoming)
      setConflicts(existing => [...new Set([...existing, ...merged.conflicts])])
      setSelected(merged.values)
      setDirty(hasProcedureDraftChanges(merged.values, incoming))
    }
    return true
  }
  useOperationalRefresh(['fascicoli'], refresh)
  useEffect(() => {
    liveSequence.current += 1
    const abort = new AbortController()
    setError('')
    ensureJson<Data>(readBase, { signal: abort.signal }).then((r) => {
        if (abort.signal.aborted) return
        setData(r)
        if (nuovaLex && r.can_write) {
          const titolo = (nuovaLex.get('titolo') || '').trim().slice(0, 250)
          const oggetto = (nuovaLex.get('oggetto') || '').trim().slice(0, 500)
          if (titolo) {
            setSelected(newProcedure({ ...r.proposta, titolo, ...(oggetto ? { oggetto } : {}) }))
            setDirty(true)
            return
          }
        }
        const indicato = procedimentoLex ? r.procedimenti.find(voce => voce.id === procedimentoLex) : r.procedimenti[0]
        if (incontroLex && indicato && r.can_write) {
          const dataOra = incontroLex.get('data_ora') || ''
          if (String(indicato.versione) !== incontroLex.get('versione')) {
            setError('Il procedimento è cambiato dopo la proposta di Lex. Verifica gli incontri registrati.')
          } else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(dataOra) && indicato.incontri.length < 100) {
            setSelected({ ...indicato, incontri: [...indicato.incontri, {
              data_ora: dataOra,
              luogo: (incontroLex.get('luogo') || '').slice(0, 300),
              presenze: (incontroLex.get('presenze') || '').slice(0, 300),
              note: (incontroLex.get('note') || '').slice(0, 300),
              verbale_documento: '',
            }] })
            setDirty(true)
            return
          }
        }
        if (documentoLex && indicato && r.can_write) {
          const did = documentoLex.get('documento') || ''
          const campo = documentoLex.get('campo') || ''
          const scollega = documentoLex.get('azione_doc') === 'scollega'
          if (String(indicato.versione) !== documentoLex.get('versione') || !r.documenti.some(voce => voce.id === did)) {
            setError('Il procedimento o il documento è cambiato dopo la proposta di Lex. Verifica i dati salvati.')
          } else if (campo === 'allegati_documenti') {
            const precedenti = indicato.allegati_documenti || []
            const allegati = scollega ? precedenti.filter(voce => voce !== did) : [...new Set([...precedenti, did])]
            setSelected({ ...indicato, allegati_documenti: allegati })
            setDirty(true)
            return
          } else if (campiDocumentoLex.has(campo) && (scollega ? indicato[campo] === did : !indicato[campo])) {
            setSelected({ ...indicato, [campo]: scollega ? '' : did })
            setDirty(true)
            return
          }
        }
        if (parteLex && indicato && r.can_write) {
          const ruolo = parteLex.get('ruolo') || ''
          const nomeOriginale = parteLex.get('nome') || ''
          const nome = nomeOriginale.trim().slice(0, 250)
          const indiceDaRimuovere = parteLex.get('rimuovi_indice')
          if (String(indicato.versione) !== parteLex.get('versione')) {
            setError('Il procedimento è cambiato dopo la proposta di Lex. Verifica le parti registrate.')
          } else if (indiceDaRimuovere !== null) {
            const indice = /^\d+$/.test(indiceDaRimuovere) ? Number(indiceDaRimuovere) : -1
            const attuale = indicato.parti[indice]
            if (attuale?.nome === nomeOriginale && attuale.ruolo === ruolo) {
              setSelected({ ...indicato, parti: indicato.parti.filter((_, posizione) => posizione !== indice) })
              setDirty(true)
              return
            }
            setError('La parte indicata non corrisponde ai dati salvati del procedimento.')
          } else if (nome && ['istante', 'invitata', 'aderente'].includes(ruolo) && indicato.parti.length < 50) {
            const campi = ['codice_fiscale', 'indirizzo', 'pec', 'email', 'difensore']
            const altriDati = Object.fromEntries(campi.map(campo => [campo, (parteLex.get(campo) || '').slice(0, 250)]))
            setSelected({ ...indicato, parti: [...indicato.parti, { nome, ruolo, ...altriDati }] })
            setDirty(true)
            return
          }
        }
        if (prorogaLex && indicato && r.can_write) {
          const accordo = prorogaLex.get('data_accordo') || ''
          const scadenza = prorogaLex.get('scadenza') || ''
          const documento = prorogaLex.get('documento') || ''
          const comunicazione = prorogaLex.get('comunicazione_giudice_documento') || ''
          const documenti = new Set(r.documenti.map(voce => voce.id))
          if (String(indicato.versione) !== prorogaLex.get('versione') || !documenti.has(documento) || (comunicazione && !documenti.has(comunicazione))) {
            setError('Il procedimento o i documenti sono cambiati dopo la proposta di Lex. Verifica i dati salvati.')
          } else if ([accordo, scadenza].every(data => /^\d{4}-\d{2}-\d{2}$/.test(data)) && indicato.proroghe.length < 30) {
            setSelected({ ...indicato, proroghe: [...indicato.proroghe, {
              data_accordo: accordo, scadenza, documento, comunicazione_giudice_documento: comunicazione,
            }] })
            setDirty(true)
            return
          }
        }
        if (esitoLex && indicato && r.can_write) {
          const stato = esitoLex.get('stato') || ''
          const dataChiusura = esitoLex.get('data_chiusura') || ''
          const verbale = esitoLex.get('verbale_documento') || ''
          const accordo = esitoLex.get('accordo_documento') || ''
          const documenti = new Set(r.documenti.map(voce => voce.id))
          if (String(indicato.versione) !== esitoLex.get('versione') || !documenti.has(verbale) || (accordo && !documenti.has(accordo))) {
            setError('Il procedimento o i documenti sono cambiati dopo la proposta di Lex. Verifica i dati salvati.')
          } else if (['accordo', 'mancato_accordo'].includes(stato) && /^\d{4}-\d{2}-\d{2}$/.test(dataChiusura)
              && (stato !== 'accordo' || accordo)) {
            const noteEsito = esitoLex.get('esito_note')
            setSelected({ ...indicato, stato, data_chiusura: dataChiusura, verbale_documento: verbale, accordo_documento: accordo,
              ...(noteEsito !== null ? { esito_note: noteEsito.slice(0, 500) } : {}),
            })
            setDirty(true)
            return
          }
        }
        if (depositoLex && indicato && r.can_write) {
          const dataDeposito = depositoLex.get('data_deposito') || ''
          const istanza = depositoLex.get('istanza_documento') || ''
          const ricevuta = depositoLex.get('ricevuta_documento') || ''
          const documenti = new Set(r.documenti.map(voce => voce.id))
          if (String(indicato.versione) !== depositoLex.get('versione') || !documenti.has(istanza) || !documenti.has(ricevuta)) {
            setError('Il procedimento o i documenti sono cambiati dopo la proposta di Lex. Verifica i dati salvati.')
          } else if (/^\d{4}-\d{2}-\d{2}$/.test(dataDeposito)) {
            const protocollo = depositoLex.get('protocollo')
            const mediatore = depositoLex.get('mediatore')
            const stato = ['bozza', 'pronta'].includes(indicato.stato) ? 'depositata' : indicato.stato
            setSelected({ ...indicato, stato, data_deposito: dataDeposito, istanza_documento: istanza, ricevuta_documento: ricevuta,
              ...(protocollo === null ? {} : { protocollo: protocollo.slice(0, 150) }),
              ...(mediatore === null ? {} : { mediatore: mediatore.slice(0, 300) }),
            })
            setDirty(true)
            return
          }
        }
        setSelected(indicato || null)
        if (procedimentoLex && !indicato) setError('Il procedimento indicato non è più disponibile.')
      })
      .catch((e: unknown) => { if (!abort.signal.aborted) setError(e instanceof Error ? e.message : 'Mediazione non disponibile.') })
    return () => { liveSequence.current += 1; abort.abort() }
  }, [id, readBase, retry, procedimentoLex, nuovaLex, incontroLex, documentoLex, parteLex, prorogaLex, esitoLex, depositoLex])
  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => { if (dirty) { event.preventDefault(); event.returnValue = '' } }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty])
  const change = (patch: Partial<Procedure>) => { setSelected((p) => p ? { ...p, ...patch } : null); setDirty(true); setMessage('') }
  const choose = (next: Procedure) => {
    if (dirty || moduleDirty) { setError('Salva le modifiche prima di cambiare procedimento.'); return }
    setError(''); setMessage(''); setModuleOpen(false); setConflicts([]); setSelected(next)
  }
  const resolveConflict = (key: string, useSaved: boolean) => {
    const current = liveGuard.current.selected
    const persisted = data?.procedimenti.find(procedure => procedure.id === current?.id)
    if (!current || !persisted) return
    const values = useSaved ? { ...current, [key]: persisted[key] } : current
    setSelected(values)
    setDirty(hasProcedureDraftChanges(values, persisted))
    setConflicts(fields => fields.filter(field => field !== key))
    setError('')
  }
  const save = async (resource = '', body: unknown = selected) => {
    if (!selected || busy || conflicts.length) return false
    liveSequence.current += 1
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await apiPostJson<Data>(`${base}${resource}`, body, { ok: false, message: 'Connessione interrotta. Le modifiche restano nel modulo.' } as Data)
      if (!result.ok) throw new Error(result.message || 'Salvataggio non riuscito.')
      if (result.id_fascicolo !== id) throw new Error('Risposta riferita a un fascicolo diverso: aggiornamento non confermato.')
      setData(result)
      setSelected(result.procedimenti.find((p) => p.id === (result.procedimento_salvato || selected.id)) || result.procedimenti[result.procedimenti.length - 1])
      setDirty(false)
      setMessage(resource.endsWith('/campi') ? 'Copia compilata salvata nel fascicolo. L’originale non è stato modificato.' : resource.endsWith('/copia') ? 'Copia Word creata: aprila nell’editor per compilarla. Il modulo originale resta invariato.' : resource.endsWith('/bozza') ? 'Bozza salvata nel fascicolo: non sostituisce il modulo dell’organismo.' : resource ? 'Modulo acquisito e collegato a questo procedimento. Aprilo e verifica i campi da compilare.' : 'Procedimento salvato nel fascicolo, con storico della modifica.')
      if (resource) onDocuments()
      return true
    } catch (e) { setError(e instanceof Error ? e.message : 'Operazione non riuscita.'); return false }
    finally { setBusy(false) }
  }
  if (!data) return <div className="iu-mediazione">{error ? <p role="alert">{error} <Button onClick={() => setRetry(retry + 1)}>Riprova</Button></p> : <p role="status">Caricamento mediazioni del fascicolo…</p>}</div>
  const storico = apriStorico ? data.audit.filter(evento => evento.procedimento_id === procedimentoLex) : data.audit
  const currentModule = selected ? data.documenti.find((d) => d.id === text(selected, 'modulo_ufficiale_documento')) : null
  const bozzaProcedimento = selected ? data.documenti.find((d) => d.id === text(selected, 'bozza_documento')) : null
  return <div className="iu-mediazione" aria-busy={busy}>
    <p>Gestisci la mediazione senza perdere il collegamento alla pratica: organismo e moduli, parti, deposito, incontri ed esito. Le trasmissioni all’organismo richiedono un’azione esplicita dell’avvocato sul canale previsto.</p>
    <div className="iu-mediazione-actions">
      <Button disabled={!data.can_write || busy || dirty || moduleDirty} onClick={() => { choose(newProcedure(data.proposta)); setDirty(true) }}><Plus size={16} />Nuova mediazione</Button>
      <Button disabled={busy || moduleDirty} onClick={() => { void refresh().catch(e => setError(e instanceof Error ? e.message : 'Aggiornamento non riuscito.')) }}><RefreshCw size={16} />Rileggi dati</Button>
    </div>
    {data.procedimenti.length ? <label>Procedimento nel fascicolo<select value={selected?.id || ''} onChange={(e) => { const next = data.procedimenti.find((p) => p.id === e.target.value); if (next) choose(next) }}><option value="" disabled>Nuovo procedimento</option>{data.procedimenti.map((p) => <option key={p.id} value={p.id}>{p.titolo || 'Mediazione'} — {states[p.stato]}</option>)}</select></label> : <p>Nessun procedimento di mediazione registrato in questo fascicolo.</p>}
    {error ? <p className="iu-mediazione-error" role="alert">{error}</p> : null}
    {message ? <p className="iu-mediazione-success" role="status">{message}</p> : null}
    {conflicts.length ? <aside className="iu-mediazione-block" aria-label="Modifiche concorrenti della mediazione"><strong>Modifiche concorrenti: la tua bozza è conservata.</strong><p>Scegli quale valore mantenere prima di salvare. Gli altri campi ricevono gli aggiornamenti confermati.</p>{conflicts.map(key => <div key={key}><strong>{key.replaceAll('_', ' ')}</strong><p>La tua modifica: {conflictValue(selected?.[key])}<br />Valore salvato: {conflictValue(data.procedimenti.find(p => p.id === selected?.id)?.[key])}</p><Button onClick={() => resolveConflict(key, false)}>Mantieni la mia modifica</Button><Button onClick={() => resolveConflict(key, true)}>Usa il valore salvato</Button></div>)}</aside> : null}
    {selected ? <form onSubmit={(e) => { e.preventDefault(); void save() }}>
      <fieldset className="iu-mediazione-form" disabled={busy || !data.can_write || moduleDirty}>
        <OrganismoScelta base={base} value={selected} change={change} busy={busy} dirty={dirty} canWrite={data.can_write} acquire={(url) => save(`/${selected.id}/modulo`, { url, versione: selected.versione })} />
        <ModuliAcquisiti value={selected} change={change} docs={data.documenti} preview={preview} />
        {currentModule?.nome.toLowerCase().endsWith('.pdf') ? <Button disabled={dirty || !selected.id} onClick={() => setModuleOpen(!moduleOpen)}>{moduleOpen ? 'Chiudi compilazione modulo' : 'Compila modulo PDF dell’organismo'}</Button> : null}
        {currentModule && /\.docx?$/i.test(currentModule.nome) ? <Button disabled={dirty || !selected.id} onClick={() => void save(`/${selected.id}/modulo/copia`, { versione: selected.versione })}>Prepara copia Word da compilare</Button> : null}
        <Button disabled={dirty || !selected.id} onClick={() => void save(`/${selected.id}/bozza`, { versione: selected.versione })}>Prepara bozza dai dati della mediazione</Button>
        {bozzaProcedimento ? <Button onClick={() => preview({
          name: bozzaProcedimento.nome, url: bozzaProcedimento.preview,
          downloadUrl: bozzaProcedimento.preview.replace('/visualizza', '/scarica'),
        })}>Apri bozza PDF</Button> : null}
        <ProcedimentoForm value={selected} change={change} docs={data.documenti} preview={preview} />
      </fieldset>
      {moduleOpen && currentModule?.nome.toLowerCase().endsWith('.pdf') ? <PdfModulo key={currentModule.id} endpoint={`${base}/${selected.id}/modulo/campi`} previewUrl={currentModule.preview} busy={busy} onDirty={setModuleDirty}
        onEditWithoutFields={() => preview({ name: currentModule.nome, url: currentModule.preview, downloadUrl: currentModule.preview.replace('/visualizza', '/scarica') })}
        save={(valori) => save(`/${selected.id}/modulo/campi`, { valori, versione: selected.versione })} /> : null}
      {selected.controlli?.some((c) => !c.ok) ? <aside className="iu-mediazione-block" aria-label="Verifiche sui dati salvati"><strong>Prima del deposito — dati dell’ultimo salvataggio</strong><ul>{selected.controlli.filter((c) => !c.ok).map((c) => <li key={c.id}>{c.messaggio}</li>)}</ul></aside> : null}
      <div className="iu-mediazione-save"><span>{dirty ? 'Modifiche da salvare' : 'Nessuna modifica in sospeso'}</span><Button type="submit" tone="primary" disabled={busy || !data.can_write || moduleDirty || Boolean(conflicts.length)}><Save size={16} />{busy ? 'Salvataggio…' : 'Salva procedimento'}</Button></div>
    </form> : null}
    <details className="iu-mediazione-block" open={apriStorico || undefined}><summary>Fonti e storico del procedimento</summary>
      <ul>{data.fonti.map((f) => <li key={f.url}><a href={f.url} target="_blank" rel="noopener noreferrer">{f.titolo}</a></li>)}</ul>
      {storico.length ? <ol>{storico.map((a) => <li key={a.id}>{formatDateTimeIt(a.timestamp)} — versione {a.versione}, modifica registrata.</li>)}</ol> : <p>Nessuna modifica registrata.</p>}
    </details>
  </div>
}
