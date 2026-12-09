"""Giurisprudenza per solo tema, senza articolo (lex/http_giurisprudenza_tema.py).

Prova in chat del 09/12/2026: «Giurisprudenza recente della Cassazione sul caso fortuito nella responsabilità da cose
in custodia» rispondeva «Di che cosa si tratta?». Il tema dà l'istituto (schede), l'istituto le norme, le norme le
pronunce pertinenti con la pagina leggibile.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import lex.http_giurisprudenza_tema as T


@pytest.mark.parametrize("domanda,tema", [
    ("Giurisprudenza recente della Cassazione sul caso fortuito nella responsabilità da cose in custodia",
     "caso fortuito nella responsabilita da cose in custodia"),
    ("Cassazione sull'obbligo di repêchage nel licenziamento per giustificato motivo oggettivo",
     "obbligo di repechage nel licenziamento per giustificato motivo oggettivo"),
    ("Cercami le sentenze in materia di registrazione tardiva del contratto di locazione",
     "registrazione tardiva del contratto di locazione"),
    ("Sentenze della Cassazione sull'art. 2051 c.c.", ""),          # con l'articolo: strumento delle sentenze sull'articolo
    ("Entro quando devo proporre appello?", ""),
    ("Il cliente è caduto sulle scale del condominio: possiamo chiedere i danni?", ""),
])
def test_tema_della_richiesta(domanda, tema):
    assert T.tema_della_richiesta(domanda) == tema


def test_dal_tema_all_istituto_alle_pronunce_pertinenti(monkeypatch, tmp_path):
    import gzip
    import json

    import lex.harness.giurisprudenza as G

    scheda = {"id": "ist-cose-in-custodia", "titolo": "Danno da cose in custodia (art. 2051) e insidia stradale",
              "fonti": [{"tipo": "norma", "chiave": "cc:2051", "citazione": "art. 2051 c.c.", "stato": "vigente"}]}
    monkeypatch.setattr(T, "istituti_del_tema", lambda tema: [scheda])
    voci = [{"archivio": "Cassazione (SentenzeWeb)", "organo": "Corte di Cassazione — civile", "sezione": "3",
             "numero": "29634", "anno": "2023", "data": "2023-10-25", "url": "", "massima": "",
             "link": "/giurisprudenza/?sentenzeweb=2",
             "brano": "la responsabilità da cose in custodia ex art. 2051 c.c. è esclusa dal caso fortuito"},
            {"archivio": "Cassazione (SentenzeWeb)", "organo": "Corte di Cassazione — civile", "sezione": "3",
             "numero": "28768", "anno": "2026", "data": "2026-11-10", "url": "", "massima": "",
             "link": "/giurisprudenza/?sentenzeweb=1", "brano": "contratto di somministrazione; art. 2051 c.c."}]
    f = tmp_path / "g.json.gz"
    f.write_bytes(gzip.compress(json.dumps({"norme": {"cc:2051": voci}}).encode("utf-8")))
    monkeypatch.setattr(G, "_PRECALCOLATE", f)
    p = T.giurisprudenza_tema_http_payload(
        "Giurisprudenza recente della Cassazione sul caso fortuito nella responsabilità da cose in custodia")
    assert p["query_type"] == "giurisprudenza_tema"
    assert "scheda=ist-cose-in-custodia" in p["answer"] and "art. 2051 c.c." in p["answer"]
    assert "](/giurisprudenza/?sentenzeweb=2)" in p["answer"] and "28768" not in p["answer"]
    assert "Di che cosa si tratta" not in p["answer"]


def test_istituto_non_ricavato_apre_la_ricerca_completa(monkeypatch):
    monkeypatch.setattr(T, "istituti_del_tema", lambda tema: [])
    p = T.giurisprudenza_tema_http_payload("Giurisprudenza sulla tutela delle orchidee rare")
    assert "non ricavo con sicurezza" in p["answer"] and "](/giurisprudenza/?q=" in p["answer"]


def test_ricerca_dal_vivo_ordina_per_pertinenza_al_tema():
    from lex.harness.giurisprudenza import dal_vivo_per_tema

    righe = [{"id": 1, "organo_giudicante": "Corte di Cassazione — civile", "sezione": "L", "numero_sentenza": "100",
              "anno_sentenza": "2024", "data_deposito": "2024-01-10"},
             {"id": 2, "organo_giudicante": "Corte di Cassazione — civile", "sezione": "L", "numero_sentenza": "200",
              "anno_sentenza": "2025", "data_deposito": "2025-01-10"}]
    testi = {1: "Premessa. " * 30 + "Il datore deve provare l'impossibilità del repêchage nel licenziamento per "
                "giustificato motivo oggettivo, offrendo mansioni compatibili.",
             2: "Causa su un contratto di trasporto: nessun licenziamento."}

    class Corpus:
        def cerca_sentenze(self, **kw):
            return righe

        def get_sentenza(self, ident):
            return {"testo_integrale": testi[ident]}

    e = dal_vivo_per_tema("l604:6", "obbligo di repechage nel licenziamento per giustificato motivo oggettivo",
                          sorgenti=lambda: [("Cassazione (SentenzeWeb)", Corpus())])
    assert [p.numero for p in e.pronunce] == ["100"] and e.pronunce[0].link == "/giurisprudenza/?sentenzeweb=1"
