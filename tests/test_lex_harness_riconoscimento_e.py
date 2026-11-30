"""Variante E del riconoscimento: le regole e i vicini propongono 5 candidati, il classificatore sceglie fra quelli."""
from __future__ import annotations

from tests.lex_riconoscimento_finto import (CAPARRA, embedding, risposta_finta, scelta, server)  # noqa: F401


def test_modello_sceglie_solo_fra_i_candidati(server, embedding):
    embedding.vettore = [0.0, 1.0, 0.0]                      # i vicini propongono il recesso
    server.risposta = risposta_finta('{"regola": "recesso_contratto", "lato": "attivo", "confidenza": "alta"}')
    s = scelta(CAPARRA, "E")
    grammatica = server.richieste[-1]["grammar"]
    assert "caparra_confirmatoria" in grammatica and "recesso_contratto" in grammatica   # regole + vicini
    assert "separazione_consensuale" not in grammatica
    assert s.regola[0] == "recesso_contratto" and s.fonte == "classificatore fra candidati"


def test_scelta_fuori_dai_candidati_scartata_decidono_le_regole(server, embedding):
    embedding.vettore = [1.0, 0.0, 0.0]
    server.risposta = risposta_finta('{"regola": "separazione_consensuale", "lato": null, "confidenza": "alta"}')
    s = scelta(CAPARRA, "E")
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria"


def test_confidenza_bassa_precisazione_fra_i_candidati(server, embedding):
    embedding.vettore = [0.0, 1.0, 0.0]
    server.risposta = risposta_finta('{"regola": "recesso_contratto", "lato": "attivo", "confidenza": "alta"}', prob=0.4)
    s = scelta(CAPARRA, "E")
    assert s.regola is None and s.precisazione[0] == "recesso_contratto" and "caparra_confirmatoria" in s.precisazione
