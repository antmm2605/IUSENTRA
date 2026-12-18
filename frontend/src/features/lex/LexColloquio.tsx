import { useEffect, useRef, useState } from 'react'
import { Mic, MicOff, Square, RotateCcw } from 'lucide-react'
import { colloquioSupportato, creaColloquio, type FaseColloquio, type Turno } from './colloquioVocale'

/** Pannello «Parla con Lex»: dialogo vocale a turni con il vero motore di Lex. */
export function LexColloquio({ pagina = 'lex-operativo', fascicoloId = '', avvioAutomatico = false }: { pagina?: string; fascicoloId?: string; avvioAutomatico?: boolean }) {
  const [fase, setFase] = useState<FaseColloquio>('spento')
  const [stato, setStato] = useState('Microfono spento')
  const [parziale, setParziale] = useState('')
  const [turni, setTurni] = useState<Turno[]>([])
  const colloquio = useRef<ReturnType<typeof creaColloquio> | null>(null)
  const fine = useRef<HTMLDivElement | null>(null)
  const supportato = colloquioSupportato()

  useEffect(() => {
    colloquio.current = creaColloquio({ fase: setFase, stato: setStato, parziale: setParziale, turni: setTurni }, { pagina, fascicoloId })
    // Aperto da un tocco: il gesto dell'utente consente subito microfono e voce.
    if (avvioAutomatico) colloquio.current.avvia()
    const nascondi = () => colloquio.current?.ferma()
    const visibilita = () => { if (document.visibilityState === 'hidden') nascondi() }
    window.addEventListener('pagehide', nascondi)
    document.addEventListener('visibilitychange', visibilita)
    return () => {
      window.removeEventListener('pagehide', nascondi)
      document.removeEventListener('visibilitychange', visibilita)
      colloquio.current?.ferma()
      colloquio.current = null
    }
  }, [pagina, fascicoloId, avvioAutomatico])

  useEffect(() => { fine.current?.scrollIntoView({ block: 'nearest' }) }, [turni, parziale])

  if (!supportato) {
    return <section className="iu-lex-colloquio" aria-label="Colloquio vocale con Lex">
      <p>Il colloquio vocale con Lex richiede Chrome, Edge o Safari aggiornati.</p>
    </section>
  }

  const acceso = fase !== 'spento'
  return (
    <section className="iu-lex-colloquio" aria-label="Colloquio vocale con Lex" data-fase={fase}>
      <header>
        <strong>Parla con Lex</strong>
        <span role="status" aria-live="polite">{stato}</span>
      </header>
      {turni.length || parziale ? (
        <div className="iu-lex-colloquio__turni">
          {turni.map((t, i) => (
            <p key={i} className={`iu-lex-colloquio__turno is-${t.role}`}>
              <b>{t.role === 'user' ? 'Tu' : 'Lex'}</b> {t.content.replace(/\*\*/g, '') || '…'}
            </p>
          ))}
          {parziale ? <p className="iu-lex-colloquio__turno is-user is-parziale"><b>Tu</b> {parziale}</p> : null}
          <div ref={fine} />
        </div>
      ) : null}
      <div className="iu-lex-colloquio__azioni">
        <button type="button" className="iu-button iu-button--secondary" onClick={() => acceso ? colloquio.current?.ferma() : colloquio.current?.avvia()}>
          {acceso ? <><MicOff size={16} aria-hidden="true" /> Termina colloquio</> : <><Mic size={16} aria-hidden="true" /> Parla con Lex</>}
        </button>
        {fase === 'parla' || fase === 'pensa' ? (
          <button type="button" className="iu-button iu-button--neutral" onClick={() => colloquio.current?.interrompi()}>
            <Square size={14} aria-hidden="true" /> Interrompi
          </button>
        ) : null}
        {turni.length && !acceso ? (
          <button type="button" className="iu-button iu-button--neutral" onClick={() => colloquio.current?.nuovo()}>
            <RotateCcw size={14} aria-hidden="true" /> Nuovo colloquio
          </button>
        ) : null}
      </div>
    </section>
  )
}
