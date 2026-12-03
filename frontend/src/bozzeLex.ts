const durataBozza = 30 * 60 * 1000
const idValido = /^[a-f0-9-]{36}$/

export function bozzeLex<T>(area: string, permesso: string) {
  const prefisso = `iusentra.lex.${area}.`
  function proprietario(): string | null {
    const bootstrap = JSON.parse(document.getElementById('iusentra-react-bootstrap')?.textContent || '{}')
    if (!bootstrap.user?.id || !bootstrap.tenant?.slug || !bootstrap.permissions?.includes(permesso)) return null
    return JSON.stringify([String(bootstrap.tenant.slug), String(bootstrap.user.id)])
  }
  return {
    autorizzato: () => Boolean(proprietario()),
    salva(bozza: T): string {
      const utente = proprietario()
      if (!utente) throw new Error('Profilo senza permesso di scrittura.')
      const id = crypto.randomUUID()
      const adesso = Date.now()
      for (const chiave of Object.keys(sessionStorage).filter(chiave => chiave.startsWith(prefisso))) {
        try {
          const precedente = JSON.parse(sessionStorage.getItem(chiave) || 'null')
          if (precedente?.scade > adesso) continue
        } catch {
          // Una bozza illeggibile non deve bloccare la preparazione della successiva.
        }
        sessionStorage.removeItem(chiave)
      }
      sessionStorage.setItem(prefisso + id, JSON.stringify({ proprietario: utente, scade: adesso + durataBozza, bozza }))
      return id
    },
    leggi(id: string): T | null {
      if (!idValido.test(id)) return null
      try {
        const voce = JSON.parse(sessionStorage.getItem(prefisso + id) || 'null')
        const utente = proprietario()
        return utente && voce?.proprietario === utente && voce.scade > Date.now() ? voce.bozza : null
      } catch {
        return null
      }
    },
    rimuovi(id: string): void {
      if (!idValido.test(id)) return
      try {
        sessionStorage.removeItem(prefisso + id)
      } catch {
        // Il salvataggio del modulo è già stato confermato dal server.
      }
    },
  }
}
