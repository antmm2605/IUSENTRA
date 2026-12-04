import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { filterStudioNavigation, rispondiDalMenu } from '../../frontend/src/studioNavigation.ts'
import { interpretaAppuntamentoLex } from '../../frontend/src/agendaLex.ts'
import { interpretaAnagraficaLex } from '../../frontend/src/anagraficaLex.ts'
import { bozzeScadenzaLex, interpretaScadenzaLex, preparaScadenzaLex } from '../../frontend/src/scadenzaLex.ts'
import { interpretaTimesheetLex } from '../../frontend/src/timesheetLex.ts'
const items = [
  { label: 'Prima nota e contabilità', href: '/prima-nota', group: 'gestione', keywords: 'entrate uscite movimenti' },
  { label: 'Redazione Atti', href: '/redazione-atti', group: 'documenti', keywords: 'ricorso memoria modelli' },
  { label: 'Parcelle e Fatture', href: '/fatturazione/', group: 'gestione' },
]
test('ricerca locale per etichetta, accenti e parole operative', () => {
  assert.equal(filterStudioNavigation(items, 'CONTABILITA')[0].href, '/prima-nota')
  assert.equal(filterStudioNavigation(items, 'memoria')[0].href, '/redazione-atti')
  assert.equal(filterStudioNavigation(items, 'atti redazione')[0].href, '/redazione-atti')
  assert.equal(filterStudioNavigation(items, 'fatture')[0].href, '/fatturazione/')
  assert.equal(filterStudioNavigation(items, 'uscite')[0].href, '/prima-nota')
})
test('il filtro conserva ordine e perimetro dei soli collegamenti già autorizzati', () => {
  const before = structuredClone(items)
  assert.deepEqual(filterStudioNavigation(items, ''), items)
  assert.deepEqual(filterStudioNavigation(items, 'inesistente'), [])
  assert.deepEqual(filterStudioNavigation(items, 'Lex'), [])
  assert.deepEqual(items, before)
})


test('ricerca comune comprende fascicoli, PEC, agenda e impostazioni già autorizzati', () => {
  const authorized = [
    ...items,
    { label: 'Nuovo Fascicolo', href: '/fascicoli/nuovo' },
    { label: 'Email PEC', href: '/email/' },
    { label: 'Agenda', href: '/agenda' },
    { label: 'Impostazioni', href: '/impostazioni' },
  ]
  for (const [query, href] of [['fascicolo', '/fascicoli/nuovo'], ['PEC', '/email/'], ['agenda', '/agenda'], ['impostazioni', '/impostazioni']]) {
    assert.equal(filterStudioNavigation(authorized, query)[0].href, href)
  }
  assert.equal(filterStudioNavigation(authorized, 'utenti amministrazione').length, 0)
  assert.deepEqual(filterStudioNavigation(authorized, ''), authorized)
})

test('Lex localizza tutte le voci e il loro percorso, anche con menu chiuso', () => {
  const principali = [{ label: 'Panoramica', href: '/' }, { label: 'Oggi', href: '/oggi' }]
  const sezioni = [
    { label: 'Agenda', items: [{ label: 'Calendario', href: '/agenda' }, { label: 'Nuovo Appuntamento', href: '/agenda/nuovo' }] },
    { label: 'Gestione e strumenti', items },
  ]
  const menu = rispondiDalMenu('Mostrami il menu e sottomenu', principali, sezioni)
  for (const voce of [...principali, ...sezioni.flatMap(sezione => sezione.items)]) {
    assert.ok(menu.includes(`[${voce.label}](${voce.href})`))
  }
  const sottomenu = rispondiDalMenu('Elenca i sottomenu della Agenda', principali, sezioni)
  assert.match(sottomenu, /\[Calendario\]/)
  assert.doesNotMatch(sottomenu, /Prima nota|Panoramica/)
  assert.match(rispondiDalMenu('Mostra il sottomenu Agenda', principali, sezioni), /Nuovo Appuntamento/)
  const documenti = rispondiDalMenu('Mostra il sottomenu Gestione e strumenti › Documenti e atti', principali, sezioni)
  assert.match(documenti, /Redazione Atti/)
  assert.doesNotMatch(documenti, /Prima nota/)
  assert.match(rispondiDalMenu('Dove trovo il Nuovo Appuntamento?', principali, sezioni), /Agenda › \[Nuovo Appuntamento\]\(\/agenda\/nuovo\)/)
  assert.match(rispondiDalMenu('Mostra il menu Gestione e strumenti', principali, sezioni), /Gestione e strumenti › Documenti e atti › \[Redazione Atti\]/)
  assert.match(rispondiDalMenu('Cerca nel menu uscite', principali, sezioni), /contabilità\]\(\/prima-nota\)/)
  assert.equal(rispondiDalMenu('Apri Utenti', principali, sezioni), null)
  assert.equal(rispondiDalMenu('Calcola i termini prima della memoria', principali, sezioni), null)
})

test('Lex descrive le operazioni del modulo e conserva i collegamenti dichiarati', () => {
  const sections = [{ label: 'Agenda', items: [{ label: 'Calendario', href: '/agenda' }] }]
  const details = () => ({
    description: 'Consulta gli impegni per periodo.',
    operations: [{ label: 'Importa un calendario', description: 'Carica un calendario.', href: '/agenda/importa' }],
  })
  const answer = rispondiDalMenu('Cosa posso fare in Agenda?', [], sections, details)
  assert.match(answer, /Consulta gli impegni per periodo/)
  assert.match(answer, /\[Importa un calendario\]\(\/agenda\/importa\)/)
  assert.equal(rispondiDalMenu('Come funziona il termine per il deposito?', [], sections, details), null)
  assert.match(rispondiDalMenu('Cerca una funzione importa calendario', [], sections, details),
    /Agenda › Calendario › \[Importa un calendario\]\(\/agenda\/importa\)/)
  assert.match(rispondiDalMenu('Trova la funzione prima nota', [], [{ label: 'Gestione e strumenti', items }]),
    /Gestione e strumenti › Gestione e contabilità › \[Prima nota e contabilità\]/)
  assert.match(rispondiDalMenu('Cerca una funzione utenti', [], sections, details),
    /Non ho trovato una funzione/)

})

test('Lex prepara soltanto appuntamenti con data, ora e durata compatibili con Agenda', () => {
  assert.deepEqual(interpretaAppuntamentoLex('Prepara una udienza “Riunione” il 15/01/2027 alle 9:05 per 45 minuti.'), {
    titolo: 'Riunione', tipo: 'UDIENZA', data: '2027-01-15', ora: '09:05', durata: '45',
  })
  assert.match(interpretaAppuntamentoLex('Crea un appuntamento “Riunione” il 31/02/2027 alle 10:30'), /non sono validi/)
  assert.match(interpretaAppuntamentoLex('Crea un appuntamento “Riunione” il 15/01/2027 alle 10:30 per 46 minuti'), /5 minuti/)
  assert.match(interpretaAppuntamentoLex('Crea un appuntamento'), /Indica titolo/)
  assert.equal(interpretaAppuntamentoLex('Come modifico un appuntamento?'), null)
})

test('la scadenza manuale in Lex richiede una data valida e lascia il calcolo ai motori dei termini', () => {
  assert.deepEqual(interpretaScadenzaLex('Prepara una scadenza “Verifica documenti” per il 20/01/2027.'), {
    titolo: 'Verifica documenti', data: '2027-01-20',
  })
  assert.match(interpretaScadenzaLex('Registra una scadenza “Verifica documenti” il 29/02/2027'), /non è valida/)
  assert.match(interpretaScadenzaLex('Prepara una scadenza “Verifica documenti” domani'), /data esplicita/)
  assert.equal(interpretaScadenzaLex('Calcola il termine per appello dalla notifica del 20/01/2027'), null)
})

test('la bozza di scadenza è legata a studio, utente e permesso', () => {
  const contesto = { user: { id: 'a' }, tenant: { slug: 'studio-a' }, permissions: ['scadenziario.leggi'] }
  const elementi = new Map()
  const storage = {
    getItem: key => elementi.get(key) ?? null,
    setItem: (key, value) => elementi.set(key, value),
    removeItem: key => elementi.delete(key),
  }
  globalThis.document = { getElementById: () => ({ textContent: JSON.stringify(contesto) }) }
  globalThis.sessionStorage = storage
  try {
    const domanda = 'Crea una scadenza “Verifica documenti” il 20/01/2027'
    assert.match(preparaScadenzaLex(domanda), /profilo attivo non può/)
    assert.equal(elementi.size, 0)
    contesto.permissions.push('scadenziario.scrivi')
    const risposta = preparaScadenzaLex(domanda)
    const [, id] = /bozza_lex=([a-f0-9-]{36})/.exec(risposta)
    assert.doesNotMatch(risposta, /Verifica documenti/)
    assert.equal(bozzeScadenzaLex.leggi(id)?.data, '2027-01-20')
    contesto.tenant.slug = 'studio-b'
    assert.equal(bozzeScadenzaLex.leggi(id), null)
    contesto.tenant.slug = 'studio-a'
    contesto.user.id = 'b'
    assert.equal(bozzeScadenzaLex.leggi(id), null)
    contesto.user.id = 'a'
    bozzeScadenzaLex.rimuovi(id)
    assert.equal(bozzeScadenzaLex.leggi(id), null)
  } finally {
    delete globalThis.sessionStorage
    delete globalThis.document
  }
})

test('Lex tiene distinte anagrafica cliente e soggetti processuali', () => {
  assert.deepEqual(interpretaAnagraficaLex('Prepara un cliente nome “Mario” cognome “Rossi”'), {
    area: 'cliente', campi: { tipo: 'PERSONA_FISICA', nome: 'Mario', cognome: 'Rossi' },
  })
  assert.deepEqual(interpretaAnagraficaLex('Prepara un cliente ragione sociale “Società Esempio”'), {
    area: 'cliente', campi: { tipo: 'PERSONA_GIURIDICA', ragione_sociale: 'Società Esempio' },
  })
  assert.deepEqual(interpretaAnagraficaLex('Prepara un soggetto nome “Elena” cognome “Verdi” ruolo testimone'), {
    area: 'soggetto', campi: { tipo: 'PERSONA_FISICA', nome: 'Elena', cognome: 'Verdi', qualifica: 'TESTIMONE' },
  })
  assert.match(interpretaAnagraficaLex('Prepara un soggetto nome “Elena” cognome “Verdi”'), /Indica il ruolo/)
  assert.equal(interpretaAnagraficaLex('Genera una procura alle liti per Mario Rossi'), null)
  assert.equal(interpretaAnagraficaLex('Aggiungi soggetto PDP Elena Verdi come Persona offesa nel fascicolo 123'), null)
})

test('Lex prepara una registrazione con data, durata e fatturabilità esplicite', () => {
  assert.deepEqual(interpretaTimesheetLex('Registra 75 minuti per “Esame contratto” il 20/11/2026 non fatturabile'), {
    descrizione: 'Esame contratto', minuti: 75, data: '2026-11-20', fatturabile: false,
  })
  assert.match(interpretaTimesheetLex('Registra 20 minuti per “Verifica” il 31/11/2026'), /data indicata non è valida/)
  assert.equal(interpretaTimesheetLex('Mostrami le ore lavorate'), null)
})

test('Lex mostra esempi diretti compatibili con i permessi e separati dai collegamenti del modulo', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const permessi = new Set(['agenda.leggi'])
  const esempi = () => esempiLexPerModulo('/agenda', permesso => permessi.has(permesso))
  const sezioni = [{ label: 'Agenda', items: [{ label: 'Calendario', href: '/agenda' }] }]
  const descrivi = () => ({ description: 'Consulta Agenda.', chatExamples: esempi() })
  const lettura = rispondiDalMenu('Cosa posso fare in Agenda?', [], sezioni, descrivi)
  assert.match(lettura, /Esempi da scrivere a Lex/)
  assert.match(lettura, /Mostra i dettagli dell’appuntamento/)
  assert.doesNotMatch(lettura, /Sposta l’appuntamento|Elimina l’appuntamento/)
  permessi.add('agenda.scrivi')
  assert.match(rispondiDalMenu('Cosa posso fare in Agenda?', [], sezioni, descrivi), /Sposta l’appuntamento/)
  assert.doesNotMatch(rispondiDalMenu('Cosa posso fare in Agenda?', [], sezioni, descrivi), /Elimina l’appuntamento/)
  assert.deepEqual(esempiLexPerModulo('/audit', () => false), [])
  assert.equal(esempiLexPerModulo('/audit?azione=privacy.registro.nuovo', permesso => permesso === 'audit.leggi').length, 3)
  const privacySoloLettura = esempiLexPerModulo('/privacy/registro/', permesso => permesso === 'utenti.leggi')
  assert.equal(privacySoloLettura.length, 5)
  assert.ok(privacySoloLettura.some(esempio => esempio.endsWith("extra UE")))
  assert.ok(privacySoloLettura.every(esempio => esempio.startsWith('Mostra')))
  assert.equal(esempiLexPerModulo('/privacy/registro', permesso => permesso === 'admin.configura').length, 0)
  const privacyCompleto = esempiLexPerModulo('/privacy/registro', () => true)
  assert.equal(privacyCompleto.length, 8)
  assert.ok(privacyCompleto.some(esempio => esempio.startsWith('Modifica il trattamento privacy ID')))
  assert.deepEqual(esempiLexPerModulo('/modulo-inesistente', () => true), [])
})

test('Lex espone nel sottomenu Profili i comandi consentiti al profilo attivo', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const permessi = new Set(['utenti.leggi'])
  const sezioni = [{ label: 'Gestione e strumenti', items: [{ label: 'Profili e Permessi', href: '/profili' }] }]
  const descrivi = () => ({ chatExamples: esempiLexPerModulo('/profili', permesso => permessi.has(permesso)) })
  const aiuto = () => rispondiDalMenu('Cosa posso fare in Profili e Permessi?', [], sezioni, descrivi)
  assert.match(aiuto(), /Quali ruoli hanno il permesso fascicoli\.scrivi/)
  assert.doesNotMatch(aiuto(), /Concedi il permesso|Nega il permesso|Ripristina il permesso/)
  permessi.add('utenti.scrivi')
  assert.match(aiuto(), /Nega il permesso/)
  assert.doesNotMatch(aiuto(), /Concedi il permesso/)
  permessi.add('fascicoli.scrivi')
  assert.match(aiuto(), /Concedi il permesso/)
  assert.match(aiuto(), /Ripristina il permesso/)
})

test('Lex rende reperibili la ricerca degli uffici e la sintesi della sentenza', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const uffici = esempiLexPerModulo('/tribunali', () => false)
  assert.equal(uffici.length, 2)
  assert.match(uffici[1], /ufficio giudiziario codice/)
  assert.match(uffici[0], /nome, codice o PEC/)
  assert.match(esempiLexPerModulo('/tribunali', p => p === 'utenti.leggi').join('\n'), /Aggiorna l’elenco/)
  assert.deepEqual(esempiLexPerModulo('/fascicoli', () => false), [])
  const lettura = esempiLexPerModulo('/fascicoli', p => p === 'fascicoli.leggi').join('\n')
  assert.match(lettura, /sintesi della sentenza.*ufficio giudiziario/)
  assert.match(lettura, /Elenca le sentenze archiviate del fascicolo ID/)
  assert.doesNotMatch(lettura, /Elenca le sentenze allegate/)
  const conMessaggi = esempiLexPerModulo('/fascicoli', p => ['fascicoli.leggi', 'messaggi.leggi'].includes(p))
  assert.ok(conMessaggi.some(comando => comando.startsWith('Elenca le sentenze allegate del fascicolo ID')))
  assert.ok(esempiLexPerModulo('/polisWeb/', p => p === 'fascicoli.leggi')
    .some(comando => comando.startsWith('Elenca le sentenze da acquisire del fascicolo ID')))
})

test('Lex mostra la procura per partita IVA e riserva il salvataggio ai profili autorizzati', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const permessi = new Set(['clienti.leggi', 'fascicoli.leggi'])
  const esempi = href => esempiLexPerModulo(href, permesso => permessi.has(permesso))
  assert.match(esempi('/clienti').join('\n'), /procura.*con partita IVA/)
  assert.match(esempi('/fascicoli').join('\n'), /Elenca le bozze di procura/)
  assert.doesNotMatch(esempi('/fascicoli').join('\n'), /Salva la bozza di procura/)
  permessi.add('fascicoli.scrivi')
  assert.match(esempi('/fascicoli').join('\n'), /Salva la bozza di procura/)
})

test('l’aiuto CRM richiede la scrittura per registrare o convertire un contatto', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const permessi = new Set(['clienti.leggi'])
  const esempi = () => esempiLexPerModulo('/crm', permesso => permessi.has(permesso))
  assert.match(esempi().join('\n'), /riscontri dei conflitti/)
  assert.match(esempi().join('\n'), /stato NUOVO per nome/)
  assert.match(esempi().join('\n'), /del cliente ID/)
  assert.ok(esempi().every(testo => testo.startsWith('Mostra')))
  assert.doesNotMatch(esempi().join('\n'), /Registra|Converti|Verifica i conflitti/)
  const primaNota = esempiLexPerModulo('/prima-nota', p => p === 'fatturazione.leggi').join('\n')
  assert.match(primaNota, /movimenti da riconciliare/)
  assert.match(primaNota, /riga dell’estratto conto ID/)
  assert.doesNotMatch(primaNota, /Riconcilia le parcelle pagate/)
  permessi.add('clienti.scrivi')
  assert.match(esempi().join('\n'), /Converti l’incarico in arrivo/)
})

test('l’aiuto Contratti espone consultazione, compilazione e archiviazione secondo i permessi', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const permessi = new Set(['fascicoli.leggi'])
  const esempi = () => esempiLexPerModulo('/contratti', permesso => permessi.has(permesso))
  assert.equal(esempi().length, 4)
  assert.ok(esempi().every(testo => testo.startsWith('Mostra')))
  permessi.add('fascicoli.scrivi')
  assert.match(esempi().join('\n'), /Rispondi al questionario/)
  assert.match(esempi().join('\n'), /Salva la bozza della pratica contrattuale/)
})

test('Lex rende reperibili lavorazione, calcolatore, ricerca e backup secondo i permessi', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const agenda = esempiLexPerModulo('/agenda', permesso => permesso === 'agenda.leggi')
  assert.ok(agenda.some(testo => testo.includes('lavorazione')))
  const calcolatore = esempiLexPerModulo('/scadenziario/calcola-termini', permesso => permesso === 'scadenziario.leggi')
  assert.ok(calcolatore.some(testo => testo.includes('storico dei calcoli')))
  assert.ok(!calcolatore.some(testo => testo.includes('Crea la scadenza')))
  const backup = esempiLexPerModulo('/impostazioni?tab=backup', permesso => permesso === 'backup.leggi')
  assert.ok(backup.some(testo => testo.includes('ultimo backup')))
  assert.ok(!backup.some(testo => testo.includes('Abilita')))
  const ricerca = esempiLexPerModulo('/global-search', permesso => permesso === 'fascicoli.leggi')
  assert.ok(ricerca.some(testo => testo.includes('suggerimenti')))
  assert.ok(!ricerca.some(testo => testo.includes('Reindicizza')))
})

test('la ricerca delle funzioni trova i comandi Lex dei moduli visibili secondo i permessi', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const principale = [{ label: 'Recupero crediti in serie', href: '/recupero-crediti' }]
  const descrivi = permessi => href => ({
    description: '',
    chatExamples: esempiLexPerModulo(href, permesso => permessi.includes(permesso)),
  })
  const lettura = rispondiDalMenu('Cerca una funzione conteggio', principale, [], descrivi(['fascicoli.leggi']))
  assert.match(lettura, /Calcola il conteggio della posizione/)
  const negata = rispondiDalMenu('Cerca una funzione importa CSV', principale, [], descrivi(['fascicoli.leggi']))
  assert.doesNotMatch(negata, /Importa il CSV/)
  const scrittura = rispondiDalMenu('Cerca una funzione importa CSV', principale, [],
    descrivi(['fascicoli.leggi', 'fascicoli.scrivi', 'clienti.leggi']))
  assert.match(scrittura, /Importa il CSV di recupero crediti/)
})

test('il filtro laterale trova il modulo per i comandi Lex disponibili al profilo', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const visibili = [{ label: 'Recupero crediti in serie', href: '/recupero-crediti' }]
  const conPermessi = permessi => href => esempiLexPerModulo(href, permesso => permessi.includes(permesso))
  assert.deepEqual(filterStudioNavigation(visibili, 'conteggio posizione', conPermessi(['fascicoli.leggi'])), visibili)
  assert.deepEqual(filterStudioNavigation(visibili, 'importa CSV', conPermessi(['fascicoli.leggi'])), [])
  assert.deepEqual(filterStudioNavigation(visibili, 'importa CSV',
    conPermessi(['fascicoli.leggi', 'fascicoli.scrivi', 'clienti.leggi'])), visibili)
  assert.deepEqual(filterStudioNavigation([], 'importa CSV', conPermessi(['fascicoli.leggi'])), [])
})

test('il modulo rapido lascia al server le registrazioni avanzate di ore lavorate', () => {
  for (const domanda of [
    'Registra 75 minuti per "Revisione" il 03/12/2026; tariffa oraria 125,50; note Prima revisione',
    'Registra 75 minuti per "Revisione" il 03/12/2026; cliente Marco Moscato',
    'Aggiungi 25 minuti per "Revisione" nel fascicolo id F01',
    'Registra 75 minuti per "Revisione" il 2026-12-03',
  ]) {
    assert.equal(interpretaTimesheetLex(domanda), null)
  }
  assert.equal(interpretaTimesheetLex('Registra 75 minuti per "Nota; revisione" il 03/12/2026')?.descrizione,
    'Nota; revisione')
})

test('il menu espone consultazione e pulizia delle condivisioni secondo i permessi', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const voci = [{ label: 'Cartelle Condivise', href: '/cartelle-condivise' }]
  const descrivi = (...permessi) => href => ({
    description: '',
    chatExamples: esempiLexPerModulo(href, permesso => permessi.includes(permesso)),
  })
  assert.match(rispondiDalMenu('Cerca una funzione accessi in scadenza', voci, [], descrivi()), /Mostra gli accessi in scadenza/)
  assert.doesNotMatch(rispondiDalMenu('Cerca una funzione link temporanei', voci, [], descrivi()), /Mostra i link/)
  assert.match(rispondiDalMenu('Cerca una funzione link temporanei', voci, [], descrivi('clienti.leggi')), /Mostra i link temporanei attivi/)
  assert.doesNotMatch(rispondiDalMenu('Come funziona Cartelle Condivise', voci, [], descrivi()), /Pulisci le condivisioni/)
  assert.match(rispondiDalMenu('Come funziona Cartelle Condivise', voci, [], descrivi('utenti.scrivi')), /Pulisci le condivisioni scadute/)
})

test('il sottomenu PolisWeb rende reperibile la verifica di fascicolo e sentenza', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const voci = [{ label: 'Civile: PolisWeb e PST', href: '/polisWeb' }]
  const descrivi = (...permessi) => href => ({
    description: '',
    chatExamples: esempiLexPerModulo(href, permesso => permessi.includes(permesso)),
  })
  const telematico = descrivi('telematico.leggi')
  assert.deepEqual(telematico('/polisWeb').chatExamples, [])
  const lettura = descrivi('telematico.leggi', 'fascicoli.leggi')
  assert.match(rispondiDalMenu('Cerca una funzione verifica sentenza', voci, [], lettura), /documento ID.*sentenza archiviata/)
  assert.match(lettura('/polisweb/').chatExamples.join('\n'), /stato del registro di cancelleria/)
  assert.ok(lettura('/polisweb/').chatExamples.includes('Verifica la sentenza del fascicolo «{titolo}» con PolisWeb'))
  assert.ok(lettura('/fascicoli').chatExamples.includes('Scarica la sentenza del fascicolo numero {numero interno}'))
  const conScadenze = descrivi('fascicoli.leggi', 'scadenziario.leggi')
  assert.ok(conScadenze('/scadenziario').chatExamples.includes('Mostra tutte le scadenze del fascicolo «{titolo}» dal {data} al {data}'))
  assert.doesNotMatch(descrivi('scadenziario.leggi')('/scadenziario').chatExamples.join('\n'), /scadenze del fascicolo/)
  assert.match(rispondiDalMenu('Cerca una funzione eventi registro', voci, [], lettura), /Mostra gli eventi del registro/)
  assert.match(rispondiDalMenu('Cerca una funzione variazioni registro', voci, [], lettura), /Mostra le variazioni dal registro/)
  assert.doesNotMatch(lettura('/polisWeb').chatExamples.join('\n'), /Aggiorna/)
  const scrittura = descrivi('telematico.leggi', 'fascicoli.leggi', 'fascicoli.scrivi')
  assert.match(scrittura('/polisWeb').chatExamples.join('\n'), /Aggiorna il fascicolo/)

  const ptt = [{ label: 'Tributario: PTT', href: '/sigit' }]
  assert.match(rispondiDalMenu('Cerca una funzione deposito PTT ID', ptt, [], lettura), /Mostra il deposito PTT ID/)
  assert.match(rispondiDalMenu('Cerca una funzione deposito SIGIT ricevuta', ptt, [], lettura), /Leggi il dettaglio del deposito SIGIT ricevuta/)
  assert.deepEqual(telematico('/sigit').chatExamples, [])
  const pat = [{ label: 'Amministrativo: PAT (TAR)', href: '/pat' }]
  assert.match(rispondiDalMenu('Cerca una funzione dettaglio deposito identificativo Formweb', pat, [], lettura), /Mostra il dettaglio del deposito Formweb identificativo/)
  assert.deepEqual(telematico('/pat').chatExamples, [])
})


test('il menu Comunicazioni distingue consultazione e composizione secondo i permessi', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const voci = [
    { label: 'Email PEC', href: '/email/' },
    { label: 'Email ordinaria', href: '/email-ordinaria/' },
    { label: 'Nuovo SMS o WhatsApp', href: '/messaggi/nuovo' },
  ]
  const descrivi = (...permessi) => href => ({
    description: '',
    chatExamples: esempiLexPerModulo(href, permesso => permessi.includes(permesso)),
  })
  const lettura = descrivi('messaggi.leggi')
  assert.match(rispondiDalMenu('Cerca una funzione PEC mittente', voci, [], lettura), /Cerca PEC per mittente/)
  assert.match(rispondiDalMenu('Cerca una funzione sincronizza email ordinaria', voci, [], lettura), /Sincronizza la casella email ordinaria/)
  assert.deepEqual(lettura('/messaggi/nuovo').chatExamples, [])
  assert.match(descrivi('messaggi.scrivi')('/messaggi/nuovo').chatExamples.join('\n'), /Prepara WhatsApp/)
})


test('i suggerimenti del menu rispettano i permessi di configurazione', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  assert.deepEqual(esempiLexPerModulo('/impostazioni/calendario', () => false), [])
  assert.deepEqual(esempiLexPerModulo('/sito-studio/builder', () => false), [])
  assert.ok(esempiLexPerModulo('/sito-studio/contatti', p => p === 'admin.configura')
    .some(testo => testo.includes('richieste arrivate')))
})


test('gli esempi di Lex seguono la scheda delle impostazioni richiesta', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const senzaPermessi = () => false
  const notifiche = esempiLexPerModulo('/Impostazioni/?origine=lex&tab=NOTIFICHE#riepilogo', senzaPermessi)
  assert.ok(notifiche.includes('Mostra le impostazioni delle notifiche'))
  assert.ok(notifiche.includes('Mostra i miei avvisi operativi'))
  assert.ok(notifiche.includes('Attiva le notifiche su questo dispositivo'))
  assert.ok(!notifiche.includes('Mostra il registro delle notifiche WhatsApp'))
  assert.ok(esempiLexPerModulo('/impostazioni?tab=notifiche', p => p === 'admin.configura')
    .includes('Mostra il registro delle notifiche WhatsApp'))
  assert.ok(esempiLexPerModulo('/impostazioni?tab=notifiche', p => ['agenda.leggi', 'messaggi.leggi'].includes(p))
    .includes('Mostra i promemoria WhatsApp di domani'))
  assert.ok(esempiLexPerModulo('/impostazioni/?tab=pagamenti&origine=lex', senzaPermessi)
    .includes('Mostra le impostazioni dei pagamenti'))
  assert.ok(esempiLexPerModulo('/impostazioni?tab=ignota', senzaPermessi)
    .includes('Mostra il riepilogo delle impostazioni dello studio'))
})

test('Lex apre il riscontro PolisWeb dai suggerimenti del fascicolo e della chat operativa', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const verificaSentenza = 'Verifica la sentenza del cliente {cliente} RG {numero}/{anno} presso {ufficio giudiziario} con PolisWeb'
  const utenteLex = permesso => ['ai.usa', 'clienti.leggi', 'fascicoli.leggi'].includes(permesso)
  assert.ok(esempiLexPerModulo('/lex-operativo', utenteLex).includes(verificaSentenza))
  assert.ok(esempiLexPerModulo('/fascicoli', permesso => permesso === 'fascicoli.leggi').includes(verificaSentenza))
  assert.ok(!esempiLexPerModulo('/lex-operativo', permesso => permesso === 'ai.usa').includes(verificaSentenza))
})

test('il menu trova le operazioni di mediazione e la lettura delle caselle con i permessi corretti', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const solaLettura = permesso => permesso === 'fascicoli.leggi'
  const scrittura = permesso => ['fascicoli.leggi', 'fascicoli.scrivi'].includes(permesso)
  const letturaClienti = permesso => scrittura(permesso) || permesso === 'clienti.leggi'
  assert.ok(esempiLexPerModulo('/fascicoli', solaLettura).some(voce => voce.includes('procedimenti di mediazione')))
  assert.ok(!esempiLexPerModulo('/fascicoli', solaLettura).some(voce => voce.startsWith('Registra il deposito effettivo')))
  assert.ok(esempiLexPerModulo('/fascicoli', scrittura).some(voce => voce.startsWith('Registra il deposito effettivo')))
  assert.ok(!esempiLexPerModulo('/fascicoli', scrittura).some(voce => voce.includes('come aderente alla mediazione')))
  assert.ok(esempiLexPerModulo('/fascicoli', letturaClienti).some(voce => voce.includes('come aderente alla mediazione')))
  const leggiPosta = permesso => permesso === 'messaggi.leggi'
  assert.ok(esempiLexPerModulo('/email/', leggiPosta).includes('Leggi la PEC con oggetto “{oggetto}”'))
  assert.ok(esempiLexPerModulo('/email-ordinaria', leggiPosta).includes('Leggi l’email ordinaria con oggetto “{oggetto}”'))
  const sezioni = [{ label: 'Fascicoli', items: [{ label: 'Elenco fascicoli', href: '/fascicoli' }] }]
  const descrivi = permessi => href => ({ description: '', chatExamples: esempiLexPerModulo(href, permessi) })
  const domanda = 'Cerca una funzione deposito effettivo mediazione'
  assert.match(rispondiDalMenu(domanda, [], sezioni, descrivi(solaLettura)), /Non ho trovato una funzione/)
  assert.match(rispondiDalMenu(domanda, [], sezioni, descrivi(scrittura)), /Elenco fascicoli.*Registra il deposito effettivo/)
})

test('Lex elenca e ritrova ogni voce del menu reale con la sezione corrispondente', async () => {
  const { esempiLexPerModulo } = await import('../../frontend/src/studioLexExamples.ts')
  const sorgente = readFileSync(new URL('../../frontend/src/App.tsx', import.meta.url), 'utf8')
  const dichiarazioni = sorgente.slice(sorgente.indexOf('const studioNav:'), sorgente.indexOf('function normaliseRoutePath'))
  const voci = blocco => Array.from(
    blocco.matchAll(/\blabel: '([^']+)'.*?\bhref: '([^']+)'/g),
    ([, label, href]) => ({ label, href }),
  )
  const inizioPrincipali = dichiarazioni.indexOf('const primaryNav:')
  const inizioSezioni = dichiarazioni.indexOf('const navSections:')
  const principali = voci(dichiarazioni.slice(inizioPrincipali, inizioSezioni))
  const sezioni = Array.from(
    dichiarazioni.slice(inizioSezioni).matchAll(/^  \{\n    id: '[^']+',\n    label: '([^']+)',([\s\S]*?)^  \}/gm),
    ([, label, blocco]) => ({ label, items: blocco.includes('items: studioNav') ? voci(dichiarazioni.slice(0, inizioPrincipali)) : voci(blocco) }),
  ).filter(sezione => sezione.items.length)

  assert.deepEqual(principali.map(voce => voce.href), ['/', '/oggi', '/workspace-intelligente', '/global-search', '/timesheet'])
  assert.ok(sezioni.length >= 10)
  const hrefOrdinati = elementi => elementi.map(voce => voce.href).sort()
  const vociMenu = [...principali, ...sezioni.flatMap(sezione => sezione.items)]
  assert.ok(vociMenu.length >= 60)
  assert.deepEqual(hrefOrdinati(vociMenu), hrefOrdinati(voci(dichiarazioni)))
  const descrivi = href => ({ description: '', chatExamples: esempiLexPerModulo(href, () => true) })
  for (const voce of vociMenu) {
    const esempi = descrivi(voce.href).chatExamples
    assert.ok(esempi.length, `Mancano esempi per ${voce.href}`)
    const descrizione = rispondiDalMenu(`Cosa posso fare in ${voce.label}`, principali, sezioni, descrivi)
    assert.ok(descrizione?.includes(`[${voce.label}](${voce.href})`), voce.href)
    for (const esempio of esempi) assert.ok(descrizione.includes(`«${esempio}»`), voce.href)
  }
  const menu = rispondiDalMenu('Mostra il menu completo', principali, sezioni)
  assert.equal(rispondiDalMenu('Mostrami il menù e i sottomenù', principali, sezioni), menu)
  assert.equal(rispondiDalMenu('Tutte le funzioni del menu', principali, sezioni), menu)
  assert.equal(rispondiDalMenu('Elenca tutti i sottomenù', principali, sezioni), menu)
  for (const voce of principali) assert.ok(menu.includes(`[${voce.label}](${voce.href})`), voce.href)
  for (const sezione of sezioni) {
    const sottomenu = rispondiDalMenu(`Mostra il sottomenu di ${sezione.label}`, principali, sezioni)
    for (const voce of sezione.items) {
      const link = `[${voce.label}](${voce.href})`
      assert.ok(menu.includes(link), voce.href)
      assert.ok(sottomenu.includes(link), voce.href)
      assert.ok(rispondiDalMenu(`Apri ${voce.label}`, principali, sezioni)?.includes(link), voce.href)
    }
  }
})
