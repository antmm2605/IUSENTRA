import { useCallback, useEffect, useState } from 'react'
import { X } from 'lucide-react'
import { LexColloquio } from './LexColloquio'
import { LexChiamata } from './LexChiamata'
import { sbloccaAudio } from './colloquioVocale'

const schermoTelefono = () => window.matchMedia('(max-width: 920px), (pointer: coarse)').matches

export const EVENTO_APRI_COLLOQUIO = 'iusentra:apri-colloquio-lex'

declare global {
  interface Window { iusentraApriChiamataLex?: () => void }
}

/** Apre la chiamata con Lex: stessa apertura per ogni punto d'ingresso (saluto della segretaria, poi ascolto). */
export function apriColloquioLex() {
  // Colloquio originale di Lex (motore e voce propri): l'apertura è una sola, `apriChiamata` di lex-colloquio.js.
  const radice = document.getElementById('lex-colloquio')
  if (radice && !radice.hidden && typeof window.iusentraApriChiamataLex === 'function') {
    window.iusentraApriChiamataLex()
    return
  }
  // Sblocca l'uscita audio (voce del server) e la sintesi di riserva dentro il tocco dell'utente (iOS e Android).
  sbloccaAudio()
  try { window.speechSynthesis?.speak(new SpeechSynthesisUtterance('')) } catch { /* nessuna sintesi */ }
  window.dispatchEvent(new CustomEvent(EVENTO_APRI_COLLOQUIO))
}

/** Pannello a scomparsa del colloquio vocale, apribile da ogni pagina dello studio. */
export function LexColloquioSheet() {
  const [aperto, setAperto] = useState(false)
  useEffect(() => {
    const apri = () => setAperto(true)
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setAperto(false) }
    window.addEventListener(EVENTO_APRI_COLLOQUIO, apri)
    window.addEventListener('keydown', esc)
    return () => { window.removeEventListener(EVENTO_APRI_COLLOQUIO, apri); window.removeEventListener('keydown', esc) }
  }, [])
  const chiudi = useCallback(() => setAperto(false), [])
  if (!aperto) return null
  // Sul telefono il colloquio è una vera telefonata a schermo intero.
  if (schermoTelefono()) return <LexChiamata onRiaggancia={chiudi} />
  return (
    <div className="iu-lex-voce-sheet" data-iu-finestra-libera="" role="dialog" aria-modal="true" aria-label="Parla con Lex">
      <button type="button" className="iu-lex-voce-sheet__scrim" aria-label="Chiudi colloquio" onClick={() => setAperto(false)} />
      <div className="iu-lex-voce-sheet__pannello">
        <button type="button" className="iu-lex-voce-sheet__chiudi" aria-label="Chiudi colloquio" onClick={() => setAperto(false)}><X size={18} /></button>
        <LexColloquio pagina={window.location.pathname} avvioAutomatico />
      </div>
    </div>
  )
}
