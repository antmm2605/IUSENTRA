import { useEffect, useRef, useState } from 'react'
import { Mic, MicOff, MessageSquareText, PhoneOff, Hand } from 'lucide-react'
import { colloquioSupportato, creaColloquio, type FaseColloquio, type Turno } from './colloquioVocale'

const ETICHETTE: Record<FaseColloquio, string> = {
  spento: 'Chiamata terminata', ascolto: 'Ti ascolto…', pensa: 'Lex sta pensando…', parla: 'Lex sta parlando',
}

function durata(secondi: number) {
  return `${String(Math.floor(secondi / 60)).padStart(2, '0')}:${String(secondi % 60).padStart(2, '0')}`
}

/** Colloquio con Lex presentato come una telefonata: schermo intero, durata, muto e riaggancia. */
export function LexChiamata({ onRiaggancia }: { onRiaggancia(): void }) {
  const [fase, setFase] = useState<FaseColloquio>('spento')
  const [stato, setStato] = useState('Chiamata in corso…')
  const [parziale, setParziale] = useState('')
  const [turni, setTurni] = useState<Turno[]>([])
  const [secondi, setSecondi] = useState(0)
  const [muto, setMuto] = useState(false)
  const [testo, setTesto] = useState(false)
  const colloquio = useRef<ReturnType<typeof creaColloquio> | null>(null)

  useEffect(() => {
    const c = creaColloquio({ fase: setFase, stato: setStato, parziale: setParziale, turni: setTurni }, { pagina: window.location.pathname })
    colloquio.current = c
    c.avvia()
    try { navigator.vibrate?.(40) } catch { /* nessuna vibrazione */ }
    const t = window.setInterval(() => setSecondi(v => v + 1), 1000)
    const nascondi = () => { if (document.visibilityState === 'hidden') { c.ferma(); onRiaggancia() } }
    document.addEventListener('visibilitychange', nascondi)
    return () => { window.clearInterval(t); document.removeEventListener('visibilitychange', nascondi); c.ferma(); colloquio.current = null }
  }, [onRiaggancia])

  // Lex chiude la chiamata da solo quando l'utente saluta.
  useEffect(() => {
    if (fase === 'spento' && secondi > 1) { const t = window.setTimeout(onRiaggancia, 700); return () => window.clearTimeout(t) }
    return undefined
  }, [fase, secondi, onRiaggancia])

  const ultima = parziale || ([...turni].reverse().find(t => t.content)?.content || '').replace(/\*\*/g, '')
  if (!colloquioSupportato()) {
    return <div className="iu-chiamata" data-iu-finestra-libera="" role="dialog" aria-modal="true" aria-label="Chiamata con Lex">
      <p className="iu-chiamata__stato">La chiamata con Lex richiede Chrome o Safari aggiornati.</p>
      <button type="button" className="iu-chiamata__riaggancia" onClick={onRiaggancia} aria-label="Chiudi"><PhoneOff size={28} /></button>
    </div>
  }
  return (
    <div className="iu-chiamata" data-iu-finestra-libera="" role="dialog" aria-modal="true" aria-label="Chiamata con Lex" data-fase={fase}>
      <div className="iu-chiamata__testa">
        <span className="iu-chiamata__durata">{durata(secondi)}</span>
        <div className="iu-chiamata__avatar" aria-hidden="true"><img src="/static/img/lex-mark.png" alt="" /></div>
        <h2>Lex</h2>
        <p className="iu-chiamata__stato" role="status" aria-live="polite">{muto ? 'Microfono disattivato' : (ETICHETTE[fase] || stato)}</p>
      </div>
      {testo ? (
        <div className="iu-chiamata__trascritto">
          {turni.filter(t => t.content).map((t, i) => <p key={i} className={`is-${t.role}`}><b>{t.role === 'user' ? 'Tu' : 'Lex'}</b> {t.content.replace(/\*\*/g, '')}</p>)}
          {parziale ? <p className="is-user is-parziale"><b>Tu</b> {parziale}</p> : null}
        </div>
      ) : <p className="iu-chiamata__sottotitolo">{ultima}</p>}
      <div className="iu-chiamata__tasti">
        <button type="button" className={`iu-chiamata__tasto${muto ? ' is-on' : ''}`} aria-pressed={muto} onClick={() => { const v = !muto; setMuto(v); colloquio.current?.impostaMuto(v) }}>
          {muto ? <MicOff size={24} /> : <Mic size={24} />}<span>{muto ? 'Riattiva' : 'Muto'}</span>
        </button>
        <button type="button" className="iu-chiamata__tasto" disabled={fase !== 'parla' && fase !== 'pensa'} onClick={() => colloquio.current?.interrompi()}>
          <Hand size={24} /><span>Interrompi</span>
        </button>
        <button type="button" className={`iu-chiamata__tasto${testo ? ' is-on' : ''}`} aria-pressed={testo} onClick={() => setTesto(v => !v)}>
          <MessageSquareText size={24} /><span>Testo</span>
        </button>
      </div>
      <button type="button" className="iu-chiamata__riaggancia" onClick={() => { colloquio.current?.ferma(); onRiaggancia() }} aria-label="Riaggancia">
        <PhoneOff size={30} />
      </button>
    </div>
  )
}
