# Biblioteca «Codici e leggi» — trattati UE e decreti legislativi 151/2015 e 23/2011 (30/11/2026)

3 atti, versioni consolidate pubblicate nella Gazzetta ufficiale dell'Unione europea C 202 del 7 giugno 2016
(ultima versione consolidata ufficiale), testo italiano scaricato il 30/11/2026 dall'Ufficio delle pubblicazioni
dell'UE (`publications.europa.eu/resource/celex/<CELEX>`, XHTML ufficiale) e diviso in articoli con
`scripts/eurlex_trattati_a_jsonl.py` (`lex/normativa/ue_trattati.py`). Il collegamento «Fonte ufficiale» di ogni
articolo porta a EUR-Lex.

- TUE — Trattato sull'Unione europea, CELEX 12016M/TXT, artt. 1-55
- TFUE — Trattato sul funzionamento dell'Unione europea, CELEX 12016E/TXT, artt. 1-358
- Carta dei diritti fondamentali dell'Unione europea, CELEX 12016P/TXT, artt. 1-54

Esclusi preambolo, protocolli, allegati, dichiarazioni, firme e spiegazioni. La riga «(ex articolo … del TCE)» del
TFUE resta in testa al testo dell'articolo.

I regolamenti UE (GDPR, Bruxelles I-bis, Roma I e II, notificazione 2020/1784, successioni 650/2012, Bruxelles
II-ter, ingiunzione europea, controversie di modesta entità, insolvenza 2015/848, AI Act e altri) sono già nella
biblioteca dalla 2.436.11 (`lex/normativa/ue_regolamenti.py`, `tools/ue_regolamenti_scarica.py`).

Il d.lgs. 151/2015 comprende 43 articoli dal testo Normattiva acquisito il 30/11/2026.
Serve anche al collegamento dall’omonimo calcolatore di revoca delle dimissioni (art. 26).

Il d.lgs. 23/2011 comprende i 14 articoli del testo Normattiva acquisito il 30/11/2026.
L’art. 3 è il primo risultato per «cedolare secca» quando la raccolta è disponibile.

Importazione (crea da sola un backup del database prima di scrivere):

    python -m lex.normativa.consultazione --source lex/normativa/integrazioni/biblioteca_20261130 \
        --db /data/normativa/codici_leggi.sqlite --updated-at 2026-11-30

Per il rilascio Hetzner, eseguire l'importazione nella biblioteca persistente montata dal
container applicativo. La destinazione è quella restituita da
`lex.retrieval.normativa_catalog.consultation_path()`. Prima di procedere, verificare che
sia il file esistente della biblioteca «Codici e leggi» e che il volume abbia spazio per
una copia SQLite completa più l'indice. Usare il pacchetto incluso nella stessa immagine:

    sudo docker exec iusentra-app /venv/bin/python -m lex.normativa.consultazione \
        --source /app/lex/normativa/integrazioni/biblioteca_20261130 \
        --db PERCORSO_DELLA_BIBLIOTECA_PERSISTENTE --updated-at 2026-11-30

Conservare il percorso di backup restituito e verificare nel catalogo Carta (54), TUE
(55), TFUE (358), d.lgs. 151/2015 (43) e d.lgs. 23/2011 (14), poi aprire l'articolo 267 TFUE e il collegamento
all'articolo 26 dal calcolatore e l’articolo 3 del d.lgs. 23/2011 dalla ricerca «cedolare secca».
Non rilanciare il comando se tutte le raccolte
sono già complete. Un secondo passaggio sullo stesso pacchetto non aggiunge articoli.
