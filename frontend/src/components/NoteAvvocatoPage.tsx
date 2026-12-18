import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { apiPostJson, ensureJson } from '../api/client'
import { Page } from '../ui/Page'
import { Button, ButtonLink } from '../ui/Button'
import { useBusyActivity } from '../ui/useBusyActivity'
import './LegalIntelligencePage.css'
import './SchedeFontiPage.css'

type Nota = { id: string; testo: string; origine: string; creataIl: string }
type Risposta = { ok: boolean; note: Nota[]; puo_scrivere: boolean }
type Esito = { ok: boolean; message: string }

const base = '/api/v1/ui/note-avvocato'
const origini: Record<string, string> = { voce: 'Dettata a Lex', chat: 'Scritta in Lex AI', pagina: 'Scritta da questa pagina' }

// Raccolta personale: ogni utente vede soltanto le proprie note. Le note di una pratica restano nel fascicolo.
export function NoteAvvocatoPage() {
  const [dati, setDati] = useState<Risposta | null>(null)
  const [cerca, setCerca] = useState('')
  const [testo, setTesto] = useState('')
  const [errore, setErrore] = useState('')
  const [messaggio, setMessaggio] = useState('')
  const [busy, setBusy] = useState(true)
  const [salvataggio, setSalvataggio] = useState('')
  const [daEliminare, setDaEliminare] = useState('')
  const [carica, setCarica] = useState(0)
  useBusyActivity(busy || !!salvataggio, 'Caricamento delle note…')
  useEffect(() => {
    const controller = new AbortController()
    setBusy(true); setErrore('')
    ensureJson<Risposta>(`${base}?${new URLSearchParams({ cerca })}`, { signal: controller.signal })
      .then(d => { if (!controller.signal.aborted) setDati(d) })
      .catch(e => { if (!controller.signal.aborted) setErrore(e.status === 403 ? 'Non hai il permesso per consultare le note.' : 'Non riesco a caricare le note. Riprova tra poco.') })
      .finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => controller.abort()
  }, [cerca, carica])
  async function aggiungi(evento: FormEvent) {
    evento.preventDefault()
    const pulito = testo.trim()
    if (!pulito || salvataggio) return
    setSalvataggio('nuova'); setMessaggio('')
    try {
      const r = await apiPostJson<Esito>(base, { testo: pulito }, { ok: false, message: 'Nota non salvata. Verifica il collegamento e riprova.' })
      setMessaggio(r.message)
      if (r.ok) { setTesto(''); setCarica(n => n + 1) }
    } finally { setSalvataggio('') }
  }
  async function elimina(nota: Nota) {
    if (salvataggio) return
    setSalvataggio(nota.id); setMessaggio('')
    try {
      const r = await apiPostJson<Esito>(`${base}/${encodeURIComponent(nota.id)}/elimina`, {}, { ok: false, message: 'Nota non eliminata. Verifica il collegamento e riprova.' })
      setMessaggio(r.message)
      if (r.ok) setCarica(n => n + 1)
    } finally { setSalvataggio(''); setDaEliminare('') }
  }
  const note = dati?.note || []
  return <Page title="Le mie note" subtitle="Appunti personali, anche dettati a Lex al telefono. Le vedi solo tu; le note di una pratica restano nel fascicolo." actions={<ButtonLink href="/agenda" tone="neutral">Torna all’Agenda</ButtonLink>}>
    <div className="iu-li-page iu-sf-page">
      {errore ? <div role="alert" className="iu-li-warning">{errore} <Button tone="neutral" onClick={() => setCarica(n => n + 1)}>Riprova</Button></div> : null}
      {dati?.puo_scrivere ? <form className="iu-od-source-card iu-sf-proposte" onSubmit={aggiungi} aria-label="Nuova nota">
        <div className="iu-sf-azioni">
          <input aria-label="Nuova nota" value={testo} maxLength={2000} placeholder="Scrivi l’appunto" onChange={e => setTesto(e.target.value)} />
          <Button type="submit" disabled={!testo.trim() || !!salvataggio}>Salva la nota</Button>
        </div>
        <small>Al telefono puoi dire «prendi nota» e il testo: Lex la salva dopo la tua conferma.</small>
      </form> : null}
      <section className="iu-od-source-card iu-sf-proposte" aria-label="Elenco delle note" aria-busy={busy}>
        <div className="iu-sf-azioni"><input aria-label="Cerca nelle note" type="search" value={cerca} placeholder="Cerca nelle note" onChange={e => setCerca(e.target.value)} /></div>
        {messaggio ? <p role="status">{messaggio}</p> : null}
        {!busy && dati && !note.length ? <p>{cerca ? 'Nessuna nota con questa parola.' : 'Non hai ancora note.'}</p> : null}
        <ul>{note.map(nota => <li key={nota.id}>
          <p>{nota.testo}</p>
          <small>{nota.creataIl} · {origini[nota.origine] || 'Nota'}</small>
          {dati?.puo_scrivere ? <div className="iu-sf-azioni">
            {daEliminare === nota.id
              ? <><span>Eliminare questa nota?</span><Button tone="danger" disabled={!!salvataggio} onClick={() => elimina(nota)}>Sì, elimina</Button><Button tone="neutral" onClick={() => setDaEliminare('')}>Annulla</Button></>
              : <Button tone="neutral" onClick={() => setDaEliminare(nota.id)}>Elimina</Button>}
          </div> : null}
        </li>)}</ul>
      </section>
    </div>
  </Page>
}
