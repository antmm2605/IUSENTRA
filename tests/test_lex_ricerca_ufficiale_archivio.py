"""Archivio delle fonti riportate dalla ricerca ufficiale (lex/ricerca_ufficiale/archivio.py).

Il documento letto sulla fonte ufficiale entra nell'archivio del suo genere (prassi, sentenze, biblioteca delle norme,
Gazzetta Ufficiale) e si rilegge da lì alla domanda successiva. Un archivio assente, danneggiato o senza l'atto non
toglie la risposta letta dalla fonte: l'importazione si dichiara «non riportata» con il motivo.
"""
from __future__ import annotations

import sqlite3
import time

import pytest

from lex.ricerca_ufficiale import archivio
from lex.ricerca_ufficiale.documento import Documento
from lex.ricerca_ufficiale.richiesta import Richiesta
from tests.test_lex_ricerca_ufficiale import archivi  # noqa: F401 - fixture condivisa

PRONUNCIA = {"numero_pronuncia": "1", "anno_pronuncia": "2025", "data_decisione": "26/11/2024",
             "epigrafe": "ha pronunciato la seguente SENTENZA", "testo": "Ritenuto in fatto: il Tribunale solleva la questione.",
             "ecli": "ECLI:IT:COST:2025:1", "tipologia_pronuncia": "S", "data_deposito": "03/01/2025",
             "dispositivo": "per questi motivi LA CORTE COSTITUZIONALE dichiara non fondate le questioni."}


def _documento(**campi) -> Documento:
    dati = {"fonte": "normattiva", "ente": "Normattiva", "titolo": "Decreto legislativo 10 marzo 2023, n. 24",
            "tipo": "D.Lgs.", "numero": "24", "anno": "2023", "data": "2023-03-10",
            "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:2023-03-10;24",
            "url_testo": "https://www.normattiva.it/do/atto/caricaAKN?x=1", "testo": "Art. 1 Oggetto\nIl decreto disciplina la protezione.",
            "articoli": [{"numero": "1", "rubrica": "Oggetto", "intestazione": "Art. 1",
                          "testo": "Il decreto disciplina la protezione delle persone che segnalano violazioni."}],
            "extra": {"tipo_ufficiale": "DECRETO LEGISLATIVO", "urn": "urn:nir:stato:decreto.legislativo:2023-03-10;24",
                      "vigenza": "20261221", "titolo_atto": "Protezione delle persone che segnalano violazioni"}}
    dati.update(campi)
    return Documento(**dati)


def _richiesta(**campi) -> Richiesta:
    dati = {"fonte": "normattiva", "tipo": "D.Lgs.", "numero": "24", "anno": "2023"}
    dati.update(campi)
    return Richiesta(**dati)


@pytest.fixture()
def biblioteca(archivi):  # noqa: F811
    from lex.normativa.normattiva_importer import ensure_schema

    with sqlite3.connect(archivi / "normattiva.sqlite") as conn:
        ensure_schema(conn)
    return archivi / "normattiva.sqlite"


# --- registro e ricerche senza esito ----------------------------------------------------------------------------------

def test_ricerca_senza_esito_si_ricorda_per_il_tempo_previsto(archivi):  # noqa: F811
    richiesta = _richiesta()
    assert archivio.senza_esito_recente(richiesta, time.time()) is None          # registro non ancora creato
    archivio.annota_senza_esito(richiesta, "non_raggiungibile", "sito giù", 1000.0)
    assert archivio.senza_esito_recente(richiesta, 1000.0 + 60)["motivo"] == "sito giù"
    assert archivio.senza_esito_recente(richiesta, 1000.0 + 16 * 60) is None


def test_registro_danneggiato_vale_come_non_so(archivi):  # noqa: F811
    (archivi / "fonti_riportate.sqlite").write_bytes(b"non e un database" * 100)
    richiesta = _richiesta()
    assert archivio.senza_esito_recente(richiesta, time.time()) is None
    assert archivio.riportata(richiesta) is None
    archivio.annota_senza_esito(richiesta, "non_trovata", "x", 1.0)              # nessuna eccezione verso Lex


def test_percorsi_predefiniti_dei_dati(monkeypatch, tmp_path):
    monkeypatch.delenv("LEX_FONTI_RIPORTATE_DB", raising=False)
    monkeypatch.delenv("PCT_NORMATTIVA_DB", raising=False)
    monkeypatch.delenv("PCT_LEX_NORMATTIVA_DB", raising=False)
    monkeypatch.setenv("PCT_DATA_ROOT", str(tmp_path))
    assert archivio.percorso_registro() == tmp_path / "intelligence" / "fonti_riportate.sqlite"
    assert archivio.percorso_biblioteca() is None
    assert archivio.presente_in_locale(_richiesta()) is False


# --- pronunce della Corte costituzionale ------------------------------------------------------------------------------

def _pronuncia() -> Documento:
    from pct.corte_costituzionale_opendata import componi_record

    record = componi_record(PRONUNCIA)
    return Documento(fonte="consulta", ente="Corte costituzionale", titolo=record["titolo"], tipo="Sentenza", numero="1",
                     anno="2025", data="2025-01-03", url=record["url_pagina_ufficiale"],
                     url_testo="https://dati.cortecostituzionale.it/opendata/distribuzione/pronunce/P_json2001_oggi.zip",
                     testo=record["testo_integrale"], extra={"record": record, "ecli": record["ecli"]})


def test_pronuncia_riportata_nel_corpus_e_riletta(archivi):  # noqa: F811
    studio = archivi / "tenants" / "s1" / "intelligence"
    studio.mkdir(parents=True)
    (studio / "giurisprudenza_corpus.db").write_bytes(b"danneggiato" * 50)    # il corpus dello studio si allinea poi
    richiesta = Richiesta(fonte="consulta", tipo="Sentenza", numero="1", anno="2025")
    assert archivio.presente_in_locale(richiesta) is False and archivio.leggi_locale(richiesta) is None

    esito = archivio.riporta(richiesta, _pronuncia())

    assert esito == {"archivio": "archivio delle sentenze", "esito": "riportato", "motivo": ""}
    assert archivio.presente_in_locale(richiesta) is True
    locale = archivio.leggi_locale(richiesta)
    assert locale is not None and locale.extra["ecli"] == "ECLI:IT:COST:2025:1" and "non fondate" in locale.testo
    riga = archivio.riportata(richiesta)
    assert riga is not None
    riletta = archivio.leggi_riportata(riga)
    assert riletta is not None and riletta.testo == locale.testo


def test_corpus_generale_non_scrivibile_la_risposta_resta(archivi):  # noqa: F811
    (archivi / "giurisprudenza_corpus.db").write_bytes(b"danneggiato" * 50)
    richiesta = Richiesta(fonte="consulta", tipo="Sentenza", numero="1", anno="2025")
    esito = archivio.riporta(richiesta, _pronuncia())
    assert esito["esito"] == "non_riportato" and esito["motivo"].startswith("archivio locale non scrivibile")
    assert archivio.leggi_locale(richiesta) is None                              # archivio illeggibile: nessuna invenzione


# --- biblioteca delle norme -------------------------------------------------------------------------------------------

def test_norma_riportata_in_biblioteca_una_volta_sola_e_aggiornata_se_cambia(biblioteca):
    richiesta = _richiesta()
    assert archivio.presente_in_locale(richiesta) is False

    primo = archivio.riporta(richiesta, _documento())
    assert primo["esito"] == "riportato" and primo["archivio"] == "biblioteca delle norme"
    ident = archivio.riportata(richiesta)["archivio_id"]
    assert archivio.riporta(richiesta, _documento())["esito"] == "riportato"
    assert archivio.riportata(richiesta)["archivio_id"] == ident                # stessa impronta: nessun doppione
    assert archivio.presente_in_locale(richiesta) is True

    cambiato = _documento(testo="Art. 1 Oggetto\nTesto modificato.",
                          articoli=[{"numero": "1", "rubrica": "Oggetto", "intestazione": "Art. 1", "testo": "Testo modificato."}])
    assert archivio.riporta(richiesta, cambiato)["esito"] == "riportato"
    with sqlite3.connect(biblioteca) as conn:
        assert conn.execute("SELECT count(*) FROM normative_documents WHERE collection_name=?",
                            (archivio.COLLEZIONE,)).fetchone()[0] == 1
    riletta = archivio.leggi_riportata(archivio.riportata(richiesta))
    assert riletta is not None and riletta.articoli[0]["testo"] == "Testo modificato."
    assert archivio.leggi_locale(richiesta) is None                              # per le norme risponde il resto di Lex


def test_regolamento_ue_riportato_e_riconosciuto(biblioteca):
    richiesta = Richiesta(fonte="eurlex", tipo="Regolamento (UE)", numero="77", anno="2030", celex="32030R0077")
    documento = _documento(fonte="eurlex", ente="EUR-Lex", tipo="Regolamento (UE)", numero="77", anno="2030",
                           data="2030-03-03", titolo="Regolamento (UE) 2030/77", url="https://eur-lex.europa.eu/eli/reg/2030/77/oj",
                           url_testo="https://eur-lex.europa.eu/eli/reg/2030/77/oj/ita/xhtml", extra={"celex": "32030R0077"})
    assert archivio.riporta(richiesta, documento)["esito"] == "riportato"
    assert archivio.presente_in_locale(richiesta) is True


def test_biblioteca_assente_o_atto_senza_articoli_non_si_riporta(archivi, biblioteca):  # noqa: F811
    richiesta = _richiesta()
    assert archivio.riporta(richiesta, _documento(articoli=[]))["motivo"] == "l'atto non ha articoli leggibili"
    biblioteca.unlink()
    assert archivio.riporta(richiesta, _documento())["motivo"] == "la biblioteca Normattiva del software non è installata"
    assert archivio.presente_in_locale(_richiesta(tipo="R.D. sconosciuto")) is False


def test_tipo_senza_prefisso_in_biblioteca_non_e_presente(biblioteca):
    assert archivio.presente_in_locale(_richiesta(tipo="Circolare")) is False


# --- Gazzetta Ufficiale ------------------------------------------------------------------------------------------------

def _gazzetta(archivi, codice=""):  # noqa: F811
    from pct.gazzetta.archivio import ArchivioGazzetta

    percorso = archivi / "gazzetta_ufficiale.sqlite"
    ArchivioGazzetta(percorso)
    if codice:
        with sqlite3.connect(percorso) as conn:
            conn.execute("INSERT INTO atti (id, serie, numero_gu, data_gu, tipo, numero_atto, data_atto, codice_redazionale, "
                         "url, url_sommario, acquisito_il) VALUES ('SG-1', 'SG', '60', '2024-03-12', 'dm', '15', "
                         "'2024-02-20', ?, 'https://www.gazzettaufficiale.it/a', 'https://www.gazzettaufficiale.it/s', "
                         "'2026-12-21')", (codice,))
    return percorso


def _decreto(**extra) -> Documento:
    return _documento(fonte="gazzetta", ente="Gazzetta Ufficiale", tipo="D.M.", numero="15", anno="2024", data="2024-02-20",
                      titolo="Decreto ministeriale 20 febbraio 2024, n. 15", url="https://www.gazzettaufficiale.it/a",
                      url_testo="https://www.gazzettaufficiale.it/a", testo="Art. 1\nIl decreto stabilisce le tariffe.",
                      articoli=[], extra={"codice_redazionale": "24A01234", **extra})


def test_decreto_riportato_nell_archivio_della_gazzetta(archivi):  # noqa: F811
    richiesta = Richiesta(fonte="gazzetta", tipo="D.M.", numero="15", anno="2024")
    assert archivio.riporta(richiesta, _decreto())["motivo"] == "l'archivio della Gazzetta Ufficiale non è installato"
    _gazzetta(archivi)
    assert archivio.riporta(richiesta, _decreto())["motivo"].startswith("l'archivio della Gazzetta Ufficiale parte dal 2022")
    _gazzetta(archivi, codice="24A01234")
    assert archivio.presente_in_locale(richiesta) is False                       # atto indicizzato ma senza testo

    esito = archivio.riporta(richiesta, _decreto(intestazione="DECRETO 20 febbraio 2024", articoli_contati=1))
    assert esito["archivio"] == "archivio della Gazzetta Ufficiale" and esito["esito"] == "riportato"
    assert archivio.presente_in_locale(richiesta) is True
    riletta = archivio.leggi_riportata(archivio.riportata(richiesta))
    assert riletta is not None and "stabilisce le tariffe" in riletta.testo


# --- prassi e casi di confine -------------------------------------------------------------------------------------------

def test_provvedimento_del_garante_si_trova_per_numero(archivi):  # noqa: F811
    from pct.prassi.archivio import ArchivioPrassi, identificativo

    voce = {"ente": "Garante privacy", "tipo": "Provvedimento", "numero": "10123456", "data": "2025-05-08",
            "oggetto": "Videosorveglianza", "url": "https://www.garanteprivacy.it/web/guest/home/docweb/-/docweb-display/docweb/10123456",
            "url_testo": ""}
    prassi = ArchivioPrassi(archivi / "prassi.sqlite")
    prassi.aggiungi([voce])
    richiesta = Richiesta(fonte="garante", tipo="Provvedimento", numero="10123456", anno="2025")
    assert archivio.leggi_locale(richiesta) is None                              # indicizzato ma senza testo
    prassi.salva_testo(identificativo("Garante privacy", "Provvedimento", "10123456", "2025-05-08"),
                       "Il Garante dichiara illecito il trattamento delle immagini.")
    assert archivio.presente_in_locale(richiesta) is True
    locale = archivio.leggi_locale(richiesta)
    assert locale is not None and locale.url_testo == voce["url"] and "illecito" in locale.testo


def test_archivi_danneggiati_valgono_come_non_so(archivi):  # noqa: F811
    (archivi / "prassi.sqlite").write_bytes(b"danneggiato" * 50)
    richiesta = Richiesta(fonte="inps", tipo="Circolare", numero="12", anno="2026")
    assert archivio.presente_in_locale(richiesta) is False
    assert archivio.leggi_locale(richiesta) is None
    riga = {"archivio_percorso": str(archivi / "prassi.sqlite"), "archivio_id": "x", "archivio": "archivio delle sentenze"}
    assert archivio.leggi_riportata(riga) is None
    assert archivio.leggi_riportata({**riga, "archivio_percorso": str(archivi / "assente.sqlite")}) is None


def test_genere_senza_archivio_e_documento_incompleto(archivi):  # noqa: F811
    richiesta = Richiesta(fonte="inps", tipo="Circolare", numero="12", anno="2026")
    altro = archivio.riporta(richiesta, _documento(fonte="sconosciuta"))
    assert altro == {"archivio": "", "esito": "non_riportato", "motivo": "genere di documento senza archivio locale"}
    incompleto = archivio.riporta(richiesta, _documento(fonte="inps", extra={}))
    assert incompleto["esito"] == "non_riportato" and "KeyError" in incompleto["motivo"]
