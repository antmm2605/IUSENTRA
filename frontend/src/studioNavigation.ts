export const STUDIO_NAV_GROUPS = [
  { key: 'gestione', label: 'Gestione e contabilità' },
  { key: 'documenti', label: 'Documenti e atti' },
  { key: 'ricerca', label: 'Ricerca giuridica' },
  { key: 'lex', label: 'Lex, l’assistente' },
] as const

export type StudioNavGroup = typeof STUDIO_NAV_GROUPS[number]['key']

export type StudioNavEntry = { label: string; href: string; group?: string; keywords?: string }

// «Cosa posso fare in Le mie note»: la domanda perde l'articolo, quindi lo perde anche il nome della voce.
function senzaArticolo(value: string): string {
  return value.replace(/^(?:il|la|lo|i|gli|le|l) /, '')
}

function normalized(value: string): string {
  return value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('it').replace(/[^a-z0-9]+/g, ' ').trim()
}

export function filterStudioNavigation<T extends StudioNavEntry>(
  items: readonly T[],
  query: string,
  esempi?: (href: string) => readonly string[],
): T[] {
  const tokens = normalized(query).split(/\s+/).filter(Boolean)
  return items.filter(item => {
    const group = STUDIO_NAV_GROUPS.find(group => group.key === item.group)?.label || ''
    const text = normalized(`${item.label} ${item.href} ${item.keywords || ''} ${group}`)
    const corrisponde = (value: string) => tokens.every(token => value.includes(token))
    return corrisponde(text) || (esempi?.(item.href) || []).some(esempio => corrisponde(normalized(`${text} ${esempio}`)))
  })
}

export type StudioNavSection = { label?: string; items: readonly StudioNavEntry[] }

export type StudioNavDetails = {
  description: string
  operations?: readonly { label: string; description: string; href?: string }[]
  chatExamples?: readonly string[]
}


export function rispondiDalMenu(
  domanda: string,
  principali: readonly StudioNavEntry[],
  sezioni: readonly StudioNavSection[],
  descrivi?: (href: string) => StudioNavDetails | undefined,
): string | null {
  const testo = normalized(domanda)
  const indice = 'Collegamenti principali'
  const percorsi = [
    { label: indice, items: principali },
    ...sezioni,
  ].flatMap(sezione => sezione.items.map(voce => {
    const sottogruppo = STUDIO_NAV_GROUPS.find(gruppo => gruppo.key === voce.group)?.label
    const percorso = [sezione.label, sottogruppo].filter((parte): parte is string => Boolean(parte))
    return { voce, percorso }
  }))
  const riga = ({ voce, percorso }: typeof percorsi[number]) => {
    const etichetta = voce.label.replace(/[\\[\]]/g, '')
    return `- ${percorso.join(' › ')} › [${etichetta}](${voce.href})`
  }
  const indiceCompleto = /^(?:(?:mostra(?:mi)?|elenca|dimmi) )?(?:(?:tutt[ie] )?(?:il|i|le) )?(?:menu(?: principale| completo| di iusentra| e (?:i )?sottomenu)?|sottomenu|funzioni del menu)$/
  if (indiceCompleto.test(testo)) {
    return ['Nel menu IUSENTRA disponibile per questa sessione trovi:', '', ...percorsi.map(riga)].join('\n')
  }
  const sottomenu = /^(?:(?:mostra(?:mi)?|elenca|dimmi) )?(?:(?:tutti )?(?:il|i) )?(?:menu|sottomenu)(?: (?:di|del|della|delle|dei))? (.+)$/.exec(testo)
  if (sottomenu) {
    const chiave = sottomenu[1]
    const voci = percorsi.filter(({ percorso }) =>
      percorso.some((parte, indice) => normalized(parte) === chiave
        || normalized(percorso.slice(0, indice + 1).join(' ')) === chiave),
    )
    if (voci.length) return ['Nel menu IUSENTRA:', '', ...voci.map(riga)].join('\n')
  }
  const funzione = /^(?:cerca(?:mi)?|trova(?:mi)?) (?:una |la )?funzione (.+)$/.exec(testo)
  if (funzione) {
    const parole = funzione[1].split(/\s+/)
    const corrisponde = (value: string) => {
      const indicizzato = normalized(value)
      return parole.every(parola => indicizzato.includes(parola))
    }
    const esiti = percorsi.flatMap(voce => {
      const percorso = [...voce.percorso, voce.voce.label].join(' › ')
      const descrizione = descrivi?.(voce.voce.href)
      const trovato = corrisponde(`${percorso} ${voce.voce.keywords || ''} ${voce.voce.href}`)
      const operazioni = (descrizione?.operations || [])
        .filter(operazione => corrisponde(`${percorso} ${operazione.label} ${operazione.description}`))
        .map(operazione => {
          const label = operazione.label.replace(/[\[\]]/g, '')
          const destinazione = operazione.href ? `[${label}](${operazione.href})` : label
          return `- ${percorso} › ${destinazione}`
        })
      const esempi = (descrizione?.chatExamples || [])
        .filter(esempio => corrisponde(`${percorso} ${esempio}`))
        .map(esempio => `- ${percorso} › «${esempio}»`)
      return [...(trovato ? [riga(voce)] : []), ...operazioni, ...esempi]
    })
    if (!esiti.length) return 'Non ho trovato una funzione corrispondente nei menu disponibili per questa sessione.'
    return ['Funzioni disponibili nel menu IUSENTRA', '', ...new Set(esiti)].join('\n')
  }
  const descrizione = /^(?:cosa (?:posso fare|si puo fare|fa|si fa)|quali (?:funzioni|operazioni) (?:offre|ha|ci sono in)|come funziona) (?:in |nel |nella )?(?:(?:il|la|lo|i|gli|le|l) )?(.+)$/.exec(testo)
  if (descrizione) {
    const chiave = descrizione[1]
    const voci = percorsi.filter(({ voce, percorso }) =>
      [normalized(voce.label), senzaArticolo(normalized(voce.label))].includes(chiave)
        || percorso.some(parte => normalized(parte) === chiave),
    )
    if (!voci.length) return null
    return ['Nel menu IUSENTRA:', ...voci.flatMap(voce => {
      const dettagli = descrivi?.(voce.voce.href)
      const operazioni = dettagli?.operations || []
      const esempi = dettagli?.chatExamples || []
      return [
        '',
        riga(voce),
        ...(dettagli ? [dettagli.description] : []),
        ...operazioni.map(operazione =>
          `- ${operazione.href ? `[${operazione.label}](${operazione.href})` : operazione.label} — ${operazione.description}`),
        ...(esempi.length ? ['', 'Esempi da scrivere a Lex', ...esempi.map(esempio => `- «${esempio}»`)] : []),
      ]
    })].join('\n')
  }
  const ricerca = /^(dove (?:trovo|si trova)|cerca(?:mi)? nel menu|apri|(?:mostra(?:mi)? )?(?:il )?(?:sottomenu di|menu(?: di)?))\s+(?:(?:il|la|le|lo|i|gli|l)\s+)?(.+)$/.exec(testo)
  if (!ricerca) return null
  const chiave = ricerca[2].replace(/\s+(?:nel menu|in iusentra)$/, '')
  const esatti = percorsi.filter(({ voce, percorso }) =>
    [normalized(voce.label), senzaArticolo(normalized(voce.label))].includes(chiave)
      || percorso.some(parte => normalized(parte) === chiave),
  )
  const esiti = esatti.length || ricerca[1] === 'apri'
    ? esatti
    : percorsi.filter(({ voce }) => filterStudioNavigation([voce], chiave).length)
  if (!esiti.length) return null
  return ['Nel menu IUSENTRA:', '', ...esiti.map(riga)].join('\n')
}
