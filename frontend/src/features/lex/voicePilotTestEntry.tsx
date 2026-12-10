import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { LexVoicePilot } from './LexVoicePilot'

function App() {
  const [id, setId] = useState('A17')
  return <main>
    <button onClick={() => setId('B24')}>Fascicolo non consultabile</button>
    <button onClick={() => setId('A17')}>Fascicolo Alfa</button>
    <LexVoicePilot caseId={id}/>
  </main>
}

createRoot(document.getElementById('voice-uat-root')!).render(<App/>)
