"""Variante G del riconoscimento: voto fra regole, classificatore, vicini e schede (servizi finti)."""
from __future__ import annotations

import json

import numpy as np
import pytest

from lex.harness import vicini, wiki
from tests.lex_riconoscimento_finto import CAPARRA, embedding, risposta_finta, scelta, server  # noqa: F401


@pytest.fixture
def tutti(embedding, server, monkeypatch, tmp_path):
    cartella = tmp_path / "wiki"
    cartella.mkdir()
    voci = [{"id": "ist-caparra", "titolo": "Caparra", "regole": ["caparra_confirmatoria"], "bm25": "caparra", "breve": "Caparra"},
            {"id": "ist-recesso", "titolo": "Recesso", "regole": ["recesso_contratto"], "bm25": "recesso", "breve": "Recesso"}]
    v = np.array([[1, 0, 0], [0, 1, 0]], dtype=np.float32)
    np.save(cartella / "vettori.npy", v.astype(np.float16))
    (cartella / "schede.json").write_text(json.dumps({"schede": voci, "vettore_scheda": [0, 1]}))
    monkeypatch.setenv("LEX_WIKI_INDICE", str(cartella))
    wiki.azzera()
    vicini.azzera()
    yield embedding, server
    wiki.azzera()


def test_tutti_concordi(tutti):
    embedding, server = tutti
    embedding.vettore = [1.0, 0.0, 0.0]
    server.risposta = risposta_finta('{"regola": "caparra_confirmatoria", "lato": "attivo", "confidenza": "alta"}')
    s = scelta(CAPARRA, "G")
    assert s.regola[0] == "caparra_confirmatoria" and s.fonte == "voto" and s.confidenza == 1.0


def test_discordi_chiedono_fra_le_scelte_piu_votate(tutti):
    embedding, server = tutti
    embedding.vettore = [0.0, 1.0, 0.0]                       # vicini e schede: recesso
    server.risposta = risposta_finta('{"regola": "recesso_contratto", "lato": "attivo", "confidenza": "alta"}')
    s = scelta(CAPARRA, "G")                                   # le regole: caparra
    assert s.regola is None and s.precisazione[:2] == ("recesso_contratto", "caparra_confirmatoria")


def test_servizi_spenti_vota_solo_r(monkeypatch):
    for v in ("LEX_CLASSIFICATORE_URL", "LEX_VICINI_INDICE", "LEX_WIKI_INDICE"):
        monkeypatch.delenv(v, raising=False)
    vicini.azzera()
    wiki.azzera()
    s = scelta(CAPARRA, "G")
    assert s.regola[0] == "caparra_confirmatoria" and s.confidenza == 1.0
