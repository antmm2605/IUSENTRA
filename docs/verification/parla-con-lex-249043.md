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

## Stato e limiti

CI completa, deploy dello stesso SHA e accettazione sulla versione installata
restano obbligatori. La verifica reale deve essere eseguita soltanto nella
sessione autorizzata, in sola lettura, senza trascrivere dati nel repository,
nei report, in Colab o in servizi esterni.
