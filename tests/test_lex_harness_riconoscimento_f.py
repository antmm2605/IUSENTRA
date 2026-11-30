"""Variante F del riconoscimento: vicini più prossimi con embeddinggemma (indice e Ollama finti)."""
from __future__ import annotations

from lex.harness import vicini
from tests.lex_riconoscimento_finto import CAPARRA, embedding, scelta  # noqa: F401


def test_vicini_vicini_alla_caparra(embedding):
    embedding.vettore = [1.0, 0.05, 0.0]
    e = vicini.riconosci(CAPARRA)
    assert e.regola == "caparra_confirmatoria" and e.lato == "attivo" and e.confidenza > 0.5
    s = scelta(CAPARRA, "F")
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "vicini"


def test_vicini_incerti_chiedono_precisazione(embedding, monkeypatch):
    monkeypatch.setattr(vicini, "SOGLIA_ALTA", 0.9)
    embedding.vettore = [0.7, 0.7, 0.0]          # a metà fra caparra e recesso
    s = scelta(CAPARRA, "F")
    assert s.regola is None and set(s.precisazione) == {"caparra_confirmatoria", "recesso_contratto"}


def test_vicino_negativo_nessuna_regola(embedding):
    embedding.vettore = [0.0, 0.0, 1.0]
    s = scelta("mi può aiutare?", "F")
    assert s.regola is None and not s.precisazione


def test_senza_indice_decidono_le_regole(monkeypatch):
    monkeypatch.delenv("LEX_VICINI_INDICE", raising=False)
    vicini.azzera()
    s = scelta(CAPARRA, "F")
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria"


def test_embedding_che_non_risponde_decidono_le_regole(embedding, monkeypatch):
    monkeypatch.setenv("LEX_VICINI_URL", "http://127.0.0.1:9")
    vicini.azzera()
    s = scelta(CAPARRA, "F")
    assert s.fonte == "regole" and s.regola[0] == "caparra_confirmatoria"
