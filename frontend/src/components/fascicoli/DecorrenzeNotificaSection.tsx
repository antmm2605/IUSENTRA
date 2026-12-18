import { useState } from 'react'
import { Check, ExternalLink, Pencil, RefreshCw, X } from 'lucide-react'
import { Badge } from '../dashboard'
import type { DecorrenzaNotifica, QualificazioniDecorrenza } from './lettureFascicolo'

const VISIBILI = 8
const actionClasses = 'inline-flex min-h-10 max-w-full items-center justify-center gap-2 whitespace-normal rounded-md border border-[var(--border-color,#dbe2eb)] bg-transparent px-3 py-1.5 text-center text-sm font-medium text-inherit focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-wait disabled:opacity-60'
const actionsClasses = 'iu-decorrenze__azioni flex flex-wrap items-center gap-2'
const labelClasses = 'text-xs text-[var(--text-muted,#526077)]'
const valueClasses = 'm-0 min-w-0 [overflow-wrap:anywhere]'

export function DecorrenzeNotificaSection({ fascicoloId, dati, onAggiornato }: {
  fascicoloId: string
  dati?: QualificazioniDecorrenza
  onAggiornato: () => void | Promise<void>
}) {
  const [limite, setLimite] = useState(VISIBILI)
  const [correzione, setCorrezione] = useState<{ id: string; data: string } | null>(null)
  const [occupata, setOccupata] = useState('')
  const [errore, setErrore] = useState('')
  const [esito, setEsito] = useState('')
  const righe = dati?.fascicolo_id === fascicoloId ? dati.items : []

  async function decidi(voce: DecorrenzaNotifica, decisione: 'confermata' | 'corretta' | 'ignorata', valore = '') {
    if (occupata || !dati?.puo_decidere) return
    setOccupata(voce.id)
    setErrore('')
    setEsito('')
    try {
      const response = await fetch(
        '/api/v1/ui/fascicoli/' + encodeURIComponent(fascicoloId) + '/letture/fatti/' + encodeURIComponent(voce.id),
        { method: 'POST', credentials: 'same-origin',
          headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
          body: JSON.stringify({ esito: decisione, valore, qualificazione: { revisione: voce.revisione } }) },
      )
      const payload = await response.json().catch(() => ({})) as { ok?: boolean; errore?: string }
      if (!response.ok || !payload.ok) throw new Error(payload.errore || 'Qualificazione non registrata.')
      setCorrezione(null)
      setEsito(decisione === 'ignorata' ? 'Decorrenza esclusa dai calcoli. La prova PEC rimane conservata.' : 'Qualificazione registrata per questo atto e destinatario.')
      await onAggiornato()
    } catch (error) {
      setErrore(error instanceof Error ? error.message : 'Qualificazione non registrata.')
    } finally {
      setOccupata('')
    }
  }

  if (!righe.length && !errore && !esito) return null
  return (
    <section className="iu-decorrenze my-4 min-w-0 rounded-lg border border-[var(--border-color,#dbe2eb)] p-3 [overflow-wrap:anywhere] sm:p-4" aria-label="Decorrenze delle notifiche" aria-busy={Boolean(occupata)}>
      <h5 className="m-0 mb-2 text-base">Decorrenze delle notifiche</h5>
      <p className="my-2 text-sm leading-relaxed">Le ricevute attestano il trasporto. Se un calcolo richiede la notifica come evento di partenza,
        qualifica la data dell’atto e del destinatario pertinenti. Le altre date non richiedono conferma.</p>
      {errore ? <div className="iu-decorrenze__errore my-3 border-l-4 border-[var(--color-danger,#b42318)] p-3" role="alert">
        <p className="my-2">{errore}</p>
        <button className={actionClasses} type="button" onClick={() => { void onAggiornato() }} disabled={Boolean(occupata)}>
          <RefreshCw size={14}/> Ricarica le prove
        </button>
      </div> : null}
      {esito ? <p className="my-2" role="status">{esito}</p> : null}
      {!dati?.puo_decidere && righe.length ? <p className="my-2 text-sm">Profilo in sola lettura: la qualificazione richiede il permesso di modificare il fascicolo.</p> : null}
      <ul className="iu-decorrenze__elenco my-3 grid list-none gap-4 p-0">
        {righe.slice(0, limite).map((voce) => (
          <li className="min-w-0 border-t border-[var(--border-color,#dbe2eb)] pt-4" key={voce.id} data-fatto-id={voce.id}>
            <div className="iu-decorrenze__testata flex flex-wrap items-center justify-between gap-2">
              <strong>{voce.atto}</strong>
              <Badge tone={voce.stato === 'qualificata' ? 'success' : 'neutral'}>
                {voce.stato === 'qualificata' ? 'Decorrenza qualificata' : 'Da qualificare se pertinente'}
              </Badge>
            </div>
            <dl className="my-3 grid gap-x-4 gap-y-3 sm:grid-cols-2">
              <div className="min-w-0"><dt className={labelClasses}>Destinatario PEC</dt><dd className={valueClasses}>{voce.destinatario_pec}</dd></div>
              {voce.destinatario_codice_fiscale ? <div className="min-w-0"><dt className={labelClasses}>Codice fiscale</dt><dd className={valueClasses}>{voce.destinatario_codice_fiscale}</dd></div> : null}
              <div className="min-w-0"><dt className={labelClasses}>Consegna attestata</dt><dd className={valueClasses}>{voce.istante_it}</dd></div>
              <div className="min-w-0"><dt className={labelClasses}>Data di decorrenza</dt><dd className={valueClasses}>{voce.data_it}</dd></div>
              <div className="min-w-0"><dt className={labelClasses}>Prova</dt><dd className={valueClasses}>{voce.fonte}</dd></div>
              <div className="min-w-0"><dt className={labelClasses}>Invio PEC</dt><dd className={valueClasses}>{voce.message_id}</dd></div>
            </dl>
            <p className="my-2 text-sm leading-relaxed">{voce.motivo}</p>
            <div className={actionsClasses}>
              {voce.atto_url ? <a className={actionClasses} href={voce.atto_url} target="_blank" rel="noreferrer"><ExternalLink size={14}/> Apri atto</a> : null}
              {voce.fonte_url ? <a className={actionClasses} href={voce.fonte_url} target="_blank" rel="noreferrer"><ExternalLink size={14}/> Apri ricevuta</a> : null}
            </div>
            {dati?.puo_decidere ? correzione?.id === voce.id ? (
              <form className="mt-3" onSubmit={(event) => { event.preventDefault(); void decidi(voce, 'corretta', correzione.data) }}>
                <label className="grid max-w-sm gap-2 text-sm">Data di decorrenza giuridica (gg/mm/aaaa)
                  <input className="mb-2 box-border min-w-0 max-w-full rounded-md border border-[var(--border-color,#dbe2eb)] p-2 focus-visible:outline-2 focus-visible:outline-offset-2" type="text" inputMode="numeric" placeholder="gg/mm/aaaa" value={correzione.data}
                    onChange={(event) => setCorrezione({ id: voce.id, data: event.target.value })} autoFocus/>
                </label>
                <div className={actionsClasses}>
                  <button className={actionClasses} type="submit" disabled={Boolean(occupata) || !correzione.data.trim()}><Check size={14}/> Salva qualificazione</button>
                  <button className={actionClasses} type="button" disabled={Boolean(occupata)} onClick={() => setCorrezione(null)}><X size={14}/> Annulla</button>
                </div>
              </form>
            ) : (
              <div className={actionsClasses}>
                {voce.stato !== 'qualificata' ? <button className={actionClasses} type="button" disabled={Boolean(occupata)} onClick={() => { void decidi(voce, 'confermata') }}>
                  <Check size={14}/> Confermo la decorrenza
                </button> : null}
                <button className={actionClasses} type="button" disabled={Boolean(occupata)} onClick={() => setCorrezione({ id: voce.id, data: voce.data_it })}><Pencil size={14}/> Correggi decorrenza</button>
                <button className={actionClasses} type="button" disabled={Boolean(occupata)} onClick={() => { void decidi(voce, 'ignorata') }}><X size={14}/> Non pertinente ai calcoli</button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {righe.length > limite ? <button className={actionClasses} type="button" onClick={() => setLimite((value) => value + VISIBILI)}>Mostra altre decorrenze</button> : null}
    </section>
  )
}
