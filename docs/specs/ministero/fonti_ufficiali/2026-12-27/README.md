# Fonti consultate il 27/12/2026

| File | Fonte ufficiale | Uso nel software |
|---|---|---|
| `dm147_2022_tabelle.json` | D.M. 13 agosto 2022, n. 147, tabelle allegate, Gazzetta Ufficiale n. 236 dell'8 ottobre 2022, atto 22G00157 (<https://www.gazzettaufficiale.it/eli/id/2022/10/08/22G00157/sg>) | Confronto automatico, colonna per colonna, con le tariffe del software: `tests/test_tariffario_tabelle_ufficiali.py` |

Il file riporta le tabelle a scaglioni di valore (1-14, 16-26, 20-bis e 25-bis). La tabella 15
(giudizi penali) non dipende dal valore della causa e non è compresa. La Gazzetta segnala per
l'atto le voci «Avviso di rettifica» ed «Errata corrige» solo come intestazioni della pagina,
senza alcun avviso collegato.
