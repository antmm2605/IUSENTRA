"""Modalità S: lo strumento scritto nella domanda scioglie il dubbio fra gemelli (lex/harness/nomi_espliciti.py).

Collaudo in chat del 07/12/2026 (giro 3): «Serve una precisazione» anche con lo strumento scritto («proporre appello»,
«impugnare la delibera», «ricorso al TAR», «Corte di giustizia tributaria»). Il nome scritto decide solo con rito e
parte coerenti; nel dubbio (rito non scritto, due nomi, nome negato, parte opposta) Lex continua a chiedere.
"""
from __future__ import annotations

import pytest

from lex.harness import vicini
from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import scegli_scelta
from lex.harness.nomi_espliciti import scelta_dal_nome, strumento_scritto
from lex.harness.normalizzazione import normalizza_richiesta


@pytest.mark.parametrize("testo,candidati,attesa", [
    ("Il tribunale ha rigettato la nostra domanda di risarcimento per i danni da infiltrazioni; la sentenza è stata "
     "notificata il 3 novembre. Voglio fare appello: entro quando?", ["cau_reclamo", "civ_appello"], "civ_appello"),
    ("La corte d'appello ci ha dato torto sulla servitù di passaggio: vogliamo andare in cassazione civile, entro "
     "quando?", ["civ_cassazione", "civ_appello"], "civ_cassazione"),
    ("Imputato condannato anche in secondo grado per truffa: voglio ricorrere per cassazione per vizio di motivazione.",
     ["pen_cassazione", "pen_appello"], "pen_cassazione"),
    ("La corte di giustizia tributaria di primo grado ha respinto il nostro ricorso contro la cartella. Come si impugna "
     "la sentenza e in quanto tempo?", ["appello_tributario", "ricorso_tributario"], "appello_tributario"),
    ("Avviso di accertamento IRPEF notificato il 10/07/2026: entro quando devo proporre ricorso alla Corte di giustizia "
     "tributaria?", ["ricorso_tributario", "appello_tributario"], "ricorso_tributario"),
    ("Diniego di permesso di costruire notificato il 16/07/2026: entro quando posso proporre ricorso al TAR?",
     ["ricorso_tar", "ricorso_straordinario"], "ricorso_tar"),
    ("Sentenza di divorzio notificata il 10/11/2026: entro quando posso proporre appello?",
     ["civ_appello", "pen_appello"], "civ_appello"),
    ("Sentenza del Tribunale monocratico letta in udienza il 10/11/2026 con riserva di motivazione in 90 giorni: entro "
     "quando si propone appello?", ["civ_appello", "pen_appello"], "pen_appello"),
    ("Vorrei la messa alla prova, non il patteggiamento: il mio avvocato dice che sono nei limiti di pena.",
     ["pen_messa_alla_prova", "pen_abbreviato", "pen_patteggiamento"], "pen_messa_alla_prova"),
    ("Non voglio rinunciare all'eredità di mio padre: voglio accettarla con beneficio d'inventario perché ci sono debiti.",
     ["suc_beneficio_inventario", "suc_rinuncia_eredita"], "suc_beneficio_inventario"),
    ("Ho presentato querela per lesioni contro il vicino, ma ci siamo chiariti e voglio ritirarla.",
     ["pen_remissione_querela", "pen_opposizione_archiviazione"], "pen_remissione_querela"),
    ("La sentenza del Tribunale di Pavia che ha respinto la nostra domanda di risarcimento ci è stata notificata il "
     "05/11/2026. Non vogliamo andare in Cassazione, vogliamo l'appello: entro quando?",
     ["civ_appello", "civ_cassazione"], "civ_appello"),
    # Q41 del collaudo: il datore convenuto nel rito del lavoro si difende con la memoria (art. 416 c.p.c.).
    ("Assisto il datore di lavoro: il dipendente ha impugnato il licenziamento per giusta causa con ricorso. Entro "
     "quando mi costituisco e cosa devo dedurre?", ["difesa_datore_lavoro", "comparsa_risposta"], "difesa_datore_lavoro"),
])
def test_il_nome_scritto_con_rito_coerente_decide(testo, candidati, attesa):
    assert scelta_dal_nome(candidati, testo) == attesa


@pytest.mark.parametrize("testo,candidati", [
    # Rito non scritto: «appello» non dice se civile o penale (la demolizione può essere una pena accessoria).
    ("La sentenza mi condanna a demolire la tettoia del giardino: posso fare appello e in quanto tempo?",
     ["pen_appello", "civ_appello"]),
    # Nessuno strumento scritto.
    ("Abbiamo perso anche in secondo grado e il cliente vuole andare avanti: entro quando e davanti a chi?",
     ["civ_cassazione", "pen_cassazione", "civ_appello"]),
    # Due strumenti scritti.
    ("Meglio il patteggiamento o il rito abbreviato per il mio assistito imputato di furto?",
     ["pen_patteggiamento", "pen_abbreviato"]),
    # Il nome dell'oggetto («caparra confirmatoria») non è uno strumento scelto: il dubbio resta.
    ("Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?",
     ["con_esecuzione_2932", "caparra_confirmatoria", "con_risoluzione"]),
    # Querelato che vuole restituire il denaro: difesa o condotte riparatorie, si chiede.
    ("Il mio assistito è stato querelato dal cognato per una truffa sui lavori di casa, vuole restituire tutti i soldi "
     "prima del processo.", ["pen_condotte_riparatorie", "pen_difesa_querelato"]),
    # Penale e civile insieme: si chiede.
    ("Il giudice penale ha condannato l'imputato e il giudice civile ha respinto la domanda di risarcimento del contratto: "
     "posso proporre appello?", ["civ_appello", "pen_appello"]),
])
def test_nel_dubbio_si_continua_a_chiedere(testo, candidati):
    assert scelta_dal_nome(candidati, testo) is None


def test_corte_d_appello_e_grado_gia_fatto_non_nome_dell_appello():
    testo = "La Corte d'appello di Firenze ha confermato la condanna civile del contratto: cosa facciamo adesso?"
    assert strumento_scritto("civ_appello", testo) is False


@pytest.fixture
def vicini_finti(monkeypatch):
    stato: dict = {"esito": None}

    def imposta(regola, confidenza=0.9, candidati=()):
        stato["esito"] = vicini.EsitoVicini(regola, None, confidenza, tuple(x for x, _ in candidati), 0.8,
                                            tuple(q for _, q in candidati))

    monkeypatch.setenv("LEX_RICONOSCIMENTO", "S")
    monkeypatch.delenv("LEX_SICURA_GEMELLI", raising=False)
    monkeypatch.setenv("LEX_WIKI_INDICE", "")
    monkeypatch.setattr(vicini, "riconosci", lambda _t: stato["esito"])
    monkeypatch.setattr(vicini, "conosce", lambda regola: True)  # i vicini sono finti: l'indice del PC non conta
    return imposta


def _scelta(testo: str):
    return scegli_scelta(comprendi(testo), leggi_fatti(normalizza_richiesta(testo)))


def test_modalita_s_risponde_con_lo_strumento_scritto(vicini_finti):
    testo = ("Il tribunale ha rigettato la nostra domanda di risarcimento per i danni da infiltrazioni; la sentenza è "
             "stata notificata il 3 novembre. Voglio fare appello: entro quando?")
    vicini_finti("civ_appello", 0.56, [("cau_reclamo", 0.3), ("civ_cassazione", 0.1)])
    s = _scelta(testo)
    assert s.regola is not None and s.regola[0] == "civ_appello" and not s.precisazione


def test_modalita_s_chiede_ancora_senza_rito_scritto(vicini_finti, monkeypatch):
    testo = "La sentenza mi condanna a demolire la tettoia del giardino: posso fare appello e in quanto tempo?"
    vicini_finti("pen_appello", 0.5, [("civ_appello", 0.45)])
    s = _scelta(testo)
    assert s.regola is None and {"pen_appello", "civ_appello"} <= set(s.precisazione)
    # Interruttore prudente: con LEX_SICURA_GEMELLI=sempre si chiede comunque, anche con il nome scritto.
    monkeypatch.setenv("LEX_SICURA_GEMELLI", "sempre")
    vicini_finti("civ_appello", 0.56, [("civ_cassazione", 0.3)])
    assert _scelta("Il tribunale ha rigettato la domanda di risarcimento danni: voglio fare appello.").regola is None


def test_istituto_nominato_e_scritto_si_risponde(vicini_finti):
    # Prova in chat 09/12/2026: «Spiegami il rinvio pregiudiziale» chiedeva fra rinvio e giustizia riparativa.
    vicini_finti("ue_rinvio_pregiudiziale", 0.3, [("pen_giustizia_riparativa", 0.25)])
    s = _scelta("Spiegami il rinvio pregiudiziale alla Corte di giustizia")
    assert s.regola is not None and s.regola[0] == "ue_rinvio_pregiudiziale" and not s.precisazione
