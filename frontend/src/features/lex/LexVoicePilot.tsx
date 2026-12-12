import { useEffect, useRef, useState } from 'react'
import { preparaColloquio, voceDemoEnabled, voiceDemoBase, voiceUatBase, vozUatEnabled, type VoiceBase } from './voicePilot'

function Colloquio({caseId, base}: {caseId: string; base: VoiceBase}) {
  const [status, setStatus] = useState('Microfono spento')
  const [reply, setReply] = useState('')
  const [phase, setPhase] = useState<'idle'|'opening'|'listening'>('idle')
  const controller = useRef<ReturnType<typeof preparaColloquio> | null>(null)

  useEffect(() => {
    const close = () => { controller.current?.stop(); controller.current = null }
    const hide = () => { close(); setPhase('idle'); setStatus('Microfono spento'); setReply('') }
    const visibility = () => { if (document.visibilityState === 'hidden') hide() }
    window.addEventListener('pagehide', hide)
    document.addEventListener('visibilitychange', visibility)
    return () => {
      window.removeEventListener('pagehide', hide)
      document.removeEventListener('visibilitychange', visibility)
      close()
    }
  }, [])

  async function toggle() {
    if (controller.current) {
      controller.current.stop()
      controller.current = null
      setPhase('idle')
      setStatus('Microfono spento')
      setReply('')
      return
    }
    const next = preparaColloquio(caseId, {status:setStatus,answer:setReply}, base)
    controller.current = next
    setPhase('opening')
    setStatus('Apro il microfono…')
    const started = await next.start()
    if (controller.current !== next) return
    if (!started) controller.current = null
    setPhase(started ? 'listening' : 'idle')
  }

  return <section aria-label="Colloquio vocale di prova">
    {base === voiceDemoBase ? <p>Prova riservata con un fascicolo dimostrativo. Puoi chiedere dell’udienza o della PEC.</p> : null}
    <button type="button" className="iu-button iu-button--secondary" onClick={() => { void toggle() }}>
      {phase === 'idle' ? (base === voiceDemoBase ? 'Prova vocale riservata' : 'Parla con Lex') : 'Termina colloquio'}
    </button>
    <p role="status">{status}</p>
    {reply ? <p>{reply}</p> : null}
  </section>
}

export function LexVoicePilot({caseId, demo = false}: {caseId: string; demo?: boolean}) {
  const base = demo ? voiceDemoBase : voiceUatBase
  const [availableCase, setAvailableCase] = useState('')
  useEffect(() => {
    setAvailableCase('')
    if (!caseId || !(demo ? voceDemoEnabled() : vozUatEnabled())) return
    const attempt = new AbortController()
    void fetch(base + '/stato?case=' + encodeURIComponent(caseId), {
      cache: 'no-store', credentials: 'same-origin', signal: attempt.signal
    }).then(async (response) => {
      if (!response.ok) return
      const result = await response.json()
      if (!attempt.signal.aborted && result?.available === true) setAvailableCase(caseId)
    }).catch(() => {})
    return () => attempt.abort()
  }, [base, caseId, demo])
  return caseId && availableCase === caseId ? <Colloquio key={caseId} caseId={caseId} base={base}/> : null
}
