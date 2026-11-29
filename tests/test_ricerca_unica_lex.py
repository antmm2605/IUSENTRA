"""Lex e la pagina «Cerca norme, sentenze e prassi» usano lo stesso motore (lex.ricerca_unica): stessa domanda,
stessi risultati, stesse fonti e stessi collegamenti ufficiali."""
from __future__ import annotations

import importlib

from lex.ricerca_unica import cerca
from lex.ricerca_unica.domanda import leggi_domanda
from lex.testi_ufficiali import riconosci_articolo, risposta_articolo
from tests.test_ricerca_unica import _catalogo_prova, _corpus

TESTO_186 = ("Art. 186. (Guida sotto l'influenza dell'alcool) 1. E' vietato guidare in stato di ebbrezza in conseguenza "
             "dell'uso di bevande alcoliche.")
TESTO_646 = ("Art. 646. (Appropriazione indebita) Chiunque, per procurare a se' o ad altri un ingiusto profitto, si appropria "
             "il denaro o la cosa mobile altrui di cui abbia, a qualsiasi titolo, il possesso, e' punito, a querela della "
             "persona offesa, con la reclusione da due a cinque anni e con la multa da euro 1.000 a euro 3.000.")


def _norme_di_prova(monkeypatch):
    from lex.ricerca_unica import norme

    articoli = {
        (3000000001301, "186"): {"id": 3000000022752, "number": "186", "title": "(Guida sotto l'influenza dell'alcool)."},
        (3000000004331, "28"): {"id": 3000000030028, "number": "28", "title": "Oggetto della valutazione dei rischi"},
        (85, "646"): {"id": 9646, "number": "646", "title": "Appropriazione indebita"},
    }
    _catalogo_prova(monkeypatch, articoli=articoli)
    raccolta = norme._catalogo_raccolta() + [
        {"id": 85, "label": "Codice penale", "title": "Codice penale", "tipo": "Codice", "numero": "1398",
         "data_atto": "1930-10-19", "articles": 997, "urn": "urn:nir:stato:regio.decreto:1930-10-19;1398"}]
    monkeypatch.setattr(norme, "_catalogo_raccolta", lambda: raccolta)
    testi = {3000000022752: {"text_lettura": TESTO_186, "verified_as_of": "2026-11-13"},
             3000000030028: {"text_lettura": "Art. 28. La valutazione di cui all'articolo 17...", "verified_as_of": "2026-11-13"},
             # Parole vigenti dalle note di aggiornamento (D.Lgs. 150/2022 e L. 69/2019): «da due a cinque anni».
             9646: {"text_lettura": TESTO_646, "aggiornamento_note": {"etichetta": "Testo aggiornato con le note"},
                    "verified_as_of": "2026-11-13"}}
    monkeypatch.setattr(norme, "testo_vigente", lambda article_id: testi.get(article_id))
    norme._CACHE_INDICE.clear()


def test_art_186_codice_della_strada_lex_e_pagina_trovano_lo_stesso_testo(monkeypatch):
    _norme_di_prova(monkeypatch)
    domanda = "Qual è il testo dell'art. 186 del codice della strada?"
    pagina = cerca(domanda, ["norme"], config={}, con_testo=True)["gruppi"]["norme"]["risultati"][0]
    lex = risposta_articolo(domanda, "")
    assert lex["tipo"] == "testo_articolo"
    assert TESTO_186 in lex["testo"].replace("> ", "") and pagina["brano"] == TESTO_186
    assert lex["fonti"][0]["url"] == pagina["link_ufficiale"].replace("&amp;", "&")
    assert pagina["link_ufficiale"].endswith("urn:nir:stato:decreto.legislativo:1992-04-30;285~art186")
    assert "Codice della strada (D.Lgs. 285/1992)" in lex["testo"] and "verificato al 13/11/2026" in lex["testo"]


def test_dlgs_81_2008_riconosciuto_allo_stesso_modo(monkeypatch):
    _norme_di_prova(monkeypatch)
    for domanda in ("art. 28 TUSL", "art. 28 d.lgs. 81/2008", "art. 28 del testo unico sicurezza sul lavoro"):
        richiesta = riconosci_articolo(domanda)
        assert richiesta is not None and richiesta.numero == "28", domanda
        d = leggi_domanda(domanda)
        assert d.atto is not None and d.atto.chiave == "tusl", domanda
        lex = risposta_articolo(domanda, "")
        pagina = cerca(domanda, ["norme"], config={}, con_testo=True)["gruppi"]["norme"]["risultati"][0]
        assert lex["fonti"][0]["url"] == pagina["link_ufficiale"], domanda
        assert pagina["dettagli"]["urn"] == "urn:nir:stato:decreto.legislativo:2008-04-09;81"


def test_art_646_cp_con_il_testo_vigente_delle_note(monkeypatch):
    _norme_di_prova(monkeypatch)
    lex = risposta_articolo("art. 646 c.p.", "")
    assert "da due a cinque anni" in lex["testo"] and "note di aggiornamento" in lex["testo"]
    pagina = cerca("art. 646 c.p.", ["norme"], config={}, con_testo=True)["gruppi"]["norme"]["risultati"][0]
    assert pagina["dettagli"]["aggiornato_con_note"] is True and "da due a cinque anni" in pagina["brano"]


def test_note_di_aggiornamento_non_spariscono_dalla_risposta_di_lex(monkeypatch):
    """Testo stampato non ancora consolidato: la nota (modifica, pronuncia della Corte costituzionale) resta visibile."""
    from lex.ricerca_unica import norme

    _norme_di_prova(monkeypatch)
    nota = ("AGGIORNAMENTO (356) La Corte Costituzionale, con sentenza 21 febbraio - 22 marzo 2024, n. 46, ha dichiarato "
            "l'illegittimita' costituzionale dell'art. 646, primo comma")
    monkeypatch.setattr(norme, "testo_vigente", lambda article_id: {"text_lettura": TESTO_646, "note_aggiornamento": nota})
    lex = risposta_articolo("art. 646 c.p.", "")
    assert "n. 46" in lex["testo"] and "**Attenzione:**" in lex["testo"]


def test_articolo_non_in_biblioteca_lex_resta_sugli_archivi_di_prima(monkeypatch):
    _norme_di_prova(monkeypatch)
    lex = risposta_articolo("art. 9999 codice della strada", "")
    assert lex["tipo"] == "testo_articolo_assente" and "non ricostruisco a memoria" in lex["testo"]


def test_sentenza_in_due_archivi_lex_e_pagina_vedono_una_voce(tmp_path, monkeypatch):
    from lex.ricerca_unica import sentenze

    pubblico = _corpus(tmp_path / "pubblico.db", [(1, "1234", 2023, "Corte Suprema di Cassazione", "", "La prescrizione decorre...")])
    studio = _corpus(tmp_path / "studio.db", [(1, "1234", 2023, "Corte di Cassazione", "Massima sulla prescrizione.", "")])
    monkeypatch.setattr(sentenze, "archivi_sentenze", lambda config, corpus: [
        ("Corte di cassazione — SentenzeWeb", pubblico), ("Archivio dello studio", studio)])
    lex = cerca("Cassazione prescrizione", ["sentenze"], config={})["gruppi"]["sentenze"]["risultati"]
    assert len(lex) == 1 and {f["nome"] for f in lex[0]["fonti"]} == {"Corte di cassazione — SentenzeWeb", "Archivio dello studio"}

    from tests.test_revisione_2410_sicurezza import _app
    from tests.test_topbar_operational_api import _login

    app = _app(tmp_path)
    with app.test_client() as client:
        _login(client)
        pagina = client.get("/api/v1/ui/ricerca-legale/cerca?q=Cassazione%20prescrizione&tipi=sentenze").get_json()
    assert pagina["gruppi"]["sentenze"]["risultati"] == lex


def test_lex_ha_la_ricerca_unica_fra_i_suoi_strumenti():
    from lex.strumenti.schede import SCHEDE

    scheda = next(s for s in SCHEDE if s.nome == "ricerca_unica")
    for riferimento in scheda.funzioni:
        modulo, nome = riferimento.split(":")
        oggetto = importlib.import_module(modulo)
        for parte in nome.split("."):
            oggetto = getattr(oggetto, parte)
        assert callable(oggetto), riferimento
