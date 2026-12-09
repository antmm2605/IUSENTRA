# Rettifica delle verifiche automatiche

9 dicembre 2026.

Il conteggio corretto per le verifiche dei commit `6c70bdae` e `b93a02c2`
è **269 casi eseguiti sul backend PostgreSQL di prova**. Il precedente
numero 278 comprendeva nove casi che citavano PostgreSQL nel nome ma
verificavano SQLite, configurazione o identità in memoria. Questa nota
rettifica quel conteggio nei verbali precedenti.

I due test aggiornati riconoscono il nuovo percorso delle copie di backup.
Tutte le 152 asserzioni precedenti sono conservate, con cinque controlli
aggiuntivi. Le prove locali hanno ottenuto 36 casi passati, nessun errore
o fallimento e 12 varianti PostgreSQL non eseguite in quell'ambiente.

Questi risultati riguardano i test. La CI completa della nuova revisione
e la verifica del rilascio rimangono obbligatorie.
