# Biblioteca «Codici e leggi» — trattati dell'Unione europea (30/11/2026)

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

Importazione (crea da sola un backup del database prima di scrivere):

    python -m lex.normativa.consultazione --source lex/normativa/integrazioni/biblioteca_20261130 \
        --db /data/normativa/codici_leggi.sqlite --updated-at 2026-11-30
