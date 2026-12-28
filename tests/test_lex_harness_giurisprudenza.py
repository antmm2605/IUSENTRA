"""Fase 5: pronunce dagli archivi in sola lettura, con estremi e tempo massimo."""
from __future__ import annotations

import time


class _Corpus:
    def __init__(self, righe, attesa=0.0):
        self.righe, self.attesa = righe, attesa

    def cerca_sentenze(self, **kw):
        time.sleep(self.attesa)
        return self.righe


RIGA = {"organo_giudicante": "Corte di Cassazione", "sezione": "VI-2", "numero_sentenza": "21568", "anno_sentenza": "2017",
        "data_deposito": "2017-09-18", "url_pagina_ufficiale": "https://www.italgiure.giustizia.it/x",
        "massima_ufficiale": "La sospensione feriale non si applica alle opposizioni esecutive."}


def test_estremi_da_tutti_gli_archivi():
    from lex.harness.giurisprudenza import per_estremi, sezione

    e = per_estremi("21568", "2017", sorgenti=lambda: [("Cassazione (SentenzeWeb)", _Corpus([RIGA])),
                                                       ("archivio dello studio", _Corpus([]))])
    assert [p.estremi for p in e.pronunce] == ["Corte di Cassazione, sez. VI-2, n. 21568/2017 (dep. 18/09/2017)"]
    assert "21568/2017" in sezione(e) and "massima" not in sezione(e)


def test_archivio_lento_non_blocca_la_risposta():
    from lex.harness.giurisprudenza import cerca

    t = time.time()
    e = cerca("art. 617 c.p.c.", secondi=0.5, sorgenti=lambda: [("Cassazione (SentenzeWeb)", _Corpus([RIGA], attesa=3))])
    assert time.time() - t < 2 and e.stato == "archivio non disponibile" and "nessuna risposta" in e.errori[0]


def test_nessun_archivio_dichiarato():
    from lex.harness.giurisprudenza import cerca

    assert cerca("x", sorgenti=lambda: []).stato.startswith("nessun archivio")


def test_indice_precalcolato_per_norma_senza_archivio(tmp_path, monkeypatch):
    import json

    import lex.harness.giurisprudenza as G

    f = tmp_path / "g.json"
    f.write_text(json.dumps({"generato_il": "21/11/2026", "archivi": ["Cassazione (SentenzeWeb)"], "norme": {"cpc:617": [
        {"archivio": "Cassazione (SentenzeWeb)", "organo": "Corte di Cassazione — civile", "sezione": "3", "numero": "01234",
         "anno": "2023", "data": "2023-05-02", "url": "https://x", "massima": ""}], "cc:1137": []}}), encoding="utf-8")
    monkeypatch.setattr(G, "_PRECALCOLATE", f)
    e = G.per_norme(["cpc:617"])
    assert e is not None and e.pronunce[0].numero == "01234"
    assert G.per_norme(["cc:1137"]).pronunce == []        # nessuna pronuncia trovata: non si interroga l'archivio
    assert G.per_norme(["cc:9999"]) is None


def test_le_quattro_norme_senza_sentenze_ora_hanno_le_pronunce_verificate():
    """Collaudo 21/11/2026: estremi verificati sulla ricerca ufficiale SentenzeWeb e sull'archivio della Consulta."""
    from lex.harness.giurisprudenza import per_norme

    def estremi(chiave):
        return {(p.organo, p.sezione, p.numero, p.anno) for p in per_norme([chiave]).pronunce}

    assert ("Corte di Cassazione — civile", "1", "14121", "2024") in estremi("cpc:473bis11")
    assert {("Corte di Cassazione — civile", "U", "31403", "2025"), ("Corte di Cassazione — civile", "U", "23050", "2023")} <= estremi("cpc:473bis12")
    assert {("Corte costituzionale", "", "146", "2025"), ("Corte costituzionale", "", "194", "2026")} <= estremi("cpc:473bis49")
    senza = per_norme(["dlgs206:135bis"])
    assert senza.pronunce == [] and "Nessuna pronuncia" in senza.errori[0] and "SentenzeWeb" in senza.errori[0]


# ------------------------------------------------- pertinenza al tema e pagina leggibile (collaudo in chat 07/12/2026)
def _indice_2051(tmp_path, monkeypatch):
    import gzip
    import json

    import lex.harness.giurisprudenza as G

    voci = [
        {"archivio": "Cassazione (SentenzeWeb)", "organo": "Corte di Cassazione — civile", "sezione": "3", "numero": "28768",
         "anno": "2026", "data": "2026-11-10", "url": "https://www.italgiure.giustizia.it/sncass/isapi/hc.dll/sn.solr/"
         "sn-collection/select?q=id%3Asnciv2026328768O&rows=1&wt=json", "massima": "", "link": "/giurisprudenza/?sentenzeweb=1",
         "brano": "contratto di somministrazione di energia elettrica, il ricorrente richiama anche l'art. 2051 c.c."},
        {"archivio": "Cassazione (SentenzeWeb)", "organo": "Corte di Cassazione — civile", "sezione": "3", "numero": "29634",
         "anno": "2023", "data": "2023-10-25", "url": "", "massima": "", "link": "/giurisprudenza/?sentenzeweb=2",
         "brano": "la responsabilità da cose in custodia ex art. 2051 c.c. è esclusa dal caso fortuito, anche per la "
                  "condotta imprevedibile del danneggiato"},
        {"archivio": "Cassazione (SentenzeWeb)", "organo": "Corte di Cassazione — civile", "sezione": "3", "numero": "12624",
         "anno": "2024", "data": "2024-05-08", "url": "", "massima": "", "link": "/giurisprudenza/?sentenzeweb=3",
         "brano": "responsabilità civile per danni cagionati da cose in custodia del condominio (art. 2051 c.c.)"},
    ]
    f = tmp_path / "g.json.gz"
    f.write_bytes(gzip.compress(json.dumps({"generato_il": "09/12/2026", "archivi": ["Cassazione (SentenzeWeb)"],
                                            "norme": {"cc:2051": voci}}).encode("utf-8")))
    monkeypatch.setattr(G, "_PRECALCOLATE", f)
    return G


def test_pronunce_ordinate_per_pertinenza_al_tema(tmp_path, monkeypatch):
    G = _indice_2051(tmp_path, monkeypatch)
    e = G.per_norme(["cc:2051"], tema="Giurisprudenza recente della Cassazione sul caso fortuito nella responsabilità "
                                       "da cose in custodia")
    numeri = [p.numero for p in e.pronunce]
    assert numeri[0] == "29634" and "28768" not in numeri      # la somministrazione cita l'articolo ma è fuori tema
    blocco = G.sezione(e)
    assert "](/giurisprudenza/?sentenzeweb=2)" in blocco and "wt=json" not in blocco
    assert "](/giurisprudenza/?q=" in blocco                    # ricerca completa sul tema, cliccabile
    e2 = G.per_norme(["cc:2051"], tema="caso fortuito nella custodia (strumento: danno da cose in custodia e insidia)")
    assert "strumento" not in e2.tema


def test_nessuna_pronuncia_pertinente_lo_dice_senza_citarne_di_estranee(tmp_path, monkeypatch):
    G = _indice_2051(tmp_path, monkeypatch)
    e = G.per_norme(["cc:2051"], tema="danni da animali selvatici sulla strada provinciale")
    assert e.pronunce == [] and e.stato.startswith("nessuna pronuncia pertinente")
    blocco = G.sezione(e)
    assert "nessuna riguarda il caso raccontato" in blocco and "28768" not in blocco


def test_le_parole_cercate_non_si_mostrano_troncate_e_senza_accenti(tmp_path, monkeypatch):
    """27/12/2026: «non posso dire quali riguardano il tema «prestato soldi amico rida»» non è italiano da studio legale."""
    from lex.harness.giurisprudenza import EsitoGiurisprudenza, sezione

    G = _indice_2051(tmp_path, monkeypatch)
    trovate = G.sezione(G.per_norme(["cc:2051"], tema="caso fortuito nella responsabilità da cose in custodia"))
    vuoto = sezione(EsitoGiurisprudenza("nessuna pronuncia pertinente (non valutabile)", tema="prestato soldi amico rida",
                                        ricerca="/giurisprudenza/?q=art.+1813+c.c."))
    assert "«" not in trovate.splitlines()[0]
    assert "rida" not in vuoto and "tema" not in vuoto and "](/giurisprudenza/?q=" in vuoto


def test_mai_il_json_grezzo_di_italgiure():
    from lex.harness.giurisprudenza import Pronuncia, collegamento_leggibile

    grezzo = Pronuncia("Cassazione (SentenzeWeb)", "Corte di Cassazione — civile", "3", "1", "2026",
                       url="https://www.italgiure.giustizia.it/sncass/isapi/hc.dll/sn.solr/sn-collection/select?q=id%3Ax&wt=json")
    assert collegamento_leggibile(grezzo) == ""
    grezzo.link = "/giurisprudenza/?sentenzeweb=7"
    assert collegamento_leggibile(grezzo) == "/giurisprudenza/?sentenzeweb=7"


def test_passo_che_cita_l_articolo():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("lhg", Path(__file__).resolve().parents[1] / "scripts" / "lex_harness_giurisprudenza.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    testo = "Premesso che. " * 40 + "La Corte ritiene che l'art. 2051 c.c. imponga al custode la prova del caso fortuito."
    brano = modulo.brano_che_cita(testo, "art. 2051 c.c.")
    assert "2051" in brano and "caso fortuito" in brano
    assert modulo.brano_che_cita("nessuna citazione qui", "art. 2051 c.c.") == ""


def test_le_parole_della_chiacchiera_non_sono_il_tema():
    """27/12/2026, prova a voce: il tema scritto era «senti hanno capannone metri confine»."""
    from lex.harness.giurisprudenza import parole_del_tema

    radici = parole_del_tema("Senti, ho un mio cliente, hanno costruito un capannone a due metri dal confine")
    assert "sent" not in radici and "hann" not in radici and "capann" in radici and "confin" in radici
