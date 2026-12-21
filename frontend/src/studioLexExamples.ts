type Esempio = {
  testo: string
  permessi: readonly string[]
  almenoUnGruppo?: readonly (readonly string[])[]
}

const agenda = ['agenda.leggi']
const scriveAgenda = [...agenda, 'agenda.scrivi']
const scadenze = ['scadenziario.leggi']
const scriveScadenze = [...scadenze, 'scadenziario.scrivi']
const fascicoli = ['fascicoli.leggi']
const pianoGiorno = [...agenda, ...scadenze]
const udienze = [...agenda, ...fascicoli]
const scriveUdienze = [...scriveAgenda, ...fascicoli]

const verificaSentenza = 'Verifica la sentenza del cliente {cliente} RG {numero}/{anno} presso {ufficio giudiziario} con PolisWeb'
const verificaSentenzaPerTitolo = 'Verifica la sentenza del fascicolo «{titolo}» con PolisWeb'

const esempiCartellaCliente: readonly Esempio[] = [
  { testo: 'Mostra la scheda anagrafica del cliente ID {id cliente}', permessi: ['clienti.leggi'] },
  { testo: 'Mostra i documenti d’identità del cliente ID {id cliente}', permessi: ['clienti.leggi', ...fascicoli] },
  { testo: 'Mostra l’adeguata verifica del cliente ID {id cliente}', permessi: ['clienti.leggi'] },
  { testo: 'Mostra l’adeguata verifica ID {id verifica} del cliente ID {id cliente}', permessi: ['clienti.leggi'] },
  { testo: 'Mostra lo storico screening UE ID {id verifica} del cliente ID {id cliente}', permessi: ['clienti.leggi'] },
  { testo: 'Avvia una adeguata verifica per il cliente ID {id cliente}; prestazione {prestazione}; scopo {scopo}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
  { testo: 'Modifica la verifica antiriciclaggio ID {id verifica} del cliente ID {id cliente}; note = {note}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
]

const importazionePratiche = [['admin.configura'], ['fascicoli.scrivi', 'clienti.scrivi']] as const

const esempi: Readonly<Record<string, readonly Esempio[]>> = {
  '/lex-operativo': [
    { testo: 'Genera una procura alle liti per {cliente}', permessi: ['ai.usa', 'clienti.leggi'] },
    { testo: 'Mostra la sentenza del cliente {cliente} RG {numero}/{anno} presso {ufficio giudiziario}', permessi: ['ai.usa', 'clienti.leggi', ...fascicoli] },
    { testo: verificaSentenza, permessi: ['ai.usa', 'clienti.leggi', ...fascicoli] },
  ],
  '/sito-studio': [
    { testo: 'Mostra i contenuti del sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Mostra gli articoli del sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Mostra le impostazioni del sito dello studio', permessi: ['admin.configura'] },
  ],
  '/sito-studio/builder': [
    { testo: 'Mostra le pagine del sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Mostra i controlli accessibilità del sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Mostra le revisioni del sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Mostra i modelli grafici del sito dello studio', permessi: ['admin.configura'] },
  ],
  '/sito-studio/redazione-ai': [
    { testo: 'Mostra le lavorazioni redazionali del sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Avvia una lavorazione redazionale del sito dello studio su “{argomento}”', permessi: ['admin.configura'] },
    { testo: 'Crea una bozza articolo dalla lavorazione redazionale del sito dello studio ID {id}', permessi: ['admin.configura'] },
  ],
  '/sito-studio/contatti': [
    { testo: 'Mostra le richieste arrivate dal sito dello studio', permessi: ['admin.configura'] },
    { testo: 'Mostra la richiesta di contatto dal sito dello studio ID {id}', permessi: ['admin.configura'] },
    { testo: 'Mostra le prenotazioni del sito dello studio', permessi: ['admin.configura'] },
  ],
  '/impostazioni/calendario': [
    { testo: 'Collega Google Calendar', permessi: ['admin.configura'] },
    { testo: 'Collega Outlook', permessi: ['admin.configura'] },
    { testo: 'Collega un calendario esterno', permessi: ['admin.configura'] },
  ],
  '/': [
    { testo: 'Mostra cosa lavorare adesso in Panoramica', permessi: scadenze },
    { testo: 'Mostra la scheda Agenda della Panoramica', permessi: agenda },
    { testo: 'Mostra la scheda PEC della Panoramica', permessi: ['messaggi.leggi'] },
    { testo: 'Mostra la distribuzione delle scadenze in Panoramica', permessi: [...scadenze, ...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra le anagrafiche da completare in Panoramica', permessi: ['clienti.leggi'] },
  ],
  '/oggi': [
    { testo: 'Mostra il piano di oggi', permessi: pianoGiorno },
    { testo: 'Mostra l’anteprima del piano di domani', permessi: pianoGiorno },
    { testo: 'Mostra la copertura delle fonti di oggi', permessi: pianoGiorno },
    { testo: 'Mostra le attività arretrate di oggi', permessi: pianoGiorno },
    { testo: 'Mostra le fonti dell’attività di oggi ID {id attività}', permessi: pianoGiorno },
    { testo: 'Aggiorna il piano di oggi', permessi: pianoGiorno },
    { testo: 'Rinvia l’attività di oggi ID {id attività} fino al {data AAAA-MM-GG}', permessi: pianoGiorno },
  ],
  '/preventivi': [
    { testo: 'Mostra il preventivo ID {id preventivo}', permessi: ['fatturazione.leggi'] },
    { testo: 'Registra l’accettazione in studio del preventivo ID {id preventivo}', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
    { testo: 'Salva il conferimento dal preventivo ID {id preventivo} del {data AAAA-MM-GG} con avvocato referente {nome}', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
    { testo: 'Annota la firma già apposta del conferimento ID {id conferimento}', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
  ],
  '/preventivi/nuovo': [
    { testo: 'Prepara un preventivo per il cliente {cliente} con oggetto “{oggetto}”', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
  ],
  '/preventivi/conferimento/nuovo': [
    { testo: 'Prepara un conferimento per il cliente {cliente} con compenso {importo} euro', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
  ],
  '/export/fatturazione.csv': [
    { testo: 'Esporta i documenti di fatturazione in CSV', permessi: ['fatturazione.leggi'] },
  ],
  '/agenda/export.ics': [
    { testo: 'Scarica l’Agenda in iCal', permessi: agenda },
    { testo: 'Esporta l’agenda in ICS dal {AAAA-MM-GG} al {AAAA-MM-GG}', permessi: agenda },
  ],
  '/scadenziario/export.ics': [
    { testo: 'Esporta lo Scadenziario in iCal', permessi: scadenze },
  ],
  '/registro-attivita': [
    { testo: 'Mostra il Registro attività dello studio', permessi: ['audit.leggi'] },
    { testo: 'Mostra il Registro attività dello studio operatore “{username}”', permessi: ['audit.leggi'] },
  ],
  '/audit/esporta.csv': [
    { testo: 'Esporta il Registro attività dello studio in CSV', permessi: ['audit.leggi'] },
  ],
  '/privacy/registro/nuovo': [
    { testo: 'Crea un trattamento privacy; nome: {nome}; finalità: {finalità}', permessi: ['utenti.leggi', 'admin.configura'] },
  ],
  '/utenti/nuovo': [
    { testo: 'Prepara un nuovo utente {username}; ruolo {ruolo}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
  ],
  '/impostazioni': [
    { testo: 'Mostra il riepilogo delle impostazioni dello studio', permessi: [] },
    { testo: 'Mostra le impostazioni dello studio da completare', permessi: [] },
    { testo: 'Mostra i dati anagrafici dello studio', permessi: [] },
    { testo: 'Mostra le regole dello studio attive', permessi: fascicoli },
  ],
  '/impostazioni?tab=notifiche': [
    { testo: 'Mostra le impostazioni delle notifiche', permessi: [] },
    { testo: 'Mostra il registro delle notifiche WhatsApp', permessi: ['admin.configura'] },
    { testo: 'Cerca nel registro delle notifiche WhatsApp per cliente “{cliente}”', permessi: ['admin.configura'] },
    { testo: 'Cerca nel registro delle notifiche WhatsApp per numero {numero}', permessi: ['admin.configura'] },
    { testo: 'Mostra i promemoria WhatsApp di domani', permessi: [...agenda, 'messaggi.leggi'] },
    { testo: 'Mostra i miei avvisi operativi', permessi: [] },
    { testo: 'Mostra i miei dispositivi push attivi', permessi: [] },
    { testo: 'Attiva le notifiche su questo dispositivo', permessi: [] },
    { testo: 'Disattiva le notifiche su questo dispositivo', permessi: [] },
    { testo: 'Invia una notifica push di test', permessi: [] },
  ],
  '/impostazioni?tab=scheduler': [
    { testo: 'Mostra le automazioni dello studio', permessi: ['admin.configura'] },
    { testo: 'Imposta le automazioni dello studio; backup automatico attivo alle 22:30; promemoria WhatsApp disattivi alle 09:00', permessi: ['admin.configura'] },
  ],
  '/impostazioni?tab=regole_studio': [
    { testo: 'Mostra le regole dello studio attive', permessi: fascicoli },
    { testo: 'Mostra il diario della regola studio ID {id regola}', permessi: fascicoli },
    { testo: 'Disattiva la regola studio ID {id regola}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/impostazioni/sdi': [
    { testo: 'Mostra lo stato dello SdI', permessi: [] },
    { testo: 'Mostra le fonti SdI', permessi: [] },
    { testo: 'Imposta il canale SdI in modalità intermediario', permessi: ['admin.configura'] },
    { testo: 'Imposta il nome intermediario SdI a {nome intermediario}', permessi: ['admin.configura'] },
    { testo: 'Imposta la PEC notifiche SdI a {indirizzo PEC}', permessi: ['admin.configura'] },
  ],
  '/fatturazione': [
    { testo: 'Mostra le fatture emesse del cliente {cliente}', permessi: ['fatturazione.leggi'] },
    { testo: 'Esporta le fatture pagate del {anno} in CSV', permessi: ['fatturazione.leggi'] },
    { testo: 'Mostra il dettaglio della fattura ID {id fattura}', permessi: ['fatturazione.leggi'] },
    { testo: 'Mostra le ricevute SdI della fattura ID {id fattura}', permessi: ['fatturazione.leggi'] },
    { testo: 'Mostra le ricevute SdI da abbinare', permessi: ['fatturazione.leggi', 'messaggi.leggi'] },
    { testo: 'Prepara una proforma per il cliente {cliente} con voce “{descrizione}” da {importo} euro', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
  ],
  '/fatturazione/nuova': [
    { testo: 'Prepara una proforma per il cliente {cliente} con voce “{descrizione}” da {importo} euro', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
    { testo: 'Prepara una fattura nel fascicolo ID {id fascicolo} con voce “{descrizione}” da {importo} euro quantità {quantità}', permessi: ['fatturazione.leggi', 'fatturazione.scrivi', ...fascicoli] },
  ],
  '/incassi-pagamenti': [
    { testo: 'Mostra gli incassi della parcella ID {id parcella}', permessi: ['fatturazione.leggi'] },
    { testo: 'Registra un incasso per la parcella ID {id parcella} di {importo} euro del {data} con bonifico', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
    { testo: 'Storna il movimento ID {id movimento} della parcella ID {id parcella} del {data} motivo {motivo}', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
  ],
  '/importa-pratiche': [
    { testo: 'Mostra i pacchetti di importazione pratiche', permessi: [], almenoUnGruppo: importazionePratiche },
    { testo: 'Mostra l’anteprima del pacchetto pratiche ID {id pacchetto}', permessi: [], almenoUnGruppo: importazionePratiche },
    { testo: 'Mostra l’inventario del pacchetto pratiche ID {id pacchetto}', permessi: [], almenoUnGruppo: importazionePratiche },
    { testo: 'Prepara un pacchetto pratiche dal PC', permessi: [], almenoUnGruppo: importazionePratiche },
  ],
  '/admin/database': [
    { testo: 'Mostra lo stato del database tecnico', permessi: ['utenti.leggi'] },
    { testo: 'Elenca i moduli del database', permessi: ['utenti.leggi'] },
    { testo: 'Verifica l’integrità del database', permessi: ['utenti.leggi'] },
    { testo: 'Avvia la pre-verifica SQLite', permessi: ['admin.configura'] },
    { testo: 'Esporta lo ZIP del database tecnico', permessi: ['admin.configura'] },
  ],
  '/impostazioni?tab=pagamenti': [
    { testo: 'Mostra le impostazioni dei pagamenti', permessi: [] },
    { testo: 'Mostra lo stato dei provider di pagamento', permessi: [] },
    { testo: 'Imposta Stripe in modalità test', permessi: ['admin.configura'] },
  ],
  '/audit': [
    { testo: 'Mostra il Registro attività degli utenti operatore {username} oggi', permessi: ['audit.leggi'] },
    { testo: 'Mostra evento audit ID {id evento}', permessi: ['audit.leggi'] },
    { testo: 'Esporta il Registro attività degli utenti azione {codice azione} oggi in CSV', permessi: ['audit.leggi'] },
  ],
  '/utenti': [
    { testo: 'Prepara un nuovo utente {username}; ruolo {ruolo}; nome completo = {nome}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
    { testo: 'Mostra gli utenti attivi dello studio', permessi: ['utenti.leggi'] },
    { testo: 'Mostra la scheda dell’utente {username}', permessi: ['utenti.leggi'] },
    { testo: 'Apri la reimpostazione password dell’utente {username}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
    { testo: 'Disabilita l’utente {username}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
    { testo: 'Riattiva l’utente {username}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
    { testo: 'Cambia il ruolo dell’utente {username} a {ruolo}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
    { testo: 'Modifica il profilo dell’utente {username}; nome completo = {nome}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
  ],
  '/profili': [
    { testo: 'Chi ha il ruolo Segreteria?', permessi: ['utenti.leggi'] },
    { testo: 'Mostra i permessi del ruolo Segreteria', permessi: ['utenti.leggi'] },
    { testo: 'Quali ruoli hanno il permesso fascicoli.scrivi?', permessi: ['utenti.leggi'] },
    { testo: 'Mostra i permessi personalizzati dell’utente {username}', permessi: ['utenti.leggi'] },
    { testo: 'Concedi il permesso fascicoli.scrivi all’utente {username}', permessi: ['utenti.leggi', 'utenti.scrivi', 'fascicoli.scrivi'] },
    { testo: 'Nega il permesso fascicoli.scrivi all’utente {username}', permessi: ['utenti.leggi', 'utenti.scrivi'] },
    { testo: 'Ripristina il permesso fascicoli.scrivi all’utente {username}', permessi: ['utenti.leggi', 'utenti.scrivi', 'fascicoli.scrivi'] },
  ],
  '/privacy/registro': [
    { testo: 'Mostra il Registro dei trattamenti', permessi: ['utenti.leggi'] },
    { testo: 'Mostra il riepilogo del Registro dei trattamenti', permessi: ['utenti.leggi'] },
    { testo: 'Mostra il Registro dei trattamenti extra UE', permessi: ['utenti.leggi'] },
    { testo: 'Mostra il Registro dei trattamenti da completare', permessi: ['utenti.leggi'] },
    { testo: 'Mostra il trattamento privacy ID {id trattamento}', permessi: ['utenti.leggi'] },
    { testo: 'Crea un trattamento privacy; nome: {nome}; finalità: {finalità}', permessi: ['utenti.leggi', 'admin.configura'] },
    { testo: 'Modifica il trattamento privacy ID {id trattamento}; conservazione: {periodo}', permessi: ['utenti.leggi', 'admin.configura'] },
    { testo: 'Elimina il trattamento privacy ID {id trattamento}', permessi: ['utenti.leggi', 'admin.configura'] },
  ],
  '/template-atti/catalogo': [
    { testo: 'Cerca nel catalogo atti il modello “{titolo o codice}”', permessi: [] },
    { testo: 'Mostra la scheda di compilazione del modello {codice}', permessi: [] },
  ],
  '/template-atti/editor': [
    { testo: 'Prepara un foglio bianco nel fascicolo ID {id fascicolo} con testo “{testo}”', permessi: fascicoli },
    { testo: 'Apri un foglio bianco', permessi: [] },
    { testo: 'Apri un foglio bianco nel fascicolo ID {id fascicolo}', permessi: fascicoli },
  ],
  '/redazione-atti': [
    { testo: 'Cerca nel catalogo atti il modello “{titolo o codice}”', permessi: [] },
    { testo: 'Mostra la scheda di compilazione del modello {codice}', permessi: [] },
    { testo: 'Genera una procura alle liti per {cliente}, RG {numero}/{anno} presso {ufficio giudiziario}', permessi: [...fascicoli, 'clienti.leggi'] },
  ],
  '/legal-skills/prompt': [
    { testo: 'Mostra le aree della libreria delle richieste', permessi: ['legal_skills.leggi'] },
    { testo: 'Mostra le forme della libreria delle richieste', permessi: ['legal_skills.leggi'] },
    { testo: 'Elenca le richieste della libreria area ID {id area} forma ID {id forma}', permessi: ['legal_skills.leggi'] },
    { testo: 'Cerca nella libreria delle richieste “{testo}”', permessi: ['legal_skills.leggi'] },
    { testo: 'Mostra la richiesta pronta ID {id richiesta}', permessi: ['legal_skills.leggi'] },
  ],
  '/workflow-agents/approvals': [
    { testo: 'Mostra la coda di approvazione dei lavori automatici di Lex', permessi: ['legal_skills.approva'] },
  ],
  '/lex-apprendimento': [
    { testo: 'Cosa sta imparando Lex?', permessi: ['ai.usa'] },
    { testo: 'Mostra le proposte di apprendimento di Lex', permessi: ['ai.usa'] },
    { testo: 'Mostra le fonti lette da Lex', permessi: ['ai.usa'] },
  ],
  '/workflow-agents': [
    { testo: 'Prepara l’anteprima del lavoro automatico di Lex ID {codice lavoro} nel fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'ai.usa'] },
    { testo: 'Mostra la coda di approvazione dei lavori automatici di Lex', permessi: ['legal_skills.approva'] },
    { testo: 'Mostra le statistiche dei lavori automatici di Lex', permessi: [] },
    { testo: 'Mostra i lavori automatici di Lex', permessi: [] },
    { testo: 'Mostra le ultime esecuzioni di Lex', permessi: [] },
  ],
  '/legal-skills': [
    { testo: 'Segna come completato il passo ID {id passo} del percorso ID {id percorso} del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'legal_skills.leggi', 'legal_skills.esegui'] },
    { testo: 'Mostra i percorsi guidati per procedimento', permessi: ['legal_skills.leggi'] },
    { testo: 'Mostra il percorso guidato ID {id percorso} del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'legal_skills.leggi'] },
    { testo: 'Mostra le aree di revisione guidata', permessi: ['legal_skills.leggi'] },
    { testo: 'Mostra le revisioni guidate dell’area ID {id area}', permessi: ['legal_skills.leggi'] },
  ],
  '/ricerca-legale': [
    { testo: 'Cerca nella prassi “{testo}” ente INPS anno {anno}', permessi: [] },
  ],
  '/ricerca-legale/gazzetta-ufficiale': [
    { testo: 'Cerca nella Gazzetta Ufficiale “{testo}” dal {AAAA-MM-GG} al {AAAA-MM-GG}', permessi: [] },
  ],
  '/ricerca-legale/codici': [
    { testo: 'Cerca un atto in Codici e leggi “c.p.c.”', permessi: [] },
    { testo: 'Mostra gli articoli dell’atto ID {id atto}', permessi: [] },
    { testo: 'Mostra gli articoli dell’atto ID {id atto} con filtro “{numero o rubrica}”', permessi: [] },
  ],
  '/editor-professionale': [
    { testo: 'Apri la bozza ID {id documento} del fascicolo ID {id fascicolo} nell’editor', permessi: [...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/documenti': [
    { testo: 'Prepara l’esportazione degli originali dell’archivio documentale dello studio formato PDF', permessi: fascicoli },
    { testo: 'Mostra l’archivio documentale dello studio cerca “{testo}” formato PDF', permessi: fascicoli },
    { testo: 'Mostra il cestino dei documenti dello studio', permessi: fascicoli },
    { testo: 'Elenca i documenti in bozza del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Elenca i documenti del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Elenca i documenti archiviati del fascicolo ID {id fascicolo} con nome contenente “{testo}”', permessi: fascicoli },
    { testo: 'Mostra lo storico delle versioni del documento ID {id documento} del fascicolo ID {id fascicolo}', permessi: fascicoli },
  ],
  '/global-search': [
    { testo: 'Cerca nello studio “{testo}” solo in agenda', permessi: agenda },
    { testo: 'Cerca nello studio “{testo}” solo in comunicazioni', permessi: ['messaggi.leggi'] },
    { testo: 'Cerca nello studio "{testo}" solo in documenti', permessi: fascicoli },
    { testo: 'Mostra i suggerimenti di ricerca nello studio per "{testo}" solo in documenti', permessi: fascicoli },
    { testo: 'Mostra lo stato dell’indice di ricerca dello studio', permessi: ['admin.configura'] },
    { testo: 'Reindicizza il documento ID {id documento} del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'admin.configura'] },
  ],
  '/studio': [
    { testo: 'Mostra il quadro organizzativo dello studio', permessi: [] },
    { testo: 'Mostra i dati dello studio', permessi: [] },
    { testo: 'Mostra i recapiti dello studio', permessi: [] },
    { testo: 'Modifica il telefono dello studio in “{numero}”', permessi: ['admin.configura'] },
  ],
  '/amministrazione': [
    { testo: 'Mostra il riepilogo di amministrazione', permessi: ['utenti.leggi'] },
    { testo: 'Mostra la prontezza del prodotto', permessi: ['utenti.leggi'] },
    { testo: 'Controlla la coerenza dei dati per "Identità e audit"', permessi: ['admin.configura'] },
    { testo: 'Elenca gli eventi di coerenza dati falliti pagina 1', permessi: ['admin.configura'] },
  ],
  '/backup': [
    { testo: 'Mostra lo stato dei backup', permessi: ['backup.leggi'] },
    { testo: 'Mostra i backup tipo completo stato completato', permessi: ['backup.leggi'] },
    { testo: 'Verifica l’integrità del backup ID {id backup}', permessi: ['backup.leggi', 'backup.esegui'] },
    { testo: 'Crea un backup completo', permessi: ['backup.esegui'] },
    { testo: 'Ripristina il backup ID {id backup} nella cartella {nome cartella}', permessi: ['backup.leggi', 'backup.esegui'] },
  ],
  '/impostazioni?tab=backup': [
    { testo: 'Mostra la programmazione dei backup automatici', permessi: ['backup.leggi'] },
    { testo: 'Mostra l’ultimo backup automatico dello studio', permessi: ['backup.leggi'] },
    { testo: 'Abilita il backup automatico alle 05:47', permessi: ['admin.configura'] },
  ],
  // Le frasi sono quelle che riconosce lex/http_note_avvocato.py.
  '/agenda/note': [
    { testo: 'Mostrami le mie note', permessi: agenda },
    { testo: 'Aggiungi alle mie note “{testo}”', permessi: scriveAgenda },
    { testo: 'Elimina la mia nota id {id nota}', permessi: scriveAgenda },
  ],
  '/agenda': [
    { testo: 'Stampa l’agenda settimanale del {AAAA-MM-GG}', permessi: agenda },
    { testo: 'Esporta l’agenda in ICS dal {AAAA-MM-GG} al {AAAA-MM-GG}', permessi: agenda },
    { testo: 'Mostrami gli appuntamenti di domani', permessi: agenda },
    { testo: 'Mostra gli appuntamenti di domani; cerca “{testo}”; stato programmato; fascicolo ID {id fascicolo}', permessi: udienze },
    { testo: 'Mostra i dettagli dell’appuntamento ID {id}', permessi: agenda },
    { testo: 'Mostra la lavorazione dell’appuntamento ID {id}', permessi: agenda },
    { testo: 'Sposta l’appuntamento ID {id} al {data} alle {ora}', permessi: scriveAgenda },
    { testo: 'Modifica l’appuntamento ID {id}; luogo {luogo}; promemoria 30', permessi: scriveAgenda },
    { testo: 'Elimina l’appuntamento ID {id}', permessi: [...agenda, 'agenda.elimina'] },
  ],
  '/agenda/nuovo': [
    { testo: 'Crea un appuntamento “Riunione” il 15/01/2027 alle 10:30 per 45 minuti', permessi: scriveAgenda },
  ],
  '/fascicoli': [
    { testo: 'Mostrami la sentenza del cliente {cliente} RG {numero}/{anno} presso {ufficio giudiziario}', permessi: fascicoli },
    { testo: 'Fammi una sintesi della sentenza del cliente {cliente} RG {numero}/{anno} presso {ufficio giudiziario}', permessi: fascicoli },
    { testo: verificaSentenza, permessi: fascicoli },
    { testo: 'Scarica la sentenza del fascicolo numero {numero interno}', permessi: fascicoli },
    { testo: 'Elenca le sentenze archiviate del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Elenca le sentenze allegate del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'messaggi.leggi'] },
    { testo: 'Mostra le udienze e scadenze del fascicolo RG {numero}/{anno} presso {ufficio giudiziario}', permessi: udienze },
    { testo: 'Elenca le bozze di procura nel fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Salva la bozza di procura nel fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi', 'clienti.leggi'] },
    { testo: 'Archivia in chat il fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.archivia'] },
    { testo: 'Mostra i procedimenti di mediazione del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Crea una mediazione “{titolo}” nel fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Aggiungi il cliente “{cliente}” come aderente alla mediazione “{procedimento}” del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi', 'clienti.leggi'] },
    { testo: 'Registra il deposito effettivo del {data} istanza “{istanza}” ricevuta “{ricevuta}” nella mediazione “{procedimento}” del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Registra la conclusione con accordo il {data} verbale “{verbale}” accordo “{accordo}” nella mediazione “{procedimento}” del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/notifiche-legali': [
    { testo: 'Mostra lo stato delle notifiche legali del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'messaggi.leggi'] },
    { testo: 'Mostra le evidenze del presidio ID {id presidio} del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'messaggi.leggi'] },
  ],
  '/telematico': [
    { testo: 'Mostra i depositi telematici del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra le ricevute del deposito PCT ID {id deposito} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Apri la ricevuta di cancelleria del deposito PCT ID {id deposito} del fascicolo ID {id fascicolo}', permessi: fascicoli },
  ],
  '/fascicoli/archivio': [
    { testo: 'Mostra i fascicoli archiviati del cliente “{cliente}”', permessi: fascicoli },
    { testo: 'Mostra i fascicoli archiviati ufficio “{ufficio giudiziario}” RG {numero}/{anno}', permessi: fascicoli },
    { testo: 'Ripristina in chat il fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.archivia'] },
    { testo: 'Esporta i fascicoli archiviati cerca {testo} in CSV', permessi: fascicoli },
  ],
  '/fascicoli/nuovo': [
    { testo: 'Prepara un fascicolo civile per il cliente {cliente} titolo “{titolo}” oggetto “{oggetto}” RG {numero}/{anno} presso {ufficio giudiziario}', permessi: ['fascicoli.scrivi'] },
  ],
  '/contratti': [
    { testo: 'Mostra il catalogo dei contratti', permessi: fascicoli },
    { testo: 'Mostra le pratiche contrattuali', permessi: fascicoli },
    { testo: 'Mostra la bozza della pratica contrattuale ID {id pratica}', permessi: fascicoli },
    { testo: 'Mostra lo storico della pratica contrattuale ID {id pratica}', permessi: fascicoli },
    { testo: 'Crea una pratica contrattuale modello {codice} nel fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Compila la parte A della pratica contrattuale ID {id pratica}; nome: {nome}; sede: {sede}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Rispondi al questionario della pratica contrattuale ID {id pratica}; {codice domanda}: {risposta}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Salva la bozza della pratica contrattuale ID {id pratica} nel fascicolo', permessi: [...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/recupero-crediti': [
    { testo: 'Mostra il recupero crediti in serie', permessi: fascicoli },
    { testo: 'Leggi la posizione di recupero crediti id {id posizione}', permessi: fascicoli },
    { testo: 'Calcola il conteggio della posizione di recupero crediti id {id posizione}', permessi: fascicoli },
    { testo: 'Apri il fascicolo della posizione di recupero crediti id {id posizione}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Prepara le bozze di diffida per la posizione di recupero crediti id {id posizione}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Importa il CSV di recupero crediti documento id {id documento} del fascicolo id {id fascicolo} per il creditore id {id cliente}; lotto {nome}', permessi: [...fascicoli, 'fascicoli.scrivi', 'clienti.leggi'] },
  ],
  '/strumenti-legali': [
    { testo: 'Mostra i calcolatori legali', permessi: [] },
    { testo: 'Mostra i calcolatori legali categoria {categoria}', permessi: [] },
    { testo: 'Mostra i campi del calcolatore {codice}', permessi: [] },
    { testo: 'Usa il calcolatore interessi con campi Regime=legali; Capitale=10000; Dal=2026-09-14; Al=2026-09-14', permessi: [] },
    { testo: 'Calcola impronta SHA-256 del documento ID {id documento} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Confronta il testo dei documenti ID {prima versione} e ID {seconda versione} del fascicolo ID {id fascicolo}', permessi: fascicoli },
  ],
  '/compensi-forensi': [
    { testo: 'Mostra il catalogo dei compensi forensi area Civile di cognizione', permessi: ['fatturazione.leggi'] },
    { testo: 'Calcola i compensi forensi; area=Civile di cognizione; procedimento=civile_cognizione_primo_grado; valore=30000; fasi=Fase di studio', permessi: ['fatturazione.leggi'] },
  ],
  '/prima-nota': [
    { testo: 'Mostra gli incassi in Prima nota dal {data iniziale} al {data finale}; categoria {categoria}; metodo POS', permessi: ['fatturazione.leggi'] },
    { testo: 'Mostra i movimenti da riconciliare in Prima nota dal {data iniziale} al {data finale}', permessi: ['fatturazione.leggi'] },
    { testo: 'Trova il movimento di Prima nota per riga dell’estratto conto ID {id riga}', permessi: ['fatturazione.leggi'] },
    { testo: 'Leggi il movimento di Prima nota id {id movimento}', permessi: ['fatturazione.leggi'] },
    { testo: 'Mostra il riepilogo annuale della Prima nota 2026 IVA mensile', permessi: ['fatturazione.leggi'] },
    { testo: 'Analizza l’estratto conto documento id {id documento} del fascicolo id {id fascicolo}', permessi: [...fascicoli, 'fatturazione.leggi', 'fatturazione.scrivi'] },
    { testo: 'Riconcilia le parcelle pagate in Prima nota', permessi: ['fatturazione.leggi', 'fatturazione.scrivi'] },
  ],
  '/timesheet': [
    { testo: 'Mostra le ore lavorate del fascicolo id {id fascicolo} questo mese', permessi: [...agenda, ...fascicoli] },
    { testo: 'Mostra la voce timesheet id {id voce}', permessi: agenda },
    { testo: 'Mostra le ore lavorate; stato validato; fatturabile sì; ordina per valore', permessi: agenda },
    { testo: 'Registra {minuti} minuti per “{attività}” oggi nel fascicolo ID {id fascicolo}', permessi: [...agenda, ...fascicoli], almenoUnGruppo: [['agenda.scrivi'], ['fatturazione.scrivi']] },
    { testo: 'Valida la voce timesheet ID {id voce}', permessi: agenda, almenoUnGruppo: [['agenda.scrivi'], ['fatturazione.scrivi']] },
    { testo: 'Annulla la voce timesheet ID {id voce}', permessi: agenda, almenoUnGruppo: [['agenda.scrivi'], ['fatturazione.scrivi']] },
    { testo: 'Riapri la voce timesheet ID {id voce}', permessi: agenda, almenoUnGruppo: [['agenda.scrivi'], ['fatturazione.scrivi']] },
    { testo: 'Mostra le proposte del timesheet', permessi: agenda },
    { testo: 'Conferma la proposta timesheet ID {id proposta}', permessi: [...agenda, 'fatturazione.scrivi'] },
    { testo: 'Scarta la proposta timesheet ID {id proposta}', permessi: [...agenda, 'fatturazione.scrivi'] },
    { testo: 'Prepara la parcella dal timesheet della voce id {id voce}', permessi: [...agenda, 'fatturazione.scrivi'] },
  ],
  '/workspace-intelligente': [
    { testo: 'Mostra le priorità dello studio per scadenze oggi cerca “{testo}”', permessi: scadenze },
    { testo: 'Mostra le priorità dello studio per scadenze; priorità alta; dal {data iniziale}; al {data finale}; ordina recenti', permessi: scadenze },
    { testo: 'Mostra le discordanze dello studio', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra le priorità dello studio per comunicazioni da leggere', permessi: ['messaggi.leggi'] },
    { testo: 'Completa le scadenze scadute id {primo id}, {secondo id}', permessi: scriveScadenze },
    { testo: 'Mostra la verifica documentale delle notifiche del fascicolo id {id fascicolo}', permessi: [...fascicoli, 'messaggi.leggi'] },
    { testo: 'Consulta il catalogo delle notifiche cerca {argomento}', permessi: [...fascicoli, 'messaggi.leggi'] },
  ],
  '/statistiche': [
    { testo: 'Mostra le statistiche dello studio', permessi: ['admin.leggi'] },
    { testo: 'Mostra le statistiche dello studio cerca fascicoli', permessi: ['admin.leggi', ...fascicoli] },
    { testo: 'Mostra le statistiche dello studio fatturato mensile', permessi: ['admin.leggi', 'fatturazione.leggi'] },
    { testo: 'Mostra le statistiche dello studio trend depositi', permessi: ['admin.leggi', 'telematico.leggi', 'fascicoli.leggi'] },
  ],
  '/guida/firma-digitale': [
    { testo: 'Mostra la guida alla firma digitale', permessi: ['telematico.leggi'] },
    { testo: 'Mostra i controlli critici della firma digitale', permessi: ['telematico.leggi'] },
    { testo: 'Verifica il Local Signer', permessi: ['telematico.leggi'] },
  ],
  '/deposito/checklist': [
    { testo: 'Mostra la checklist di deposito PCT', permessi: ['telematico.leggi'] },
    { testo: 'Mostra i documenti richiesti del fascicolo {id fascicolo}', permessi: fascicoli },
    { testo: 'Collega il documento ID {id documento} al requisito {codice requisito} del fascicolo {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Mostra esiti predeposito del fascicolo {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra blocchi predeposito del fascicolo {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra avvisi predeposito del fascicolo {id fascicolo}', permessi: fascicoli },
    { testo: 'Esegui il check predeposito del fascicolo {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/polisweb': [
    { testo: 'Elenca le sentenze da acquisire del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Apri l’acquisizione guidata PST del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'telematico.leggi'] },
    { testo: 'Mostra lo stato del registro di cancelleria del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra gli eventi del registro di cancelleria del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra le variazioni dal registro di cancelleria del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Verifica il fascicolo RG {numero}/{anno} presso {ufficio giudiziario} con PolisWeb', permessi: fascicoli },
    { testo: 'Verifica il fascicolo ID {id fascicolo} con PolisWeb', permessi: fascicoli },
    { testo: 'Verifica il fascicolo ID {id fascicolo} documento ID {id sentenza archiviata} con PolisWeb', permessi: fascicoli },
    { testo: verificaSentenzaPerTitolo, permessi: fascicoli },
    { testo: 'Aggiorna il fascicolo ID {id fascicolo} dal registro di cancelleria', permessi: ['fascicoli.scrivi'] },
  ],
  '/pdp': [
    { testo: 'Apri l’acquisizione guidata PDP del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'telematico.leggi'] },
    { testo: 'Mostra il quadro PDP del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra i depositi PDP del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra la scheda del deposito PDP ID {id deposito} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Prepara una bozza di deposito PDP atto {atto} con il documento ID {id documento} nel fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
    { testo: 'Prepara il deposito PDP atto {atto} con il documento ID {id documento} del fascicolo ID {id fascicolo}; allegati ID {id allegato 1}, {id allegato 2}', permessi: [...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/pat': [
    { testo: 'Verifica la connessione al PAT', permessi: ['ai.usa'] },
    { testo: 'Apri l’acquisizione guidata PAT del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'telematico.leggi'] },
    { testo: 'Mostra il procedimento PAT del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra i depositi PAT del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra il dettaglio del deposito PAT ID {id deposito} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra il dettaglio del deposito Formweb identificativo {identificativo} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Esporta il foglio Excel dei ricorrenti PAT del fascicolo ID {id fascicolo}', permessi: fascicoli },
  ],
  '/sigit': [
    { testo: 'Verifica la connessione al PTT', permessi: ['ai.usa'] },
    { testo: 'Apri l’acquisizione guidata PTT del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'telematico.leggi'] },
    { testo: 'Mostra il quadro PTT del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra il deposito PTT ID {id deposito} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Leggi il dettaglio del deposito SIGIT ricevuta {ricevuta} del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Mostra i termini PTT del fascicolo ID {id fascicolo}', permessi: fascicoli },
    { testo: 'Verifica il pacchetto PTT del fascicolo ID {id fascicolo}', permessi: fascicoli },
  ],
  '/email': [
    { testo: 'Mostra le PEC non lette cartella ricevute con allegati', permessi: ['messaggi.leggi'] },
    { testo: 'Cerca PEC per oggetto “{oggetto}”', permessi: ['messaggi.leggi'] },
    { testo: 'Leggi la PEC con oggetto “{oggetto}”', permessi: ['messaggi.leggi'] },
    { testo: 'Cerca PEC per mittente “{indirizzo}”', permessi: ['messaggi.leggi'] },
    { testo: 'Cerca PEC; solo PEC/PST; solo da presidiare; esito PCT {esito}', permessi: ['messaggi.leggi'] },
    { testo: 'Sincronizza la casella PEC', permessi: ['messaggi.leggi'] },
    { testo: 'Prepara una bozza di PEC al cliente {cliente} oggetto “{oggetto}” testo “{testo}”', permessi: ['messaggi.scrivi'] },
  ],
  '/email-ordinaria': [
    { testo: 'Mostra le email ordinarie non lette cartella ricevute', permessi: ['messaggi.leggi'] },
    { testo: 'Cerca email ordinaria per oggetto “{oggetto}”', permessi: ['messaggi.leggi'] },
    { testo: 'Leggi l’email ordinaria con oggetto “{oggetto}”', permessi: ['messaggi.leggi'] },
    { testo: 'Cerca email ordinaria per mittente “{indirizzo}”', permessi: ['messaggi.leggi'] },
    { testo: 'Sincronizza la casella email ordinaria', permessi: ['messaggi.leggi'] },
    { testo: 'Prepara una bozza di email ordinaria al cliente {cliente} oggetto “{oggetto}” testo “{testo}”', permessi: ['messaggi.scrivi'] },
  ],
  '/messaggi/nuovo': [
    { testo: 'Prepara SMS al cliente {cliente} testo “{testo}”', permessi: ['messaggi.scrivi'] },
    { testo: 'Prepara WhatsApp al cliente {cliente} testo “{testo}”', permessi: ['messaggi.scrivi'] },
  ],
  '/messaggi': [
    { testo: 'Mostra lo storico dei messaggi canale SMS', permessi: ['messaggi.leggi'] },
    { testo: 'Mostra lo storico dei messaggi canale WhatsApp stato fallito', permessi: ['messaggi.leggi'] },
    { testo: 'Leggi il messaggio dello storico ID {id messaggio}', permessi: ['messaggi.leggi'] },
    { testo: 'Mostra lo storico dei messaggi cerca “{testo}” dal {data AAAA-MM-GG} al {data AAAA-MM-GG}', permessi: ['messaggi.leggi'] },
  ],
  '/tribunali': [
    { testo: 'Cerca uffici giudiziari {nome, codice o PEC}', permessi: [] },
    { testo: 'Cerca ufficio giudiziario codice {codice ufficio}', permessi: [] },
    { testo: 'Mostra lo stato dell’elenco uffici giudiziari', permessi: ['utenti.leggi'] },
    { testo: 'Mostra il report variazioni degli uffici giudiziari', permessi: ['utenti.leggi'] },
    { testo: 'Aggiorna l’elenco degli uffici giudiziari', permessi: ['utenti.leggi'] },
  ],
  '/crm': [
    { testo: 'Mostra il riepilogo degli incarichi in arrivo', permessi: ['clienti.leggi'] },
    { testo: 'Mostra incarichi in arrivo con stato NUOVO per nome «{nome}»', permessi: ['clienti.leggi'] },
    { testo: 'Mostra gli incarichi in arrivo del cliente ID {id cliente}', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i riscontri dei conflitti dell’incarico in arrivo ID {id incarico}', permessi: ['clienti.leggi'] },
    { testo: 'Registra un nuovo incarico in arrivo; denominazione: {nome}; esigenza: {richiesta}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
    { testo: 'Correggi l’incarico in arrivo ID {id}; email: {indirizzo}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
    { testo: 'Cambia lo stato dell’incarico in arrivo ID {id} a CONTATTATO', permessi: ['clienti.leggi', 'clienti.scrivi'] },
    { testo: 'Verifica i conflitti dell’incarico in arrivo ID {id}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
    { testo: 'Converti l’incarico in arrivo ID {id} in cliente', permessi: ['clienti.leggi', 'clienti.scrivi'] },
  ],
  '/app/portale-clienti': [
    { testo: 'Mostra la conversazione del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Scarica la conversazione del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra gli inviti del portale del cliente ID {id cliente}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra i documenti del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra le richieste di documenti del portale del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra gli appuntamenti del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra le richieste di firma del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra i consensi privacy del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra i questionari del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra i sondaggi del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra i riepiloghi finali del Portale Clienti del fascicolo ID {id fascicolo}', permessi: [...fascicoli, 'clienti.leggi'] },
    { testo: 'Mostra le impostazioni del Portale Clienti', permessi: ['clienti.leggi'] },
  ],
  '/app/portale-clienti/impostazioni': [
    { testo: 'Mostra le impostazioni del Portale Clienti', permessi: ['clienti.leggi'] },
    { testo: 'Aggiorna le impostazioni del Portale Clienti durata inviti {giorni}', permessi: ['clienti.leggi', 'admin.configura'] },
  ],
  '/cartelle-condivise': [
    { testo: 'Mostra il riepilogo delle cartelle condivise', permessi: [] },
    { testo: 'Mostra le cartelle ricevute', permessi: [] },
    { testo: 'Mostra i fascicoli ricevuti', permessi: [] },
    { testo: 'Mostra gli accessi condivisi per {ruolo o nome del collaboratore}', permessi: [] },
    { testo: 'Mostra gli accessi scaduti', permessi: [] },
    { testo: 'Mostra gli accessi in scadenza', permessi: [] },
    { testo: 'Mostra le cartelle gestite', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i link temporanei attivi', permessi: ['clienti.leggi'] },
    { testo: 'Pulisci le condivisioni scadute', permessi: ['utenti.scrivi'] },
  ],
  '/soggetti': [
    { testo: 'Elenca soggetti da completare', permessi: ['clienti.leggi'] },
    { testo: 'Elenca soggetti da completare; tipo persona fisica; qualifica {qualifica}; cerca {testo}; ordina per completezza', permessi: ['clienti.leggi'] },
    { testo: 'Mostra la scheda del soggetto ID {id soggetto}', permessi: ['clienti.leggi'] },
    { testo: 'Elenca soggetti fascicolo ID {id fascicolo}; ruolo testimone', permessi: ['clienti.leggi', ...fascicoli] },
    { testo: 'Mostra i fascicoli del soggetto ID {id soggetto} solo come testimone', permessi: ['clienti.leggi', ...fascicoli] },
  ],
  '/soggetti/nuovo': [
    { testo: 'Crea un nuovo soggetto Nome {nome}; Cognome {cognome}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
    { testo: 'Crea un nuovo soggetto Nome {nome}; Cognome {cognome}; Ruolo testimone; Fascicolo ID {id fascicolo}', permessi: ['clienti.leggi', 'clienti.scrivi', ...fascicoli, 'fascicoli.scrivi'] },
  ],
  '/clienti/nuovo': [
    { testo: 'Crea un nuovo cliente Nome {nome}; Cognome {cognome}; Email {email}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
    { testo: 'Crea un nuovo cliente Ragione sociale {denominazione}; Partita IVA {partita IVA}; PEC {PEC}', permessi: ['clienti.leggi', 'clienti.scrivi'] },
  ],
  '/clienti': [
    ...esempiCartellaCliente,
    { testo: 'Elimina i clienti ID {primo ID}, ID {secondo ID}', permessi: ['clienti.leggi', 'clienti.elimina'] },
    { testo: 'Esporta i clienti attivi in PDF', permessi: ['clienti.leggi'] },
    { testo: 'Esporta i clienti ID {primo ID}, {secondo ID} in CSV', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i clienti archiviati cerca {nome o codice fiscale}', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i clienti attivi persone giuridiche', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i clienti da completare', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i clienti attivi; referente “{avvocato}”; solo da verificare; solo senza recapiti', permessi: ['clienti.leggi'] },
    { testo: 'Mostra i clienti con documenti scaduti', permessi: ['clienti.leggi'] },
    { testo: 'Genera una procura alle liti per {cliente}', permessi: ['clienti.leggi'] },
    { testo: 'Genera una procura alle liti del cliente {società} con partita IVA {partita IVA}', permessi: ['clienti.leggi'] },
  ],
  '/wizard-pro': [
    { testo: 'Elenca le preparazioni d’udienza del fascicolo RG {numero}/{anno} presso {ufficio giudiziario}', permessi: udienze },
    { testo: 'Prepara l’udienza del {data} {ora} del fascicolo RG {numero}/{anno} presso {ufficio giudiziario}', permessi: scriveUdienze },
    { testo: 'Mostra preparazione udienza ID {id preparazione}', permessi: udienze },
    { testo: 'Registra esito udienza ID {id preparazione}; esito rinvio; rinvio {data} {ora}', permessi: [...scriveUdienze, 'scadenziario.scrivi', 'fascicoli.scrivi'] },
  ],
  '/scadenziario': [
    { testo: 'Mostrami le scadenze aperte del cliente {cliente} questa settimana', permessi: [...scadenze, ...fascicoli] },
    { testo: 'Mostra tutte le scadenze del fascicolo «{titolo}» dal {data} al {data}', permessi: [...scadenze, ...fascicoli] },
    { testo: 'Mostra la fonte della scadenza ID {id}', permessi: scadenze },
    { testo: 'Mostra le scadenze dai PDF dello studio', permessi: [...scadenze, ...fascicoli] },
    { testo: 'Mostra la lavorazione della scadenza ID {id}', permessi: [...agenda, ...scadenze] },
    { testo: 'Esporta tutte le scadenze del cliente {cliente} dal {data} al {data} in PDF', permessi: [...scadenze, ...fascicoli] },
    { testo: 'Completa le scadenze ID {primo id}, ID {secondo id}', permessi: scriveScadenze },
  ],
  '/scadenziario/nuova': [
    { testo: 'Crea una scadenza “Verifica documenti” per il 20/01/2027', permessi: scriveScadenze },
  ],
  '/scadenziario/calcola-termini': [
    { testo: 'Elenca i preset dello Scadenziario', permessi: scadenze },
    { testo: 'Elenca i modelli dei termini processuali', permessi: scadenze },
    { testo: 'Calcola il termine con il modello {codice} dal {data}', permessi: scadenze },
    { testo: 'Mostra lo storico dei calcoli dei termini processuali', permessi: scadenze },
    { testo: 'Verifica il calcolo del termine processuale ID {id calcolo}', permessi: scadenze },
    { testo: 'Crea la scadenza dal calcolo ID {id calcolo}', permessi: scriveScadenze },
    { testo: 'Calcola il termine dal {data}; preset appello_breve', permessi: scadenze },
  ],
}

export function esempiLexPerModulo(href: string, haPermesso: (permesso: string) => boolean): string[] {
  const [percorso, query] = href.split('#', 1)[0].split('?', 2)
  const chiave = percorso.replace(/\/+$/, '').toLowerCase() || '/'
  const tab = new URLSearchParams(query).get('tab')?.toLowerCase()
  const conParametri = tab ? `${chiave}?tab=${tab}` : chiave
  return (esempi[conParametri] || esempi[chiave] || [])
    .filter(esempio => esempio.permessi.every(haPermesso)
      && (!esempio.almenoUnGruppo || esempio.almenoUnGruppo.some(gruppo => gruppo.every(haPermesso))))
    .map(esempio => esempio.testo)
}
