import { useEffect, useRef, useState } from 'react'
import { preparaColloquio, vozUatEnabled } from './voicePilot'

function Colloquio({caseId}: {caseId: string}) {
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
    const next = preparaColloquio(caseId, {status:setStatus,answer:setReply})
    controller.current = next
    setPhase('opening')
    setStatus('Apro il microfono…')
    const started = await next.start()
    if (controller.current !== next) return
    if (!started) controller.current = null
    setPhase(started ? 'listening' : 'idle')
  }

  return <section aria-label="Colloquio vocale di prova">
    <button type="button" className="iu-button iu-button--secondary" onClick={() => { void toggle() }}>
      {phase === 'idle' ? 'Parla con Lex' : 'Termina colloquio'}
    </button>
    <p role="status">{status}</p>
    {reply ? <p>{reply}</p> : null}
  </section>
}

export function LexVoicePilot({caseId}: {caseId: string}) {
  return caseId && vozUatEnabled() ? <Colloquio key={caseId} caseId={caseId}/> : null
}
