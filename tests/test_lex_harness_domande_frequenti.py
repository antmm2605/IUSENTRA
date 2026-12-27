"""Domande generali fatte a voce (prove del 26/12/2026): risposta subito con la norma vigente, senza far scegliere."""
from __future__ import annotations

import pytest

from tests.lex_materie_casi import controlla, risposta

CASI = [
    ("Quanto tempo ho per fare appello?", "imp_appello_termini"),
    ("Entro quando si propone l'appello?", "imp_appello_termini"),
    ("Quali sono i termini per il ricorso in cassazione?", "imp_cassazione_termini"),
    ("Quanti giorni ho per il ricorso in cassazione?", "imp_cassazione_termini"),
    ("In quanto tempo si prescrive un credito di lavoro?", "lav_prescrizione_crediti"),
    ("Gli stipendi non pagati di sei anni fa sono prescritti?", "lav_prescrizione_crediti"),
    ("Dopo quanti anni si prescrive il TFR?", "lav_tfr"),
    ("Posso licenziare un dipendente in malattia?", "lav_licenziamento_malattia"),
    ("Il mio dipendente è malato da otto mesi: posso licenziarlo?", "lav_licenziamento_malattia"),
    ("Contratto a tempo determinato scaduto il 31/10/2026: entro quando il lavoratore deve impugnarlo?",
     "lav_impugnazione_contratto_termine"),
    ("Entro quanto si impugna un contratto a termine?", "lav_impugnazione_contratto_termine"),
    ("Sentenza di apertura della liquidazione giudiziale pubblicata il 05/11/2026: entro quando devo depositare la domanda di "
     "ammissione al passivo per il mio cliente creditore?", "crisi_ammissione_passivo"),
    ("Come faccio l'insinuazione al passivo?", "crisi_ammissione_passivo"),
    ("Quanti giorni ho per impugnare una multa?", "cds_termini_multa"),
    ("Entro quando posso fare ricorso contro una multa per eccesso di velocità?", "cds_termini_multa"),
    ("Se l'erede non ha accettato con beneficio d'inventario, risponde dei debiti del defunto anche oltre il valore dei beni "
     "ricevuti?", "suc_debiti_ereditari"),
    ("Gli eredi devono pagare i debiti del padre?", "suc_debiti_ereditari"),
    ("Adunanza plenaria del Consiglio di Stato sul risarcimento del danno da provvedimento illegittimo e rapporto con l'azione di "
     "annullamento", "amm_risarcimento_interessi_legittimi"),
    ("Il titolo esecutivo non è stato notificato prima del precetto: il pignoramento è automaticamente nullo?",
     "es_titolo_non_notificato"),
    ("Assisto un'azienda che ha ricevuto un'ordinanza-ingiunzione del Garante notificata il 15/11/2026: entro quando faccio "
     "opposizione in tribunale?", "priv_opposizione_garante"),
]


@pytest.mark.parametrize("frase,regola", CASI)
def test_domanda_frequente(frase, regola):
    controlla(frase, regola)


@pytest.mark.parametrize("frase,parole", [
    ("Quanto tempo ho per fare appello?", ("trenta giorni", "sei mesi", "quarantacinque", "tributario")),
    ("Quali sono i termini per il ricorso in cassazione?", ("sessanta giorni", "sei mesi", "quarantacinque")),
    ("In quanto tempo si prescrive un credito di lavoro?", ("cinque anni", "dalla fine del rapporto", "36197/2023")),
    ("Posso licenziare un dipendente in malattia?", ("comporto", "giusta causa", "12568/2018")),
    ("Contratto a tempo determinato scaduto il 31/10/2026: entro quando il lavoratore deve impugnarlo?",
     ("centottanta giorni", "29/04/2027")),
    ("Quanti giorni ho per impugnare una multa?", ("Trenta giorni", "sessanta giorni", "prefetto")),
    ("Assisto un'azienda che ha ricevuto un'ordinanza-ingiunzione del Garante notificata il 15/11/2026: entro quando faccio "
     "opposizione in tribunale?", ("trenta giorni", "15/12/2026")),
])
def test_la_risposta_contiene_la_sostanza(frase, parole):
    testo = risposta(frase).testo
    for parola in parole:
        assert parola in testo, (parola, testo[:1500])


@pytest.mark.parametrize("frase,mai", [
    ("Sentenza civile notificata il 04/12/2026: entro quando propongo appello?", "imp_appello_termini"),
    ("Devo fare appello a una sentenza penale: entro quando?", "imp_appello_termini"),
    ("Mi hanno licenziato mentre ero in malattia: come impugno?", "lav_licenziamento_malattia"),
    ("Come si rinuncia all'eredità se ci sono debiti?", "suc_debiti_ereditari"),
    ("Entro quando impugno l'ordinanza-ingiunzione del prefetto?", "cds_termini_multa"),
    ("Docente precario con contratti a termine reiterati: entro quando agisco contro il Ministero?",
     "lav_impugnazione_contratto_termine"),
    ("Voglio chiedere i danni per la caduta in una buca del Comune", "amm_risarcimento_interessi_legittimi"),
])
def test_le_domande_su_un_caso_preciso_restano_ai_loro_strumenti(frase, mai):
    r = risposta(frase)
    assert r is None or r.regola != mai, r.regola
