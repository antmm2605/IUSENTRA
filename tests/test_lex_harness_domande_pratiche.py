"""Domande pratiche dette a voce (prove del 26/12/2026): la risposta arriva subito, con la norma vigente."""
from __future__ import annotations

import pytest

from tests.lex_materie_casi import controlla, risposta

CASI = [
    ("Quanto si può pignorare dello stipendio?", "es_limiti_pignoramento"),
    ("Si può pignorare la pensione?", "es_pensione_pignorabile"),
    ("Chi paga le spese se perdo la causa?", "proc_spese_di_causa"),
    ("Se vinco la causa mi rimborsano le spese dell'avvocato?", "proc_spese_di_causa"),
    ("Come funziona il patrocinio a spese dello Stato?", "proc_patrocinio_stato"),
    ("Qual è il limite di reddito per il gratuito patrocinio?", "proc_patrocinio_stato"),
    ("Il mio cliente è stato arrestato, che succede adesso?", "pen_arresto_convalida"),
    ("Quando si prescrive il reato di truffa?", "pen_prescrizione_reato"),
    ("Dopo quanti anni si prescrive un furto?", "pen_prescrizione_reato"),
    ("Cosa succede se non pago una multa?", "cds_multa_non_pagata"),
    ("Il cane del vicino mi ha morso, chi mi risarcisce?", "rc_danni_animali"),
    ("Ho avuto un incidente stradale, entro quando devo chiedere il risarcimento?", "rc_sinistro_termini"),
    ("Mio marito non mi versa il mantenimento, cosa posso fare?", "fam_mantenimento_non_pagato"),
    ("Come si contesta un testamento falso?", "suc_testamento_falso"),
    ("Posso registrare una telefonata di nascosto?", "prova_registrazione_conversazione"),
    ("Posso disdire un contratto di affitto prima della scadenza?", "loc_recesso_conduttore"),
    ("Il mio cliente ha ricevuto una cartella esattoriale, che possiamo fare?", "risc_cartella_ricevuta"),
    ("Mi è arrivata una cartella dell'Agenzia delle Entrate Riscossione: cosa devo fare?", "risc_cartella_ricevuta"),
]


@pytest.mark.parametrize("frase,regola", CASI)
def test_domanda_pratica(frase, regola):
    controlla(frase, regola)


@pytest.mark.parametrize("frase,parole", [
    ("Quanto si può pignorare dello stipendio?", ("un quinto", "metà", "mille euro", "triplo")),
    ("Chi paga le spese se perdo la causa?", ("chi perde", "compensar")),
    ("Come funziona il patrocinio a spese dello Stato?", ("13.659,64", "carta semplice")),
    ("Il mio cliente è stato arrestato, che succede adesso?", ("quarantotto ore", "difensore", "liberazione")),
    ("Quando si prescrive il reato di truffa?", ("sei anni", "un quarto", "primo grado")),
    ("Cosa succede se non pago una multa?", ("sessanta giorni", "trenta per cento", "metà del massimo")),
    ("Il cane del vicino mi ha morso, chi mi risarcisce?", ("proprietario", "caso fortuito", "cinque anni")),
    ("Ho avuto un incidente stradale, entro quando devo chiedere il risarcimento?", ("due anni", "novanta")),
    ("Mio marito non mi versa il mantenimento, cosa posso fare?", ("precetto", "trenta giorni", "reato")),
    ("Come si contesta un testamento falso?", ("12307/2015", "querela di falso", "prova")),
    ("Posso registrare una telefonata di nascosto?", ("36747/2003", "partecipa", "reato")),
    ("Il mio cliente ha ricevuto una cartella esattoriale, che possiamo fare?", ("sessanta giorni", "ottantaquattro rate",
                                                                                 "contributi previdenziali")),
])
def test_la_risposta_contiene_la_sostanza(frase, parole):
    testo = risposta(frase).testo
    for parola in parole:
        assert parola in testo, (parola, testo[:1500])


@pytest.mark.parametrize("frase,mai", [
    ("Devo pignorare il conto del debitore, come procedo?", "es_limiti_pignoramento"),
    ("Mi hanno pignorato lo stipendio con un atto notificato il 10/11/2026: come mi oppongo?", "es_limiti_pignoramento"),
    ("Voglio ridurre il mantenimento perché ho perso il lavoro", "fam_mantenimento_non_pagato"),
    ("Il condominio vieta di tenere cani", "rc_danni_animali"),
    ("Entro quando posso fare ricorso contro una multa per eccesso di velocità?", "cds_multa_non_pagata"),
    ("In quanto tempo si prescrive un credito di lavoro?", "pen_prescrizione_reato"),
    ("Che spese straordinarie paga il padre dei bambini?", "proc_spese_di_causa"),
    ("Devo registrare un contratto di affitto all'Agenzia delle Entrate", "prova_registrazione_conversazione"),
])
def test_non_prende_le_domande_vicine(frase, mai):
    r = risposta(frase)
    assert r is None or r.regola != mai, r.regola


def test_sono_riconosciute_come_domande_frequenti():
    from lex.harness.fattispecie.materia_domande_frequenti import domanda_frequente

    for frase, regola in CASI:
        assert regola == "loc_recesso_conduttore" or domanda_frequente(frase), frase
