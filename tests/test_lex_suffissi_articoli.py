"""Gli articoli «-undecies», «-nonies», «-vicies semel» si leggono per intero: prima «articolo 281 undecies» diventava 281."""
from __future__ import annotations

import pytest

from lex.harness import partizioni
from lex.testi_ufficiali import chiave_articolo, riconosci_articolo
from lex.voce_giuridica.suffissi import ALTERNATIVE, ARTICOLO_DETTO, attaccato, stesso_articolo
from web.services.lex_lettura_norme import reference


@pytest.mark.parametrize("detto, chiave", [
    ("281 undecies", "281undecies"), ("2409 terdecies", "2409terdecies"), ("473 bis 12", "473bis.12"), ("21 nonies", "21nonies"),
    ("135 vicies semel", "135viciessemel"), ("67 viciessemel", "67viciessemel"), ("2043", "2043"), ("612 ter", "612ter"),
])
def test_il_numero_detto_diventa_quello_della_legge(detto, chiave):
    import re

    assert re.fullmatch(ARTICOLO_DETTO, detto)
    assert attaccato(detto) == chiave


def test_l_elenco_copre_tutti_gli_articoli_dei_codici():
    import re

    from lex.conoscenza.struttura import carica

    atti = carica()["atti"].values()
    suffissi = {m[1] for a in atti for p in a.get("partizioni", ()) for x in p["articoli"] if (m := re.match(r"\d+([a-z]+)", x))}
    assert {s for s in suffissi if not re.fullmatch(ALTERNATIVE, s)} == set()


@pytest.mark.parametrize("domanda, atteso", [
    ("In quale titolo si trova l'articolo 281 undecies del codice di procedura civile?", "L'articolo 281-undecies"),
    ("Dove si trova l'articolo 669 quaterdecies del codice di procedura civile?", "L'articolo 669-quaterdecies"),
    ("Dove si trova l'articolo 135 vicies semel del codice del consumo?", "L'articolo 135-viciessemel"),
    ("In quale titolo si trova l'articolo 473 bis 12 del codice di procedura civile?", "L'articolo 473-bis.12"),
])
def test_la_posizione_e_quella_dell_articolo_chiesto(domanda, atteso):
    assert partizioni.rispondi(domanda).testo.startswith(atteso)


def test_un_articolo_con_due_nomi_si_trova_con_tutti_e_due():
    """La Gazzetta scrive «2545-quinquiesdecies», l'indice dell'archivio «2545-quindecies»: è il controllo giudiziario."""
    from lex.harness import risposta_norma

    for numero in ("2545 quinquiesdecies", "2545 quindecies", "2545-quinquiesdecies"):
        risposta = risposta_norma(f"Che cosa dice l'articolo {numero} del codice civile?")
        assert risposta is not None and "2409" in risposta.testo, numero


def test_un_articolo_che_non_esiste_non_diventa_un_altro():
    assert partizioni.rispondi("In quale libro sta l'articolo 21 nonies del codice civile?") is None


@pytest.mark.parametrize("detto, citazione", [
    ("leggimi l articolo 281 undecies del codice di procedura civile", "articolo 281 undecies codice di procedura civile"),
    ("leggimi l articolo 21 nonies della legge 241 del 1990", "articolo 21 nonies legge 241/1990"),
    ("leggimi l articolo 183 c p c", "articolo 183 c.p.c."),
    ("che cosa dice l articolo 473 bis 12 del codice di procedura civile", "articolo 473 bis 12 codice di procedura civile"),
    ("che cosa stabilisce l articolo 473 bis punto 12 del codice di procedura civile", "articolo 473 bis 12 codice di procedura civile"),
])
def test_la_lettura_a_voce_riconosce_l_articolo(detto, citazione):
    assert reference(detto)[0] == citazione


@pytest.mark.parametrize("scritto, chiave", [
    ("473-bis.12", "473bis.12"), ("473bis12", "473bis.12"), ("473bis.12", "473bis.12"), ("Art. 473 bis 12.", "473bis.12"),
    ("120-undecies.1", "120undecies.1"), ("135viciessemel", "135viciessemel"), ("2545-sexdecies", "2545sexdecies"),
    ("Art. 3 bis.", "3bis"), ("Art. 2043.", "2043"), ("473-bis", "473bis"), ("bis", ""),
])
def test_ogni_numero_di_articolo_ha_la_sua_chiave(scritto, chiave):
    """«473bis12» diventava l'art. 12 c.p.c. e «473-bis.12» l'art. 473-bis: il fascicolo mostrava un'altra norma."""
    assert chiave_articolo(scritto) == chiave


@pytest.mark.parametrize("domanda, numero, chiave", [
    ("Che cosa dice l'articolo 473-bis.12 del codice di procedura civile?", "473-bis.12", "473bis.12"),
    ("leggimi l'articolo 473 bis 12 c.p.c.", "473-bis.12", "473bis.12"),
    ("leggimi l'articolo 473 bis punto 12 del codice di procedura civile", "473-bis.12", "473bis.12"),
    ("art. 473-bis.17 c.p.c.", "473-bis.17", "473bis.17"),
    ("art. 473-bis c.p.c.", "473-bis", "473bis"),
    ("testo art. 135-viciessemel codice del consumo", "135-viciessemel", "135viciessemel"),
    ("testo art. 612ter c.p.", "612-ter", "612ter"),
    ("testo dell'art. 5 comma 2 del d.lgs. 28/2010", "5", "5"),
])
def test_l_articolo_chiesto_e_quello_riconosciuto(domanda, numero, chiave):
    richiesta = riconosci_articolo(domanda)
    assert (richiesta.numero, richiesta.chiave) == (numero, chiave)


def test_i_due_nomi_dello_stesso_articolo():
    assert stesso_articolo("2545sexiesdecies", "2545sexdecies") and stesso_articolo("473bis.12", "473bis.12")
    assert not stesso_articolo("473bis.12", "473bis") and not stesso_articolo("", "")


def test_il_fascicolo_di_famiglia_apre_la_norma_giusta(tmp_path):
    import sqlite3

    from web.services.fascicolo_normativa_runtime import testo_archivio

    percorso = tmp_path / "codici.sqlite"
    with sqlite3.connect(percorso) as conn:
        conn.executescript(
            "CREATE TABLE normative_documents (id INTEGER PRIMARY KEY, collection_name TEXT, urn TEXT, titolo TEXT, vigenza TEXT,"
            " data_pubblicazione TEXT, imported_at TEXT);"
            "CREATE TABLE normative_articles (id INTEGER PRIMARY KEY, document_id INTEGER, article_number TEXT, article_text TEXT);")
        urn = "urn:nir:stato:regio.decreto:1940-10-28;1443"
        conn.execute("INSERT INTO normative_documents (id, collection_name, urn, titolo) VALUES (1, 'Codici', ?, 'c.p.c.')", (urn,))
        conn.executemany("INSERT INTO normative_articles (document_id, article_number, article_text) VALUES (1, ?, ?)", [
            ("Art. 12.", "Art. 12. (Cause relative a rapporti obbligatori)"), ("Art. 473-bis.", "Art. 473-bis. (Ambito di applicazione)"),
            ("Art. 473-bis.12.", "Art. 473-bis.12. (Forma della domanda)")])
    for scritto in ("473bis.12", "473bis12"):
        assert "Forma della domanda" in testo_archivio(percorso, urn, scritto)["testo"]
    assert "Ambito di applicazione" in testo_archivio(percorso, urn, "473bis")["testo"]


def test_lex_legge_gli_articoli_del_rito_di_famiglia():
    from lex.harness import rispondi

    risposta = rispondi("Che cosa dice l'articolo 473-bis.12 del codice di procedura civile?")
    assert risposta.regola == "testo_articolo" and "473-bis.12" in risposta.testo
    assert risposta.fonti[0]["url"].endswith("~art473bis.12")


@pytest.mark.parametrize("citazione, chiave", [
    ("art. 281-terdecies c.p.c.", "cpc:281terdecies"), ("art. 669-quaterdecies c.p.c.", "cpc:669quaterdecies"),
    ("art. 2409-octiesdecies c.c.", "cc:2409octiesdecies"), ("art. 473-bis.12 c.p.c.", "cpc:473bis12"),
    ("art. 98-octiesdecies d.lgs. 259/2003", "dlgs259_2003:98duodevicies"), ("art. 98-noviesdecies d.lgs. 259/2003", "dlgs259_2003:98undevicies"),
])
def test_il_controllo_delle_citazioni_vede_ogni_articolo(citazione, chiave):
    """Una citazione che il controllo non vede passa senza verifica: «281-terdecies» sfuggiva (28/12/2026)."""
    from lex.harness.controllo import citazioni

    assert citazioni(f"Lo prevede l'{citazione}") == [(citazione, chiave)]


def test_la_stesura_non_puo_cambiare_il_suffisso_dell_articolo():
    from lex.harness.scrittura import _ARTICOLO

    assert _ARTICOLO.findall("art. 281-terdecies c.p.c. e art. 35-ter") == ["281-terdecies", "35-ter"]


def test_un_articolo_con_suffisso_non_indica_il_rimedio_di_quello_senza():
    """«art. 513 undecies» non è l'art. 513: il numero letto a metà indicava un altro rimedio."""
    from lex.harness.articoli import _NUMERO

    assert _NUMERO.search("513 undecies").group(2).strip() == "undecies"
