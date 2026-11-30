"""Variante C del riconoscimento: prima le regole, il classificatore dove tacciono o sono incerte (server finto)."""
from __future__ import annotations

import json

import pytest

from lex.harness import classificatore, rispondi
from lex.harness.significato import strumento_indicato
from tests.lex_riconoscimento_finto import (CAPARRA, OPPOSIZIONE, risposta_finta as _risposta, scelta as _scelta,  # noqa: F401
                                            server, solo_regole as _solo_regole)


@pytest.fixture(autouse=True)
def _variante_c(monkeypatch):
    monkeypatch.setenv("LEX_RICONOSCIMENTO", "C")      # anche rispondi() usa la variante C


def test_confidenza_alta_confermata_dalle_regole(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    s = _scelta(CAPARRA, "C")
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "classificatore+regole"


def test_confidenza_alta_le_regole_correggono_il_lato(server):
    # Il modello propone il ricorso per decreto ingiuntivo, ma chi scrive l'ha ricevuto: vale la difesa delle regole.
    server.risposta = _risposta('{"regola": "decreto_ingiuntivo", "lato": "attivo", "confidenza": "alta"}')
    s = _scelta(OPPOSIZIONE, "C")
    assert s.regola[0] != "decreto_ingiuntivo"
    assert s.regola[0] == _solo_regole(OPPOSIZIONE)[0]


SILENZIO = "Il compratore si è tirato indietro all'ultimo momento: posso tenermi la somma che mi aveva dato?"


def test_confidenza_alta_propone_dove_le_regole_tacciono(server):
    assert _solo_regole(SILENZIO) is None
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    s = _scelta(SILENZIO, "C")
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "classificatore+regole"


def test_confidenza_bassa_dove_le_regole_tacciono_chiede_precisazione(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}', prob=0.5,
                                alternative=[("recesso_contr", 0.3)])
    s = _scelta(SILENZIO, "C")
    assert s.regola is None and s.precisazione == ("caparra_confirmatoria", "recesso_contratto")


def test_regole_incerte_e_modello_in_disaccordo_chiede_precisazione(server):
    # Le regole riconoscono a fatica la garanzia del consumatore (punteggio basso), il modello la caparra: si chiede.
    testo = "Come si scioglie un vincolo così? Il compratore si è tirato indietro e io avevo incassato la somma a garanzia."
    regole = _solo_regole(testo)
    assert regole is not None and regole[0] != "caparra_confirmatoria"
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    s = _scelta(testo, "C")
    assert s.regola is None and s.precisazione[:2] == ("caparra_confirmatoria", regole[0])


PRECARIA = ("Insegnante precaria da nove anni con contratti a tempo determinato rinnovati ogni settembre dal Ministero: "
            "posso chiedere il risarcimento per l'abuso dei contratti?")


def test_regole_sicure_e_modello_incerto_decidono_le_regole(server):
    server.risposta = _risposta('{"regola": "pi_carta_docente", "lato": "attivo", "confidenza": "alta"}', prob=0.6)
    s = _scelta(PRECARIA, "C")
    assert s.regola[0] == "pi_abuso_termine" and s.fonte == "regole"


def test_regole_sicure_e_modello_sicuro_in_disaccordo_chiede_precisazione(server):
    server.risposta = _risposta('{"regola": "pi_carta_docente", "lato": "attivo", "confidenza": "alta"}')
    s = _scelta(PRECARIA, "C")
    assert s.regola is None and s.precisazione == ("pi_abuso_termine", "pi_carta_docente")


def test_lato_che_non_si_capisce_decide_il_modello(server):
    testo = "Decreto ingiuntivo da 8.000 euro: come si procede?"
    assert _solo_regole(testo)[0] == "decreto_ingiuntivo"
    server.risposta = _risposta('{"regola": "mon_opposizione_di", "lato": "passivo", "confidenza": "alta"}')
    s = _scelta(testo, "C")
    assert s.regola[0] == "mon_opposizione_di" and s.fonte == "classificatore"


def test_confidenza_bassa_chiede_la_precisazione_fra_le_prime_scelte(server):
    # Il modello esita fra recesso e caparra, le regole (incerte) dicono caparra: si chiede di scegliere.
    server.risposta = _risposta('{"regola": "recesso_contratto", "lato": "attivo", "confidenza": "alta"}', prob=0.45,
                                alternative=[("caparra_conf", 0.30)])
    s = _scelta(CAPARRA, "C")
    assert s.regola is None and s.precisazione[:2] == ("recesso_contratto", "caparra_confirmatoria")
    r = rispondi(CAPARRA)
    assert r.tipo == "chiarimento" and r.regola == "chiarimento_strumento"
    scelte = r.registro["scelte"]
    assert 2 <= len(scelte) <= 3
    # ogni scelta, rimandata, porta allo strumento indicato senza passare dal classificatore
    assert [strumento_indicato(x) for x in scelte[:2]] == ["recesso_contratto", "caparra_confirmatoria"]


def test_confidenza_bassa_ma_concorde_con_le_regole_risponde(server):
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}', prob=0.5)
    s = _scelta(CAPARRA, "C")
    assert s.regola[0] == "caparra_confirmatoria" and not s.precisazione


def test_domanda_vaga_con_candidati_del_modello(server):
    testo = "ho un problema con il mio vicino"
    server.risposta = _risposta(json.dumps({"regola": None, "precisazione": "Che cosa fa il vicino?",
                                            "candidati": ["dr_negatoria", "dr_regolamento_confini"]}))
    s = _scelta(testo, "C")
    if _solo_regole(testo) is None:
        assert s.regola is None and s.precisazione == ("dr_negatoria", "dr_regolamento_confini")


def test_norme_e_risposta_restano_delle_regole(server):
    # Con il modello acceso e concorde la risposta è identica a quella delle sole regole (norme deterministiche).
    server.risposta = _risposta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    acceso = rispondi(CAPARRA)
    assert acceso.registro["0_scelta_strumento"]["fonte"] == "classificatore+regole"
    classificatore.azzera()
    import os
    os.environ.pop("LEX_CLASSIFICATORE_URL")
    spento = rispondi(CAPARRA)
    assert acceso.testo == spento.testo and acceso.norme_verificate == spento.norme_verificate
