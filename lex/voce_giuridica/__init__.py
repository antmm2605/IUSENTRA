"""Voce giuridica di Lex: pronuncia del linguaggio legale e comprensione del parlato giuridico.

Funzioni pubbliche (stabili, usabili dal colloquio, dalla chiamata e dalla chat):

- ``pronuncia(testo, per_esteso=False)``: testo scritto → testo per la sintesi vocale, letto come un avvocato
  («art. 2051 c.c.» → «articolo duemilacinquantuno del codice civile»);
- ``domanda_da_parlato(testo)``: trascrizione del riconoscimento vocale → domanda scritta per Lex
  («articolo duemila cinquantuno codice civile» → «art. 2051 c.c.»);
- ``chiede_lettura_per_esteso(domanda)``: la domanda chiede di leggere un codice fiscale, un IBAN o una targa;
- ``codici_riservati(testo, per_esteso)``: scioglie o nasconde codici fiscali, partite IVA, IBAN e targhe;
- ``lettera_per_lettera(codice)``: lettura lettera per lettera di un codice;
- ``in_lettere(numero)``: numero detto per intero.

Le voci (sigle, fonti, organi, abbreviazioni, latinismi) sono dichiarate in ``dizionario.json`` e si governano lì.
Tutto è locale e deterministico: nessun servizio esterno, nessun modello.
"""
from lex.voce_giuridica.ascolto import domanda_da_parlato
from lex.voce_giuridica.numeri import in_lettere
from lex.voce_giuridica.pronuncia import chiede_lettura_per_esteso, codici_riservati, lettera_per_lettera, pronuncia

__all__ = ["chiede_lettura_per_esteso", "codici_riservati", "domanda_da_parlato", "in_lettere", "lettera_per_lettera", "pronuncia"]
