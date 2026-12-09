# Prima verifica del pilota

Collaudo del 9 dicembre 2026 su macchina di prova separata, non Hetzner e senza dati di studio.

- Quattro test Node: annullamento della richiesta precedente, stop dell'audio attivo, breve pausa nel turno con segnale sintetico a bassa energia, WAV PCM.
- Tre test Python: accessi/origin, annullamento del turno, fascicoli sintetici e distinzione accettazione/consegna.
- Voce in italiano sintetizzata per le domande, acquisizione virtuale in Chromium, riconoscimento e sintesi autentici sul server di prova. Il browser ha risposto ai tre casi, non è stata usata un'API vocale esterna. Il resolver attuale usa solo i fixture: non è ancora l'orchestratore Lex di IUSENTRA.
- Una singola sequenza Chromium ha misurato circa 338 ms dall'iniezione della seconda domanda allo stop osservato (include preroll del file e rilevazione del test). Dal rilevamento della fine del turno all'avvio dell'audio circa 1,60 s, 1,48 s e 1,28 s. Non è un benchmark di produzione e non include la finestra di silenzio per chiudere il turno. Un replay audio separato ha verificato che l'ID estraneo e l'ID inesistente ricevono la stessa risposta.
- Il microfono virtuale non misura l'eco fisico. Rimangono da eseguire le prove con microfono reale, cuffie e altoparlante, ripetizioni su Hetzner, valutazione umana della voce, collegamento autenticato all'orchestratore Lex e isolamento usando le autorizzazioni reali di IUSENTRA.
