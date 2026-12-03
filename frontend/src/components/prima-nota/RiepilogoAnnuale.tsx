import { useEffect, useState } from 'react'
import { Calculator, FileDown } from 'lucide-react'
import { formatEuroIt, formatDateInputIt } from '../../formatting'

import { getRiepilogoAnnuale, type RiepilogoAnnualeData } from '../../riepilogoAnnualeData'

type Riepilogo = RiepilogoAnnualeData | { ok: false; message: string }
const euro = (valore: number) => formatEuroIt(valore)

const ETICHETTE_STIMA: Record<string, string> = {
  reddito_forfettario: 'Reddito forfettario (78%)',
  contributi_dedotti: 'Contributi dedotti',
  imponibile: 'Imponibile',
  aliquota: 'Aliquota imposta sostitutiva',
  imposta_sostitutiva: 'Imposta sostitutiva stimata',
  reddito_lavoro_autonomo: 'Reddito di lavoro autonomo stimato',
}

/** Riepilogo per cassa dell'anno (art. 54 TUIR; L. 190/2014) e IVA a debito dalle fatture trasmesse. */
export function RiepilogoAnnuale({ refreshVersion = 0 }: { refreshVersion?: number }) {
  const annoCorrente = Number(formatDateInputIt(new Date()).slice(0, 4))
  const [anno, setAnno] = useState(() => {
    const valore = Number(new URLSearchParams(window.location.search).get('anno'))
    return Number.isInteger(valore) && valore >= 2000 && valore <= 2100 ? valore : annoCorrente
  })
  const [startup, setStartup] = useState(() => new URLSearchParams(window.location.search).get('startup') === '1')
  const [periodicita, setPeriodicita] = useState<'mensile' | 'trimestrale'>(() =>
    new URLSearchParams(window.location.search).get('periodicita') === 'mensile' ? 'mensile' : 'trimestrale')
  const [dati, setDati] = useState<Riepilogo | null>(null)
  const [refreshing, setRefreshing] = useState(false)

  useEffect(() => {
    const controllo = new AbortController()
    setRefreshing(true)
    getRiepilogoAnnuale(anno, startup, controllo.signal, periodicita)
      .then((payload) => { if (!controllo.signal.aborted) setDati(payload) })
      .catch((error: unknown) => { if (!controllo.signal.aborted) setDati({ ok: false, message: error instanceof Error ? error.message : 'Riepilogo non disponibile.' }) })
      .finally(() => { if (!controllo.signal.aborted) setRefreshing(false) })
    return () => controllo.abort()
  }, [anno, startup, periodicita, refreshVersion])

  const anni = Array.from({ length: 6 }, (_, i) => annoCorrente - i)
  if (!anni.includes(anno)) anni.push(anno)
  return (
    <section id="riepilogo-annuale" className="iu-pn-annual" aria-label="Riepilogo dell'anno">
      <header>
        <div>
          <strong><Calculator size={16}/> Riepilogo dell'anno per il commercialista</strong>
          <span>Compensi e spese per cassa, stima del reddito e IVA a debito delle fatture trasmesse.</span>
        </div>
        <div className="iu-pn-annual__controls">
          <label><span>Anno</span>
            <select value={anno} onChange={(e) => setAnno(Number(e.target.value))}>
              {anni.map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </label>
          {dati?.ok && dati.registro_iva ? (
            <label><span>Periodicità IVA</span>
              <select value={periodicita} onChange={(e) => setPeriodicita(e.target.value === 'mensile' ? 'mensile' : 'trimestrale')}>
                <option value="trimestrale">Trimestrale</option>
                <option value="mensile">Mensile</option>
              </select>
            </label>
          ) : null}
          {dati?.ok && dati.regime === 'forfettario' ? (
            <label className="iu-pn-annual__check"><input type="checkbox" checked={startup} onChange={(e) => setStartup(e.target.checked)}/> Primi cinque anni (5%)</label>
          ) : null}
        </div>
      </header>
      {refreshing && dati ? <p role="status">Aggiornamento del riepilogo in corso: sono mostrati gli ultimi dati caricati{dati.ok ? ` per il ${dati.anno}` : ''}.</p> : null}
      {!dati ? <p role="status">Calcolo del riepilogo…</p> : !dati.ok ? <p role="alert">{dati.message}</p> : (
        <>
          <div className="iu-pn-annual__grid">
            <article><small>Compensi incassati</small><strong>{euro(dati.compensi_incassati)}</strong></article>
            <article><small>Spese deducibili</small><strong>{euro(dati.spese_deducibili)}</strong></article>
            <article><small>Contributi Cassa Forense versati</small><strong>{euro(dati.contributi_previdenziali_versati)}</strong></article>
            <article><small>Anticipazioni per i clienti (art. 15)</small><strong>{euro(dati.anticipazioni_per_clienti)}</strong></article>
          </div>
          {dati.stima ? (
            <dl className="iu-pn-annual__estimate">
              <div className="iu-pn-annual__row"><dt>Regime</dt><dd>{dati.regime === 'forfettario' ? 'Forfettario (L. 190/2014)' : 'Ordinario o semplificato (art. 54 TUIR)'}</dd></div>
              {Object.entries(dati.stima).filter(([k]) => k in ETICHETTE_STIMA).map(([k, v]) => (
                <div key={k} className="iu-pn-annual__row"><dt>{ETICHETTE_STIMA[k]}</dt><dd>{k === 'aliquota' ? `${v}%` : euro(Number(v))}</dd></div>
              ))}
            </dl>
          ) : null}
          {!refreshing ? (
            <a href="#lex" data-lex-open="true" data-lex-context="prima-nota"
              data-lex-prefill={`Mostra il riepilogo annuale della Prima nota ${anno}${startup ? ' primi cinque anni' : ''} ${periodicita}`}>
              Leggi il riepilogo annuale in Lex
            </a>
          ) : null}
          {dati.registro_iva ? (
            <div className="iu-pn-annual__iva">
              <strong>IVA a debito ({dati.registro_iva.fatture} fatture trasmesse, {euro(dati.registro_iva.totale_imponibile)} di imponibile)</strong>
              <ul>
                {dati.registro_iva.liquidazioni.map((l) => (
                  <li key={String(l.periodo)}>{l.periodo}: {euro(Number(l.iva_a_debito))}{l.interessi_1_per_cento ? ` + interessi 1% ${euro(Number(l.interessi_1_per_cento))}` : ''}</li>
                ))}
                {!dati.registro_iva.liquidazioni.length ? <li>Nessuna fattura trasmessa nell'anno.</li> : null}
              </ul>
              {dati.registro_iva.proforma_escluse ? <small>{dati.registro_iva.proforma_escluse} parcelle non trasmesse allo SdI escluse (avvisi di parcella).</small> : null}
              {!refreshing ? (
                <a href="#lex" data-lex-open="true" data-lex-context="prima-nota"
                  data-lex-prefill={`Mostra il registro IVA ${anno} ${periodicita}`}>
                  Leggi il registro IVA in Lex
                </a>
              ) : null}
              <a href={'/prima-nota/registro-iva.csv?anno=' + dati.anno + (periodicita === 'mensile' ? '&periodicita=mensile' : '')} aria-disabled={refreshing} onClick={(event) => {
                if (refreshing) event.preventDefault()
              }}><FileDown size={15}/> Registro fatture emesse (CSV)</a>
            </div>
          ) : null}
          {(dati.avvisi || []).map((a) => <p key={a} className="iu-pn-annual__warn">{a}</p>)}
          <ul className="iu-pn-annual__notes">{[...(dati.note || []), ...(dati.registro_iva?.note || [])].map((n) => <li key={n}>{n}</li>)}</ul>
        </>
      )}
    </section>
  )
}

export default RiepilogoAnnuale
