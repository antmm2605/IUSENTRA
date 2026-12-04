"""Motore unico della ricerca (lex/ricerca_unica): riconoscimento di codici e leggi da nome e sigla, estremi diretti,
filtro degli articoli, doppioni dentro una fonte e fra fonti, sentenze veloci, API della casella unica."""
from __future__ import annotations

from urllib.parse import urlparse
import json
import sqlite3
import time
from pathlib import Path

import pytest

from lex.ricerca_unica import cerca, unisci_gruppi
from lex.ricerca_unica.domanda import leggi_domanda
from lex.ricerca_unica.nomi_atti import ATTI_NOTI, PER_CHIAVE
from lex.ricerca_unica.norme import filtra_articoli
from lex.ricerca_unica.risultato import Fonte, Risultato, chiave_sentenza, data_italiana, unisci

FIXTURE = Path(__file__).parent / "fixtures" / "ricerca_unica" / "atti_noti_catalogo.json"


@pytest.mark.parametrize("domanda, chiave", [
    ("codice della strada", "cds"), ("Codice della Strada", "cds"), ("c.d.s.", "cds"), ("cds", "cds"),
    ("cod. strada", "cds"), ("c.p.c.", "cpc"), ("cpc", "cpc"), ("codice di procedura civile", "cpc"),
    ("c.c.", "cc"), ("codice civile", "cc"), ("c.p.", "cp"), ("c.p.p.", "cpp"), ("d.lgs. 150/2011", "riti"),
    ("TUB", "tub"), ("testo unico bancario", "tub"), ("TUF", "tuf"), ("testo unico edilizia", "tue"),
    ("d.P.R. 380/2001", "tue"), ("codice del consumo", "consumo"), ("codice privacy", "privacy"),
    ("codice dei contratti pubblici", "appalti"), ("d.lgs. 36/2023", "appalti"), ("codice della crisi", "ccii"),
    ("codice del processo amministrativo", "cpa"), ("c.p.a.", "cpa"), ("testo unico immigrazione", "tui"),
    ("testo unico stupefacenti", "stupefacenti"), ("codice della navigazione", "navigazione"),
    ("codice delle assicurazioni", "assicurazioni"),
    # D.Lgs. 81/2008 con i nomi dell'uso forense (richiesta dell'avvocato del 28/11/2026)
    ("codice sicurezza sul lavoro", "tusl"), ("testo unico sicurezza sul lavoro", "tusl"),
    ("codice sicurezza lavoro", "tusl"), ("TUSL", "tusl"), ("81/08", "tusl"), ("dlgs 81", "tusl"),
    ("d.lgs. 81/2008", "tusl"), ("decreto legislativo 9 aprile 2008, n. 81", None),
])
def test_codici_e_leggi_riconosciuti_da_nome_e_sigla(domanda, chiave):
    d = leggi_domanda(domanda)
    if chiave is None:  # estremi scritti per esteso: «n. 81 del 2008» porta allo stesso atto
        assert d.atto is PER_CHIAVE["tusl"] or d.estremi == ("decreto.legislativo", "81", "2008")
        return
    assert d.atto is PER_CHIAVE[chiave], domanda
    assert not d.parole and "norme" in d.tipi_suggeriti


@pytest.mark.parametrize("domanda, chiave, articolo, comma", [
    ("art. 186 cod. strada", "cds", "186", ""), ("art. 186 codice della strada", "cds", "186", ""),
    ("186 cds", "cds", "186", ""), ("art. 126-bis c.d.s.", "cds", "126-bis", ""), ("126 bis cds", "cds", "126-bis", ""),
    ("art. 2051 c.c.", "cc", "2051", ""), ("art. 645 c.p.c.", "cpc", "645", ""), ("art. 646 c.p.", "cp", "646", ""),
    ("art. 473-bis.12 c.p.c.", "cpc", "473-bis.12", ""), ("art. 186 comma 2 codice della strada", "cds", "186", "2"),
    ("TUB art. 117", "tub", "117", ""), ("art. 28 d.lgs. 81/2008", "tusl", "28", ""),
])
def test_estremi_completi_portano_all_articolo(domanda, chiave, articolo, comma):
    d = leggi_domanda(domanda)
    assert (d.atto.chiave, d.articolo, d.comma) == (chiave, articolo, comma)
    assert "art. " + articolo in d.descrizione


def test_corte_anno_ente_e_parole():
    d = leggi_domanda("Cassazione prescrizione")
    assert (d.corte, d.parole, d.atto) == ("cassazione", ["prescrizione"], None) and d.tipi_suggeriti[0] == "sentenze"
    d = leggi_domanda("Cassazione sezioni unite 2023 usura")
    assert (d.corte, d.anno, d.parole) == ("cassazione", "2023", ["usura"])
    d = leggi_domanda("circolare INPS congedo parentale")
    assert (d.ente, d.parole, d.tipi_suggeriti) == ("INPS", ["congedo", "parentale"], ["prassi"])
    d = leggi_domanda("cedolare secca")
    assert (d.atto, d.parole, d.corte) == (None, ["cedolare", "secca"], "")
    d = leggi_domanda("Cass. n. 12345/2023")
    assert d.sentenza == ("12345", "2023") and d.corte == "cassazione" and d.estremi is None
    d = leggi_domanda("legge 431/1998")
    assert d.atto is PER_CHIAVE["locazioni"]
    d = leggi_domanda("legge 69/2009")
    assert d.estremi == ("legge", "69", "2009") and d.sigla_estremi == "L. 69/2009"
    assert leggi_domanda("legge 53/1994").atto is PER_CHIAVE["notifiche_avvocati"]


def test_ogni_nome_noto_ha_il_suo_atto_nel_catalogo_della_biblioteca():
    """Data e numero di ogni voce coincidono con un atto del catalogo (Normattiva) letto il 28/11/2026."""
    catalogo = {a["chiave"]: a for a in json.loads(FIXTURE.read_text(encoding="utf-8"))["atti"]}
    for atto in ATTI_NOTI:
        voce = catalogo[atto.chiave]
        if atto.numero:
            assert (str(voce["numero"]).lstrip("0"), voce["data_atto"]) == (atto.numero, atto.data), atto.chiave
        # I trattati UE hanno per «numero» la sigla (tue, tfue, carta_ue) e per estremi la sigla d'uso.
        assert atto.estremi and "/" in atto.estremi if atto.numero.isdigit() else atto.estremi
        if voce["urn"] and atto.numero:
            assert voce["urn"].endswith(f"{atto.data};{atto.numero}"), atto.chiave


def test_estremi_degli_atti_in_formato_italiano():
    assert PER_CHIAVE["cds"].estremi == "D.Lgs. 30/04/1992, n. 285"
    assert PER_CHIAVE["tusl"].urn == "urn:nir:stato:decreto.legislativo:2008-04-09;81"
    assert data_italiana("2023-03-25") == "25/03/2023" and data_italiana("2023-03-25T10:00:00") == "25/03/2023"
    assert data_italiana("4/6/2012") == "04/06/2012" and data_italiana("2026") == "2026" and data_italiana("ieri") == ""


ARTICOLI_CDS = [
    {"id": 1, "numero": "126", "rubrica": "Durata e conferma della validità della patente di guida"},
    {"id": 2, "numero": "126-bis", "rubrica": "Patente a punti"},
    {"id": 3, "numero": "141", "rubrica": "Velocità"},
    {"id": 4, "numero": "142", "rubrica": "Limiti di velocità"},
    {"id": 5, "numero": "186", "rubrica": "Guida sotto l'influenza dell'alcool"},
    {"id": 6, "numero": "186-bis", "rubrica": "Guida sotto l'influenza dell'alcool per conducenti di età inferiore a ventuno anni"},
    {"id": 7, "numero": "187", "rubrica": "Guida in stato di alterazione psico-fisica per uso di sostanze stupefacenti"},
]


@pytest.mark.parametrize("filtro, attesi", [
    ("186", [5, 6]), ("art. 186", [5, 6]), ("126 bis", [2]), ("126-bis", [2]), ("art. 126-bis", [2]),
    ("patente", [1, 2]), ("alcool", [5, 6]), ("velocità", [3, 4]), ("velocita", [3, 4]), ("veloc", [3, 4]),
    ("guida alcool", [5, 6]), ("", [1, 2, 3, 4, 5, 6, 7]), ("999", []),
])
def test_filtro_degli_articoli_per_numero_e_rubrica(filtro, attesi):
    assert [a["id"] for a in filtra_articoli(ARTICOLI_CDS, filtro)] == attesi


def _sentenza(nome, numero="1234", anno="2023", brano="", link=""):
    return Risultato(tipo="sentenze", chiave=chiave_sentenza("cassazione", numero, anno), titolo=f"Cass. n. {numero}/{anno}",
                     anno=anno, corte="cassazione", brano=brano, link_ufficiale=link, fonti=[Fonte(nome, link)])


def test_stessa_sentenza_in_due_archivi_e_una_voce_con_due_fonti():
    uniti = unisci([_sentenza("Corte di cassazione — SentenzeWeb", link="https://www.italgiure.giustizia.it/x"),
                    _sentenza("Archivio dello studio", brano="Massima ufficiale."), _sentenza("Altro", numero="99")])
    assert len(uniti) == 2
    assert {f.nome for f in uniti[0].fonti} == {"Archivio dello studio", "Corte di cassazione — SentenzeWeb"}
    assert uniti[0].brano == "Massima ufficiale." and urlparse(uniti[0].link_ufficiale).hostname == "www.italgiure.giustizia.it"
    assert chiave_sentenza("amministrativa", "202601456", "2026", "fi") == chiave_sentenza("amministrativa", "1456", "2026", "fi")


def test_atto_in_biblioteca_e_in_gazzetta_resta_una_voce_fra_le_norme():
    norma = Risultato(tipo="norme", chiave="atto:2023-03-01:32", titolo="D.Lgs. 32/2023", fonti=[Fonte("Testi vigenti (Normattiva)")])
    gu = Risultato(tipo="gazzetta", chiave="atto:2023-03-01:32", titolo="DECRETO LEGISLATIVO 1 marzo 2023, n. 32",
                   estremi="G.U. SG n. 72 del 25/03/2023", fonti=[Fonte("Gazzetta Ufficiale", "https://www.gazzettaufficiale.it/")])
    altro = Risultato(tipo="gazzetta", chiave="atto:2024-01-01:1", titolo="Altro atto", fonti=[Fonte("Gazzetta Ufficiale")])
    gruppi = {"norme": {"risultati": [norma.come_dizionario()]}, "gazzetta": {"risultati": [gu.come_dizionario(), altro.come_dizionario()]}}
    unisci_gruppi(gruppi)
    assert [f["nome"] for f in gruppi["norme"]["risultati"][0]["fonti"]] == ["Testi vigenti (Normattiva)", "Gazzetta Ufficiale"]
    assert [r["titolo"] for r in gruppi["gazzetta"]["risultati"]] == ["Altro atto"] and gruppi["gazzetta"]["uniti_alle_norme"] == 1


# ---------------------------------------------------------------- norme con un catalogo di prova

def _catalogo_prova(monkeypatch, *, articoli: dict[tuple[int, str], dict] | None = None):
    from lex.ricerca_unica import norme

    vigenti = [
        {"id": 3000000001301, "label": "Decreto legislativo 285/1992 — Nuovo codice della strada", "title": "Nuovo codice della strada",
         "tipo": "Decreto legislativo", "numero": "285", "data_atto": "1992-04-30", "articles": 263, "materia": "Circolazione e trasporti",
         "urn": "urn:nir:stato:decreto.legislativo:1992-04-30;285"},
        {"id": 3000000004331, "label": "Decreto legislativo 81/2008 — Attuazione dell'articolo 1 della legge 3 agosto 2007, n. 123",
         "title": "Attuazione dell'articolo 1 della legge 3 agosto 2007, n. 123", "tipo": "Decreto legislativo", "numero": "81",
         "data_atto": "2008-04-09", "articles": 315, "urn": "urn:nir:stato:decreto.legislativo:2008-04-09;81"},
    ]
    raccolta = [  # lo stesso D.Lgs. 81/2008 con un altro titolo nella raccolta «Codici e leggi»: un solo risultato
        {"id": 51, "label": "D.Lgs. 81/2008 — Testo unico sicurezza sul lavoro", "title": "Testo unico sicurezza sul lavoro",
         "tipo": "Decreto legislativo", "numero": "81", "data_atto": "2008-04-09", "articles": 321,
         "urn": "urn:nir:stato:decreto.legislativo:2008-04-09;81"},
    ]
    monkeypatch.setattr(norme, "_catalogo_vigenti", lambda config: vigenti)
    monkeypatch.setattr(norme, "_catalogo_raccolta", lambda: raccolta)
    monkeypatch.setattr(norme, "trova_articolo", lambda act_id, numero, urn="": (articoli or {}).get((act_id, numero)))
    monkeypatch.setattr(norme, "_articoli_per_parole", lambda parole, scadenza, limite=12: [])
    norme._CACHE_INDICE.clear()


def test_codice_della_strada_primo_risultato_e_l_atto_sfogliabile(monkeypatch):
    _catalogo_prova(monkeypatch)
    esito = cerca("codice della strada", ["norme"], config={})
    primo = esito["gruppi"]["norme"]["risultati"][0]
    assert (primo["titolo"], primo["estremi"]) == ("Codice della strada", "D.Lgs. 30/04/1992, n. 285")
    assert primo["dettagli"]["genere"] == "atto" and primo["dettagli"]["sfogliabile"] and primo["dettagli"]["act_id"] == 3000000001301
    assert primo["link"] == "/ricerca-legale/codici?vista=vigenti&act=3000000001301"
    assert urlparse(primo["link_ufficiale"]).hostname == "www.normattiva.it"
    assert urlparse(primo["link_ufficiale"]).query.startswith("urn:nir:stato:decreto.legislativo:1992-04-30;285")
    assert esito["interpretazione"]["descrizione"] == "Codice della strada (D.Lgs. 285/1992)"


def test_articolo_diretto_prima_dell_atto(monkeypatch):
    articolo = {"id": 3000000022752, "number": "186", "title": "(Guida sotto l'influenza dell'alcool)."}
    _catalogo_prova(monkeypatch, articoli={(3000000001301, "186"): articolo})
    risultati = cerca("art. 186 cod. strada", ["norme"], config={})["gruppi"]["norme"]["risultati"]
    assert risultati[0]["titolo"] == "Art. 186 — Guida sotto l'influenza dell'alcool"
    assert risultati[0]["dettagli"]["article_id"] == 3000000022752 and risultati[0]["link"].endswith("&article=186")
    assert risultati[0]["link_ufficiale"].endswith("~art186") and risultati[1]["dettagli"]["genere"] == "atto"


def test_dlgs_81_2008_con_due_titoli_e_un_solo_risultato(monkeypatch):
    _catalogo_prova(monkeypatch)
    for domanda in ("codice sicurezza sul lavoro", "TUSL", "81/08", "d.lgs. 81/2008"):
        risultati = cerca(domanda, ["norme"], config={})["gruppi"]["norme"]["risultati"]
        assert len(risultati) == 1, domanda
        assert risultati[0]["titolo"] == "Testo unico sulla salute e sicurezza sul lavoro"
        assert risultati[0]["dettagli"]["altri_titoli"] == ["D.Lgs. 81/2008 — Testo unico sicurezza sul lavoro"]
        assert risultati[0]["dettagli"]["vista"] == "vigenti"


def test_articolo_assente_lo_dice_e_mostra_l_atto(monkeypatch):
    _catalogo_prova(monkeypatch)
    gruppo = cerca("art. 9999 cds", ["norme"], config={})["gruppi"]["norme"]
    assert gruppo["avvisi"] and "9999" in gruppo["avvisi"][0] and gruppo["risultati"][0]["dettagli"]["genere"] == "atto"


# ---------------------------------------------------------------- sentenze con due archivi di prova

def _corpus(percorso: Path, righe: list[tuple]) -> Path:
    conn = sqlite3.connect(percorso)
    conn.executescript("""
        CREATE TABLE fonti_giurisprudenza (id INTEGER PRIMARY KEY, codice TEXT);
        CREATE TABLE sentenze (id INTEGER PRIMARY KEY, fonte_id INTEGER, numero_sentenza TEXT, anno_sentenza INTEGER,
            organo_giudicante TEXT, sezione TEXT, data_deposito TEXT, tipo_provvedimento TEXT, titolo TEXT, oggetto TEXT,
            abstract TEXT, principio_sintetico TEXT, massima_ufficiale TEXT, testo_integrale TEXT, ecli TEXT,
            url_pagina_ufficiale TEXT, url_html_ufficiale TEXT);
        CREATE VIRTUAL TABLE sentenze_fts USING fts5(titolo, oggetto, abstract, principio_sintetico, massima_ufficiale,
            testo_integrale, content='', tokenize='unicode61');
        INSERT INTO fonti_giurisprudenza VALUES (1, 'sentenzeweb'), (2, 'corte_costituzionale');
    """)
    for i, (fonte, numero, anno, organo, massima, testo) in enumerate(righe, start=1):
        conn.execute("INSERT INTO sentenze VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (i, fonte, numero, anno, organo, "3", f"{anno}-05-10", "sentenza", f"Sentenza {numero}", "", "", "",
                      massima, testo, "", f"https://example.invalid/{numero}", ""))
        conn.execute("INSERT INTO sentenze_fts(rowid, titolo, oggetto, abstract, principio_sintetico, massima_ufficiale, testo_integrale) "
                     "VALUES (?,?,?,?,?,?,?)", (i, f"Sentenza {numero}", "", "", "", massima, testo))
    conn.commit()
    conn.close()
    return percorso


def test_sentenze_da_due_archivi_senza_doppioni_con_corte_e_anno(tmp_path):
    from lex.ricerca_unica.sentenze import cerca_sentenze

    pubblico = _corpus(tmp_path / "pubblico.db", [
        (1, "1234", 2023, "Corte Suprema di Cassazione", "", "La prescrizione del diritto al risarcimento decorre..."),
        (1, "555", 2021, "Corte Suprema di Cassazione", "", "Termine di prescrizione quinquennale."),
    ])
    studio = _corpus(tmp_path / "studio.db", [
        (1, "1234", 2023, "Corte di Cassazione", "Massima: la prescrizione decorre dalla percezione del danno.", ""),
        (2, "45", 2022, "Corte costituzionale", "Prescrizione e ragionevole durata.", ""),
    ])
    archivi = [("Corte di cassazione — SentenzeWeb", pubblico), ("Archivio dello studio", studio)]
    risultati, avvisi, _ = cerca_sentenze(leggi_domanda("prescrizione"), archivi=archivi, scadenza=time.monotonic() + 5)
    assert not avvisi
    chiavi = [r.chiave for r in risultati]
    assert len(chiavi) == len(set(chiavi)) == 3
    doppia = next(r for r in risultati if r.titolo.startswith("Cass.") and "1234/2023" in r.titolo)
    assert {f.nome for f in doppia.fonti} == {"Corte di cassazione — SentenzeWeb", "Archivio dello studio"}
    assert doppia.brano.startswith("Massima") and doppia.data == "10/05/2023"
    solo_cassazione, _, _ = cerca_sentenze(leggi_domanda("Cassazione prescrizione"), archivi=archivi, scadenza=time.monotonic() + 5)
    assert {r.corte for r in solo_cassazione} == {"cassazione"}
    del_2021, _, _ = cerca_sentenze(leggi_domanda("prescrizione 2021"), archivi=archivi, scadenza=time.monotonic() + 5)
    assert [r.anno for r in del_2021] == ["2021"]
    per_estremi, _, _ = cerca_sentenze(leggi_domanda("Cass. n. 1234/2023"), archivi=archivi, scadenza=time.monotonic() + 5)
    assert len(per_estremi) == 1 and len(per_estremi[0].fonti) == 2


def test_archivio_lento_non_ferma_gli_altri(tmp_path):
    from lex.ricerca_unica.sentenze import cerca_sentenze

    studio = _corpus(tmp_path / "studio.db", [(1, "7", 2024, "Corte di Cassazione", "Usura bancaria e tasso soglia.", "")])

    def lento():
        time.sleep(1.5)
        return []

    inizio = time.monotonic()
    risultati, avvisi, _ = cerca_sentenze(leggi_domanda("usura"), archivi=[("Archivio dello studio", studio)],
                                          scadenza=time.monotonic() + 0.5, ga=lento)
    assert time.monotonic() - inizio < 1.2
    assert [r.titolo for r in risultati] == ["Cass., sez. 3, sentenza n. 7/2024"]
    assert avvisi and "non ha risposto in tempo" in avvisi[0]


# ---------------------------------------------------------------- API della casella unica

def test_api_casella_unica_e_indice_degli_articoli(tmp_path, monkeypatch):
    from tests.test_api_schede_fonti import _biblioteca
    from tests.test_revisione_2410_sicurezza import _app
    from tests.test_topbar_operational_api import _login

    db = _biblioteca(tmp_path)
    monkeypatch.setenv("PCT_CODICI_LEGGI_DB", str(db))
    from lex.ricerca_unica import norme

    norme._CACHE_INDICE.clear()
    app = _app(tmp_path, NORMATTIVA_DB=str(db.with_name("normattiva.sqlite")))
    with app.test_client() as client:
        assert client.get("/api/v1/ui/ricerca-legale/cerca?q=c.p.c.").status_code == 401
        _login(client)
        esito = client.get("/api/v1/ui/ricerca-legale/cerca?q=art.%20196%20c.p.c.&tipi=norme").get_json()
        assert esito["ok"] and esito["interpretazione"]["articolo"] == "196" and esito["tipi"] == ["norme"]
        risultati = esito["gruppi"]["norme"]["risultati"]
        assert risultati[0]["titolo"].startswith("Art. 196") and risultati[0]["dettagli"]["genere"] == "articolo"
        atto = risultati[1]
        assert atto["titolo"] == "Codice di procedura civile" and atto["dettagli"]["sfogliabile"]
        indice = client.get(f"/api/v1/ui/ricerca-legale/normativa/atti/{atto['dettagli']['act_id']}/indice?filtro=196").get_json()
        assert indice["ok"] and indice["totale"] == 4 and [a["numero"] for a in indice["articoli"]] == ["196"]
        tutti = client.get(f"/api/v1/ui/ricerca-legale/normativa/atti/{atto['dettagli']['act_id']}/indice").get_json()
        assert sorted(a["numero"] for a in tutti["articoli"]) == ["125", "192", "196", "51"]
        codice = atto["dettagli"]["act_id"]
        ricerca_lex = client.post("/api/assistente/context", json={
            "question": "Cerca un atto in Codici e leggi “c.p.c.”",
        }).get_json()
        assert ricerca_lex["query_type"] == "cerca_atto_normativo"
        scheda_atto = next(b for b in ricerca_lex["lex_unified_chat"]["renderer_blocks"]
                          if b["title"] == atto["titolo"] and b["url"].endswith(f"act={codice}"))
        esito_lex = client.post("/api/assistente/context", json={
            "question": scheda_atto["actions"][0]["prompt"],
        }).get_json()
        assert esito_lex["query_type"] == "indice_normativa"
        schede = esito_lex["lex_unified_chat"]["renderer_blocks"][:-1]
        assert [scheda["title"] for scheda in schede] == [f"Art. {voce['numero']}" for voce in tutti["articoli"]]
        filtrato = client.post("/api/assistente/context", json={
            "question": f"Mostra gli articoli dell’atto ID {codice} con filtro “196”",
        }).get_json()
        scheda = filtrato["lex_unified_chat"]["renderer_blocks"][0]
        assert scheda["url"] == f"/ricerca-legale/codici?act={codice}&article=196"
        articolo_id = indice["articoli"][0]["id"]
        dettaglio_nativo = client.get(f"/api/v1/ui/ricerca-legale/normativa/articoli/{articolo_id}").get_json()["item"]
        lettura = client.post("/api/assistente/context", json={"question": scheda["actions"][0]["prompt"]}).get_json()
        assert lettura["query_type"] == "articolo_archivio_normativo"
        testo_lex, provenienza = lettura["lex_unified_chat"]["renderer_blocks"]
        assert testo_lex["text"] == (dettaglio_nativo.get("text_lettura") or dettaglio_nativo["text"])
        assert provenienza["items"][0]["href"].endswith(f"/visualizza?id={articolo_id}")
        vuota = client.get("/api/v1/ui/ricerca-legale/cerca?q=").get_json()
        assert vuota["ok"] and vuota["gruppi"] == {}
        tutte = client.get("/api/v1/ui/ricerca-legale/cerca?q=c.p.c.").get_json()
        assert set(tutte["gruppi"]) == {"norme", "sentenze", "prassi", "gazzetta", "schede", "modelli"}
        assert all(g["stato"] in {"ok", "tempo_scaduto", "non_disponibile", "in_preparazione"} for g in tutte["gruppi"].values())


def test_lex_ricerca_prassi_con_i_filtri_della_casella_unica(tmp_path, monkeypatch):
    from lex.retrieval import archivi_pubblici
    from tests.test_revisione_2410_sicurezza import _app
    from tests.test_topbar_operational_api import _login

    righe = [
        {"id": "inps-2024", "ente": "INPS", "tipo": "circolare", "numero": "10", "data": "2024-01-15",
         "oggetto": "Congedo parentale — INPS 2024", "brano": "Estratto di collaudo", "url": "https://www.inps.it/"},
        {"id": "inps-2023", "ente": "INPS", "tipo": "circolare", "numero": "8", "data": "2023-01-15",
         "oggetto": "Congedo parentale — INPS 2023"},
    ]

    def leggi(testo, *, ente, limite):
        assert ente == "inps"
        return righe[:limite]

    monkeypatch.setattr(archivi_pubblici, "cerca_prassi", leggi)
    app = _app(tmp_path)
    with app.test_client() as client:
        _login(client)
        nativo = client.get("/api/v1/ui/ricerca-legale/cerca", query_string={
            "q": "congedo parentale", "tipi": "prassi", "ente": "INPS", "anno": "2024",
        }).get_json()
        attese = nativo["gruppi"]["prassi"]["risultati"]
        assert len(attese) == 1
        esito = client.post("/api/assistente/context", json={
            "question": "Cerca nella prassi “congedo parentale” ente INPS anno 2024",
        }).get_json()
        assert esito["query_type"] == "ricerca_prassi"
        scheda, fonte = esito["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == attese[0]["titolo"]
        assert scheda["url"] == attese[0]["link_ufficiale"]
        assert fonte["items"][0]["href"].endswith("scheda=prassi&ente=INPS&anno=2024")


def test_lex_sfoglia_indice_normativo_senza_perdere_filtro_o_provenienza(tmp_path, monkeypatch):
    from lex.ricerca_unica import norme
    from tests.test_api_schede_fonti import _biblioteca
    from tests.test_revisione_2410_sicurezza import _app
    from tests.test_topbar_operational_api import _login

    db = _biblioteca(tmp_path, numeri=tuple(str(numero) for numero in range(100, 115)), rubrica="Collaudo")
    monkeypatch.setenv("PCT_CODICI_LEGGI_DB", str(db))
    monkeypatch.setattr(norme, "_CACHE_INDICE", {})
    app = _app(tmp_path, NORMATTIVA_DB=str(db.with_name("normattiva.sqlite")))
    with app.test_client() as client:
        _login(client)

        def chat(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()

        ricerca = chat("Cerca un atto in Codici e leggi “c.p.c.”")
        atto = ricerca["lex_unified_chat"]["renderer_blocks"][0]
        identita = atto["fields"][0]["value"]
        nativo = client.get(f"/api/v1/ui/ricerca-legale/normativa/atti/{identita}/indice?filtro=Collaudo").get_json()
        assert nativo["trovati"] == 15
        domanda = atto["actions"][0]["prompt"] + ' con filtro "Collaudo"'
        prima = chat(domanda)
        schede_prima = prima["lex_unified_chat"]["renderer_blocks"]
        avanti = schede_prima[-1]["items"][-1]
        assert avanti["prompt"] == domanda + " pagina 2"
        seconda = chat(avanti["prompt"])
        schede_seconda = seconda["lex_unified_chat"]["renderer_blocks"]
        assert schede_seconda[-1]["items"][-1]["prompt"] == domanda + " pagina 1"
        assert [scheda["title"] for scheda in [*schede_prima[:-1], *schede_seconda[:-1]]] == [
            f"Art. {articolo['numero']}" for articolo in nativo["articoli"]
        ]
        assert len(schede_prima[:-1]) == 12 and len(schede_seconda[:-1]) == 3
        assert "Nessun articolo da mostrare" in chat(domanda + " pagina 3")["answer"]

        articolo = schede_seconda[0]["actions"][0]["prompt"]
        assert "versione stampata distinta" in chat(articolo + " testo stampato")["answer"]
        assert "non riporta note" in chat(articolo + " note di aggiornamento")["answer"]
        assert "Nessun atto" in chat("Cerca un atto in Codici e leggi “zzzzastioinesistente”")["answer"]
