"""Varianti W e WM del riconoscimento: l'istituto dalle schede di istituto, poi la regola (indice, Ollama e llama.cpp finti)."""
from __future__ import annotations

import json

import numpy as np
import pytest

from lex.harness import wiki
from tests.lex_riconoscimento_finto import CAPARRA, OPPOSIZIONE, embedding, risposta_finta, scelta, server  # noqa: F401


@pytest.fixture
def schede(embedding, monkeypatch, tmp_path):
    cartella = tmp_path / "wiki"
    cartella.mkdir()
    voci = [
        {"id": "ist-caparra", "titolo": "Caparra confirmatoria", "regole": ["caparra_confirmatoria"],
         "bm25": "caparra confirmatoria rogito venditore", "breve": "Caparra confirmatoria: il venditore non si presenta"},
        {"id": "ist-recesso", "titolo": "Recesso dal contratto", "regole": ["recesso_contratto", "con_recesso"],
         "bm25": "recesso contratto", "breve": "Recesso dal contratto"},
        {"id": "ist-monitorio", "titolo": "Decreto ingiuntivo", "regole": ["decreto_ingiuntivo", "mon_opposizione_di"],
         "bm25": "decreto ingiuntivo opposizione", "breve": "Decreto ingiuntivo e opposizione"},
    ]
    v = np.array([[1, 0, 0], [0.9, 0.1, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    np.save(cartella / "vettori.npy", v.astype(np.float16))
    (cartella / "schede.json").write_text(json.dumps({"schede": voci, "vettore_scheda": [0, 0, 1, 2]}))
    monkeypatch.setenv("LEX_WIKI_INDICE", str(cartella))
    wiki.azzera()
    yield embedding
    wiki.azzera()


def test_istituto_con_una_regola(schede):
    schede.vettore = [1.0, 0.0, 0.0]
    s = scelta(CAPARRA, "W")
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "schede"


def test_istituto_con_piu_regole_decidono_i_fatti(schede):
    schede.vettore = [0.0, 0.0, 1.0]
    s = scelta(OPPOSIZIONE, "W")             # «ho ricevuto un decreto ingiuntivo, voglio oppormi»
    assert s.regola[0] in {"mon_opposizione_di", "opposizione_decreto_ingiuntivo"}


def test_schede_vicine_incerte_chiedono_precisazione(schede, monkeypatch):
    monkeypatch.setattr(wiki, "SOGLIA_ALTA", 0.99)
    schede.vettore = [0.6, 0.6, 0.0]
    s = scelta(CAPARRA, "W")
    assert s.regola is None and set(s.precisazione[:2]) == {"caparra_confirmatoria", "recesso_contratto"}


def test_senza_indice_delle_schede_decidono_le_regole(monkeypatch):
    monkeypatch.delenv("LEX_WIKI_INDICE", raising=False)
    wiki.azzera()
    s = scelta(CAPARRA, "W")
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria"


def test_wm_il_modello_sceglie_fra_le_regole_delle_schede(schede, server):
    schede.vettore = [1.0, 0.0, 0.0]
    server.risposta = risposta_finta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    s = scelta(CAPARRA, "WM")
    richiesta = server.richieste[-1]
    assert "Istituti candidati" in richiesta["messages"][0]["content"]
    assert "Caparra confirmatoria: il venditore non si presenta" in richiesta["messages"][0]["content"]
    g = richiesta["grammar"]
    assert "caparra_confirmatoria" in g and "mon_opposizione_di" in g and "separazione_consensuale" not in g
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "classificatore fra schede"


def test_wm_scelta_fuori_dalle_schede_scartata(schede, server):
    schede.vettore = [1.0, 0.0, 0.0]
    server.risposta = risposta_finta('{"regola": "separazione_consensuale", "lato": null, "confidenza": "alta"}')
    s = scelta(CAPARRA, "WM")
    assert s.fonte == "regole"
