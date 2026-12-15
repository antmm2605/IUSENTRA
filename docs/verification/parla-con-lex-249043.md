# Parla con Lex 2.490.43 — contesto del fascicolo

## Problema riprodotto

Nella versione pubblicata il pannello principale di Lex, aperto dalla scheda
Agenda, poteva perdere il fascicolo selezionato. Una richiesta naturale come
«la causa aperta» non veniva inoltre riconosciuta quando mancava la formula
«che sto».

La prova automatica usa esclusivamente identificativi e contenuti sintetici.
Nessun dato, documento o riferimento dello studio è riportato in questo file.

## Correzione

- il widget canonico ricava il fascicolo dal collegamento governato della
  scheda Agenda selezionata;
- `caseId` e `linkedCaseId` entrano nel contesto della chat, ma il backend
  riconvalida utente, tenant, permesso e visibilità prima della lettura;
- il sorgente React coincide con quello già attestato dal bundle pubblicato;
- il riconoscimento del riferimento naturale ammette anche «causa aperta».

## Verifiche locali

- 130 test Python mirati: positivi;
- test funzionale JavaScript del contesto Agenda: positivo;
- contratti React e TypeScript: positivi;
- sintassi JavaScript e controllo delle differenze: positivi;
- impronta SHA-256 di `AgendaPage.tsx` concordante con la provenienza del
  bundle remoto.
- chiave cache dello script Lex allineata alla sua impronta in entrambe le
  shell, dopo la regressione rilevata dallo shard core remoto.

## Seconda verifica locale sulla base facc652

La selezione da sola non bastava. Le domande sulla pratica aperta potevano
ricevere il quadro generale anche quando indicavano una sezione precisa.
Con dati sintetici abbiamo provato i percorsi documenti, attività, depositi,
conto economico e stato telematico nel colloquio rapido e in Lex AI.
Il colloquio rapido usa il conto già disponibile per il profilo e distingue
un aggiornamento in corso. Lo stato telematico si riferisce ai riscontri
registrati. La prova non effettua consultazioni esterne.

Sono passati 172 test Python nei moduli test_lex_lettura_norme,
test_lex_colloquio_orario_note, test_lex_widget_contract, test_lex_fascicolo_accesso,
test_lex_lettura_email e test_lex_lettura_fascicolo. Sono passati anche
i 12 test Node sulle correzioni e il controllo locale di rendering.
La verifica Playwright delle due viste Agenda è affidata alla CI.

## Verifica dei rinvii cumulativi sulla base 325f469

I test sintetici coprono il nome esatto dopo il saluto e la rettifica, la
selezione di un file inesistente e il rischio di riutilizzare la fonte precedente.
Per i rinvii con più elenchi di procedimenti il controllo richiede un RG
completo in testata, un solo gruppo corrispondente e una clausola leggibile.
Con OCR, richieste di parte o gruppi ambigui Lex deve astenersi dall'attribuire
date. Il controllo riguarda le formulazioni coperte dai test. Restano necessari
il confronto con l'originale e il collaudo dopo il deploy.

## Stato e limiti

CI completa, deploy dello stesso SHA e accettazione sulla versione installata
restano obbligatori. La verifica reale deve essere eseguita soltanto nella
sessione autorizzata, in sola lettura, senza trascrivere dati nel repository,
nei report, in Colab o in servizi esterni.
