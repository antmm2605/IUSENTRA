"""Articoli stampati senza l'ultima modifica: parole vigenti dalle note di Normattiva (lex/normativa/note_vigenti.py).

I testi sono quelli reali della biblioteca vigente (21/11/2026), letti in sola lettura e conservati in
tests/fixtures/note_vigenti/articoli.json. I 15 casi consolidati a mano il 28/11/2026 per il registro delle norme di Lex
(scripts/lex_harness_norme_consolidate.py, ramo schede-istituto) devono coincidere; i 3 casi dubbi non si consolidano.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from lex.normativa.note_vigenti import _norm, consolida, consolida_commi, note

ARTICOLI = json.loads((Path(__file__).parent / "fixtures" / "note_vigenti" / "articoli.json").read_text(encoding="utf-8"))["articoli"]

# Parole stampate → parole vigenti, come le ha verificate il registro delle norme di Lex.
QUINDICI = {
    "cc:2465": [(("di un esperto o di una societa' di revisione iscritti nel registro dei revisori contabili o di una "
                  "societa' di revisione iscritta nell'apposito registro albo"),
                 "di un revisore legale o di una societa' di revisione legali iscritti nell'apposito registro")],
    "cc:252": [("dell'altro coniuge e dei figli che abbiano compiuto", "dell'altro coniuge convivente e degli altri figli che abbiano compiuto")],
    "cc:343": [("patria potesta'", "responsabilita' genitoriale")],
    "cc:348": [("patria potesta'", "responsabilita' genitoriale")],
    "cc:350": [("patria potesta'", "responsabilita' genitoriale")],
    "cc:356": [("patria potesta'", "responsabilita' genitoriale")],
    "cc:417": [("patria potesta'", "responsabilita' genitoriale")],
    "cc:401": [("figli riconosciuti dalla sola madre che si trovi", "figli di genitori che si trovino")],
    "cc:468": [("dei discendenti dei figli, legittimati e adottivi, nonche' dei discendenti dei figli del defunto, e,",
                "dei discendenti dei figli anche adottivi, e,")],
    "cp:625": [("della reclusione da uno a sei anni e della multa da lire mille a diecimila",
                "della reclusione da due a sei anni e della multa da euro 927 a euro 1.500")],
    "cp:628": [("e' punito con la reclusione da tre a dieci anni e con la multa da lire cinquemila a ventimila",
                "e' punito con la reclusione da cinque a dieci anni e con la multa da euro 927 a euro 2.500")],
    "cp:639": [("con la multa fino a lire mille", "con la multa fino a euro 309")],
    "cp:646": [("con la reclusione fino a tre anni e con la multa fino a lire diecimila",
                "con la reclusione da due a cinque anni e con la multa da euro 1.000 a euro 3.000")],
    "cpc:118": [("pena pecuniaria non superiore a lire duemila", "pena pecuniaria da euro 250 a euro 1.500")],
    "cpc:67": [("pena pecuniaria non superiore a lire cinquemila", "pena pecuniaria da euro 250 a euro 500")],
}
DUBBI = {"dlgs165:34bis": "114", "dlgs285:121": "173", "dlgs285:123": "102"}


def _esito(chiave: str):
    voce = ARTICOLI[chiave]
    return consolida(voce["testo"], voce["numero"], voce["urn"])


def _corpo(testo: str) -> str:
    return _norm(note(testo)[0])


@pytest.mark.parametrize("chiave", sorted(QUINDICI))
def test_i_quindici_casi_coincidono_con_il_registro_di_lex(chiave):
    esito = _esito(chiave)
    corpo = _corpo(esito.testo)
    assert esito.modifiche and not esito.avvisi
    for stampate, vigenti in QUINDICI[chiave]:
        assert _norm(stampate) not in corpo
        if chiave == "cp:646":
            # La l. 3/2019 dà le parole del registro; la Corte cost. n. 46/2024 (nota 356) le corregge ancora.
            assert esito.modifiche[0].vigenti == vigenti and esito.modifiche[0].nota == "294"
        else:
            assert _norm(vigenti) in corpo
    # Le note restano quelle della fonte, parola per parola.
    assert note(esito.testo)[1] == note(ARTICOLI[chiave]["testo"])[1]


def test_646_cp_pena_vigente_dopo_la_corte_costituzionale():
    for chiave in ("cp:646", "cp:646:avviso"):  # edizione senza accenti e edizione con l'avviso editoriale
        esito = _esito(chiave)
        assert "con la reclusione fino a cinque anni e con la multa da euro 1.000 a euro 3.000" in _corpo(esito.testo)
        assert esito.etichetta() == ("Testo aggiornato con la modifica della l. 3/2019 (nota 294) e con la sentenza della "
                                     "Corte costituzionale n. 46/2024 (nota 356)")
        assert [m.data_atto for m in esito.modifiche] == ["09/01/2019", "22/03/2024"]


def test_628_cp_due_modifiche_in_sequenza_nel_tratto_della_nota():
    esito = _esito("cp:628")
    assert [(m.nota, m.atto) for m in esito.modifiche] == [("277", "l. 103/2017"), ("296", "l. 36/2019")]
    assert "da cinque a dieci anni" in _corpo(esito.testo)
    assert "da sei a venti anni" in _corpo(esito.testo)  # il terzo comma resta com'è


@pytest.mark.parametrize("chiave,nota", sorted(DUBBI.items()))
def test_i_tre_casi_dubbi_non_si_consolidano_e_hanno_l_avviso(chiave, nota):
    esito = _esito(chiave)
    assert not esito.modifiche
    assert esito.testo == ARTICOLI[chiave]["testo"]
    assert {"nota": nota, "testo": f"Il testo stampato potrebbe non riportare l'ultima modifica: leggi la nota {nota}."} in esito.avvisi


@pytest.mark.parametrize("chiave", ["l689:22", "tub:117", "dpr309:115"])
def test_note_che_non_cambiano_nulla(chiave):
    # l. 689/1981 art. 22: comma sostituito per intero dopo la nota (28); TUB art. 117: rinumerazione già nel testo;
    # d.P.R. 309/1990 art. 115: «ausiliari» già soppressa nel comma 1, resta solo nella rubrica «Enti ausiliari».
    esito = _esito(chiave)
    assert not esito.modifiche and not esito.avvisi
    assert esito.testo == ARTICOLI[chiave]["testo"]


def test_modifica_gia_nel_testo_e_articolo_senza_note():
    testo = ("Art. 5. (Prova) Il termine e' di venti giorni. (3) -------------- AGGIORNAMENTO (3) La L. 1 marzo 2020, n. 9 ha "
             "disposto (con l'art. 2, comma 1) che \"le parole: «dieci giorni» sono sostituite dalle seguenti: «venti giorni»\".")
    esito = consolida(testo)
    assert esito.testo == testo and not esito.modifiche and not esito.avvisi
    assert consolida("Art. 7. Nessuna nota.").come_dict() == {"etichetta": "", "modifiche": [], "avvisi": []}


def test_casi_non_certi_restano_con_l_avviso():
    nota = (" -------------- AGGIORNAMENTO (4) La L. 1 marzo 2020, n. 9 ha disposto (con l'art. 2, comma 1) che "
            "\"le parole: «dieci giorni» sono sostituite dalle seguenti: «venti giorni»\".")
    due_volte = consolida("Art. 5. (Prova) Entro dieci giorni si deposita; entro dieci giorni si replica." + nota)
    assert not due_volte.modifiche and due_volte.avvisi[0]["nota"] == "4"
    differita = consolida("Art. 5. (Prova) Entro dieci giorni si deposita. (4)" + nota.replace(
        "\".", "\". Ha inoltre disposto (con l'art. 3) che la presente modifica si applica a decorrere dal 1 gennaio 2030."))
    assert not differita.modifiche and differita.avvisi[0]["nota"] == "4"
    altro = consolida("Art. 5. (Prova) Entro dieci giorni si deposita. (4)" + nota.replace("che \"le", "che \"all'articolo 6, le"))
    assert not altro.modifiche and not altro.avvisi


def test_consolidamento_certo_su_testo_semplice():
    testo = ("Art. 5. (Prova) Entro dieci giorni si deposita la memoria. (4) -------------- AGGIORNAMENTO (4) Il D.Lgs. 10 "
             "ottobre 2022, n. 149 ha disposto (con l'art. 3, comma 1) che \"le parole: «dieci giorni» sono sostituite dalle "
             "seguenti: «venti giorni»\".")
    esito = consolida(testo)
    assert "Entro venti giorni si deposita" in esito.testo
    assert esito.etichetta() == "Testo aggiornato con la modifica del d.lgs. 149/2022 (nota 4)"
    assert esito.modifiche[0].data_atto == "10/10/2022"


def test_commi_consolidati_senza_attraversare_il_confine():
    voce = ARTICOLI["cp:646"]
    corpo = note(voce["testo"])[0]
    taglio = corpo.index("Se il fatto")
    intestazione = "Art. 646. (Appropriazione indebita)"
    commi = [corpo[len(intestazione):taglio].strip(), corpo[taglio:].strip()]
    esito, intestazione_vigente, commi_vigenti = consolida_commi(voce["testo"], intestazione, commi, "646", voce["urn"])
    assert intestazione_vigente == intestazione
    assert "reclusione fino a cinque anni" in commi_vigenti[0] and _norm(commi_vigenti[1]) == _norm(commi[1])
    assert "reclusione fino a cinque anni" in esito.testo and "⁣" not in esito.testo


def test_pagina_della_biblioteca_mostra_testo_aggiornato_e_stampato():
    from lex.normativa.presentazione_articolo import arricchisci

    voce = ARTICOLI["cp:646"]
    item = arricchisci({"number": "646", "urn": voce["urn"], "text": voce["testo"]})
    assert hashlib.sha256(item["text"].encode()).hexdigest() == hashlib.sha256(voce["testo"].encode()).hexdigest()
    assert "reclusione fino a cinque anni" in item["text_lettura"]
    assert "reclusione fino a tre anni" in item["text_lettura_stampato"]
    assert item["aggiornamento_note"]["etichetta"].startswith("Testo aggiornato con la modifica della l. 3/2019 (nota 294)")
    dubbio = ARTICOLI["dlgs285:121"]
    item = arricchisci({"number": "121", "urn": dubbio["urn"], "text": dubbio["testo"]})
    assert "text_lettura_stampato" not in item and item["aggiornamento_note"]["avvisi"][0]["nota"] == "173"
    item = arricchisci({"number": "22", "urn": ARTICOLI["l689:22"]["urn"], "text": ARTICOLI["l689:22"]["testo"]})
    assert item["aggiornamento_note"] is None


def _archivio(tmp_path: Path, chiave: str) -> Path:
    voce = ARTICOLI[chiave]
    db = tmp_path / "normattiva.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE normative_documents (id INTEGER PRIMARY KEY, urn TEXT, titolo TEXT, vigenza TEXT, "
                     "data_pubblicazione TEXT, imported_at TEXT, collection_name TEXT)")
        conn.execute("CREATE TABLE normative_articles (id INTEGER PRIMARY KEY, document_id INTEGER, article_number TEXT, article_text TEXT)")
        conn.execute("INSERT INTO normative_documents VALUES (1, ?, 'Codice penale', 'VIGENTE', '1930-10-26', '2026-11-21', 'codice_penale')",
                     (voce["urn"],))
        conn.execute("INSERT INTO normative_articles VALUES (1, 1, ?, ?)", (voce["numero"], voce["testo"]))
    return db


def test_lex_cita_le_parole_vigenti(tmp_path):
    from lex.testi_ufficiali import risposta_articolo

    risposta = risposta_articolo("Qual è il testo dell'art. 646 c.p.?", _archivio(tmp_path, "cp:646"))
    testo = risposta["testo"]
    assert "con la reclusione fino a cinque anni e con la multa da euro 1.000 a euro 3.000" in testo
    assert "Testo aggiornato con la modifica della l. 3/2019 (nota 294)" in testo
    assert "Nota 294, l. 3/2019 del 09/01/2019" in testo
    # Il testo stampato resta indicato come tale, mai come testo vigente.
    assert "il testo stampato su Normattiva dice «con la reclusione fino a tre anni" in testo


def test_628_cp_la_seconda_modifica_non_si_dice_stampata():
    esito = _esito("cp:628")
    assert [m.nel_testo_stampato for m in esito.modifiche] == [True, False]


def test_norma_citata_nella_ricerca_legale_usa_le_parole_vigenti(tmp_path):
    from web.services.ricerca_legale_norma_citata import estremi, norma_citata

    db = tmp_path / "normattiva.sqlite"
    testo = ("Art. 5. (Prova) 1. Entro dieci giorni si deposita la memoria. (4) 2. Il giudice provvede. "
             "-------------- AGGIORNAMENTO (4) La L. 1 marzo 2020, n. 9 ha disposto (con l'art. 3, comma 1) che \"al comma 1, "
             "le parole: «dieci giorni» sono sostituite dalle seguenti: «venti giorni»\".")
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        CREATE TABLE normative_documents (id INTEGER PRIMARY KEY, numero TEXT, data_atto TEXT, titolo TEXT, vigenza TEXT, xml_entry TEXT, zip_path TEXT);
        CREATE TABLE normative_articles (id INTEGER PRIMARY KEY, document_id INTEGER, article_number TEXT, article_text TEXT, article_key TEXT);
        CREATE TABLE normative_chunks (id INTEGER PRIMARY KEY, article_id INTEGER, chunk_key TEXT, chunk_text TEXT);
        """)
        conn.execute("INSERT INTO normative_documents VALUES (1,'7','2019-02-01','Legge di prova','VIGENTE',"
                     "'LEGGE_20190201_7/2019-02-02_19G00001_VIGENZA_2026-02-22_V0.xml','')")
        conn.execute("INSERT INTO normative_articles VALUES (10,1,'Art. 5.',?,'k1')", (testo,))
    scheda = norma_citata(db, estremi("art. 5 comma 1 legge 7/2019"))
    assert "Entro venti giorni" in scheda["officialContext"] and "dieci giorni" not in scheda["officialContext"]
    assert any(a.startswith("Testo aggiornato con la modifica della l. 9/2020 (nota 4)") for a in scheda["operationalChecks"])


def test_richiami_tolti_dal_testo_e_rimandati_alla_nota():
    from lex.normativa.presentazione_articolo import arricchisci, numera_commi, presenta

    letto = presenta("Art. 1. Primo comma.(294) ((356)) Secondo (12) comma (7a).", {"294", "356"})
    assert letto["testo"] == "Art. 1. Primo comma. Secondo (12) comma." and letto["richiami"] == ["294", "356"]
    commi = numera_commi(["1. Primo.", "2. Secondo."], [["294"], []])
    assert commi == [{"numero": "1", "testo": "Primo.", "note": ["294"]}, {"numero": "2", "testo": "Secondo."}]
    voce = ARTICOLI["cp:646"]
    item = arricchisci({"number": "646", "urn": voce["urn"], "text": voce["testo"]})
    assert [n["numero"] for n in item["note_elenco"]][-2:] == ["294", "356"]
    assert "(294)" not in item["text_lettura"] and "294" in item["note_richiamate"]


def test_date_di_deposito_in_formato_italiano():
    from lex.harness.giurisprudenza import Pronuncia
    from web.services.normativa_sentenze import _estremi

    assert Pronuncia("x", "Corte di Cassazione", "2", "40861", "2026", "2026-11-23").estremi == \
        "Corte di Cassazione, sez. 2, n. 40861/2026 (dep. 23/11/2026)"
    assert _estremi({"organo": "Corte costituzionale", "sezione": "", "numero": "46", "anno": "2024",
                     "data": "2024-03-22"}) == "Corte costituzionale, n. 46/2024 (dep. 22/03/2024)"


def test_lex_distingue_il_testo_di_lettura_dalle_note_e_dallo_stampato(tmp_path, monkeypatch):
    from lex.normativa import consultazione
    from tests.test_revisione_2410_sicurezza import _app
    from tests.test_topbar_operational_api import _login

    fonte = ARTICOLI["cp:646"]
    monkeypatch.setattr(consultazione, "dettaglio", lambda *_a, **_kw: {
        "id": 646, "number": fonte["numero"], "urn": fonte["urn"], "text": fonte["testo"], "act_title": "Codice penale",
    })
    app = _app(tmp_path)
    with app.test_client() as client:
        _login(client)
        nativo = client.get("/api/v1/ui/ricerca-legale/normativa/articoli/646").get_json()["item"]

        def chat(domanda):
            return client.post("/api/assistente/context", json={"question": domanda}).get_json()["lex_unified_chat"]["renderer_blocks"]

        lettura, azioni = chat("Leggi l’articolo normativo ID 646")
        assert lettura["text"] == nativo["text_lettura"]
        comandi = {voce["label"]: voce["prompt"] for voce in azioni["items"] if "prompt" in voce}
        assert chat(comandi["Mostra il testo stampato"])[0]["text"] == nativo["text_lettura_stampato"]
        note_lex = chat(comandi["Mostra le note di aggiornamento"])[0]["text"]
        assert all(voce["testo"] in note_lex for voce in nativo["note_elenco"])
        assert "Nota 294" in note_lex
