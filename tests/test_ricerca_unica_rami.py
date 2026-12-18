"""Rami della ricerca unica (lex/ricerca_unica) non coperti dai casi principali: catalogo illeggibile, atti indicati
per estremi, atto noto non ancora nella biblioteca, articolo presente solo in un'altra edizione, ricerca per parole nel
testo vigente (indice FTS), indice degli articoli, testo vigente con le note, archivi delle sentenze in errore,
giustizia amministrativa, prassi, Gazzetta, schede e modelli.

Le basi dati sono costruite nel test con lo schema reale della biblioteca (``normative_documents``, ``normative_articles``,
``normative_chunks``, ``normative_fts`` e ``cerdef.atti``) e del corpus giurisprudenza (``sentenze``, ``sentenze_fts``).
"""
from __future__ import annotations

from urllib.parse import urlparse
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from lex.ricerca_unica import altre_fonti, norme, sentenze
from lex.ricerca_unica.domanda import leggi_domanda
from lex.ricerca_unica.nomi_atti import PER_CHIAVE
from tests.test_ricerca_unica import _catalogo_prova, _corpus

V = 3 * 10**12  # VIGENTE_BASE della biblioteca (lex/normativa/cerdef_biblioteca.py)


# ---------------------------------------------------------------- biblioteca vigente di prova

def _vigente(percorso: Path) -> tuple[Path, Path]:
    principale, indice = percorso / "vigente.sqlite", percorso / "indice.sqlite"
    with sqlite3.connect(indice) as conn:
        conn.executescript("CREATE TABLE atti (document_id INTEGER, sha256 TEXT); INSERT INTO atti VALUES (1301, 'h1');")
    with sqlite3.connect(principale) as conn:
        conn.executescript("""
            CREATE TABLE normative_documents (id INTEGER PRIMARY KEY, numero TEXT, data_atto TEXT, xml_sha256 TEXT);
            CREATE TABLE normative_articles (id INTEGER PRIMARY KEY, document_id INTEGER, article_number TEXT,
                article_title TEXT, article_text TEXT);
            CREATE TABLE normative_chunks (id INTEGER PRIMARY KEY, article_id INTEGER);
            CREATE VIRTUAL TABLE normative_fts USING fts5(testo);
            INSERT INTO normative_documents VALUES (1301, '285', '1992-04-30', 'h1');
            INSERT INTO normative_articles VALUES
              (22751, 1301, 'Art. 126-bis', 'Patente a punti', 'Art. 126-bis. (Patente a punti) 1. All''atto del rilascio della patente...'),
              (22752, 1301, '186', '', 'Art. 186. (Guida sotto l''influenza dell''alcool) 1. E'' vietato guidare in stato di ebbrezza.'),
              (22753, 1301, '187', '1 Art. 187', 'Art. 187. (Guida in stato di alterazione psico-fisica) 1. Chiunque guida...'),
              (22754, 1301, '188', NULL, '');
            INSERT INTO normative_chunks VALUES (1, 22751), (2, 22752), (3, 22753);
            INSERT INTO normative_fts(rowid, testo) VALUES
              (1, 'patente a punti rilascio della patente'), (2, 'guida in stato di ebbrezza alcool'),
              (3, 'guida in stato di alterazione psico-fisica');
        """)
    return principale, indice


@pytest.fixture
def biblioteca(tmp_path, monkeypatch):
    from lex.normativa import cerdef_biblioteca

    principale, indice = _vigente(tmp_path)
    stato = {"assente": False}

    @contextmanager
    def connessione(base=cerdef_biblioteca.ID_BASE, *, source=None):
        if stato["assente"]:
            yield None
            return
        conn = sqlite3.connect(principale)
        conn.execute("ATTACH DATABASE ? AS cerdef", (str(indice),))
        try:
            yield conn
        finally:
            conn.close()

    monkeypatch.setattr(cerdef_biblioteca, "_linked_connection", connessione)
    norme._indice_articoli_vigente.cache_clear()
    yield stato
    norme._indice_articoli_vigente.cache_clear()


def test_indice_degli_articoli_vigenti_con_rubrica_dal_testo(biblioteca):
    articoli = norme.indice_articoli(V + 1301)
    assert [(a["numero"], a["rubrica"]) for a in articoli] == [
        ("126-bis", "Patente a punti"), ("186", "Guida sotto l'influenza dell'alcool"),
        ("187", "Guida in stato di alterazione psico-fisica")]
    assert articoli[0]["id"] == V + 22751
    assert [a["numero"] for a in norme.filtra_articoli(articoli, "patente")] == ["126-bis"]
    norme._indice_articoli_vigente.cache_clear()
    biblioteca["assente"] = True
    assert norme.indice_articoli(V + 1301) == []


def test_inizio_del_testo_e_rubrica_dell_articolo_senza_titolo(biblioteca):
    assert norme._inizio_testo(V + 22752).startswith("Art. 186.")
    assert norme._inizio_testo(V + 99999) == ""
    voce_atto = {"id": V + 1301, "_origine": "vigenti", "numero": "285", "data_atto": "1992-04-30",
                 "urn": "urn:nir:stato:decreto.legislativo:1992-04-30;285"}
    r = norme._risultato_articolo(voce_atto, {"id": V + 22752, "number": "186"}, punteggio=10, con_testo=False)
    assert r.titolo == "Art. 186 — Guida sotto l'influenza dell'alcool"
    assert r.estremi == "Codice della strada (D.Lgs. 285/1992)" and r.link_ufficiale.endswith("~art186")
    biblioteca["assente"] = True
    assert norme._inizio_testo(V + 22752) == ""


def test_inizio_del_testo_con_archivio_guasto(monkeypatch):
    from lex.normativa import cerdef_biblioteca

    @contextmanager
    def guasta(base=0, *, source=None):
        raise sqlite3.DatabaseError("file is not a database")
        yield  # pragma: no cover

    monkeypatch.setattr(cerdef_biblioteca, "_linked_connection", guasta)
    assert norme._inizio_testo(V + 1) == ""


def test_articoli_per_parole_nel_testo_vigente(biblioteca):
    trovati = norme._articoli_per_parole(["guida", "stato"], time.monotonic() + 5)
    assert sorted(a["number"] for a in trovati) == ["186", "187"]
    assert {a["act_id"] for a in trovati} == {V + 1301} and trovati[0]["data_atto"] == "1992-04-30"
    assert norme._articoli_per_parole([], time.monotonic() + 5) == []
    assert norme._articoli_per_parole(["inesistente"], time.monotonic() + 5) == []
    biblioteca["assente"] = True
    assert norme._articoli_per_parole(["guida"], time.monotonic() + 5) == []


def test_articoli_per_parole_oltre_il_tempo_massimo_non_si_ferma(biblioteca):
    # Tempo già scaduto: la prima interrogazione è interrotta, la seconda (breve, senza ordinamento) risponde.
    trovati = norme._articoli_per_parole(["patente"], time.monotonic() - 1)
    assert [a["number"] for a in trovati] in ([], ["Art. 126-bis"])


def test_brano_vicino_alle_parole():
    testo = "Premessa lunga " * 20 + "la patente a punti si decurta " + "coda " * 100
    brano = norme._brano(testo, ["patente"])
    assert brano.startswith("…") and "patente a punti" in brano and brano.endswith("…")
    assert norme._brano("breve testo", ["assente"]) == "breve testo"


def test_rubrica_dal_titolo_o_dalla_prima_riga():
    assert norme._rubrica("(Appropriazione indebita).", "") == "Appropriazione indebita"
    assert norme._rubrica("1 Art. 646", "Art. 646. (Appropriazione indebita) Chiunque...") == "Appropriazione indebita"
    assert norme._rubrica("", "Art. 645. (( (Opposizione). )) L'opposizione...") == "Opposizione"
    assert norme._rubrica("", "Testo senza rubrica") == ""
    assert norme._numero_mostrato("Articolo 2051.") == "2051" and norme._numero_mostrato(None) == ""


# ---------------------------------------------------------------- cataloghi e articoli

def test_cataloghi_assenti_o_illeggibili_non_fermano_la_ricerca(monkeypatch):
    from lex.normativa import cerdef_catalogo_salvato, consultazione
    from lex.retrieval import normativa_catalog

    monkeypatch.delenv("PCT_DATA_DIR", raising=False)
    assert norme._catalogo_vigenti({}) == []

    def guasto(*_a, **_k):
        raise sqlite3.DatabaseError("guasto")

    monkeypatch.setattr(cerdef_catalogo_salvato, "catalogo_cerdef_salvato", guasto)
    assert norme._catalogo_vigenti({"DATA_DIR": "/dati"}) == []
    monkeypatch.setattr(cerdef_catalogo_salvato, "catalogo_cerdef_salvato", lambda d, basi: [{"id": 1}])
    assert norme._catalogo_vigenti({"DATA_DIR": "/dati"}) == [{"id": 1}]
    monkeypatch.setattr(normativa_catalog, "consultation_path", lambda: Path("/nessuna/raccolta.sqlite"))
    monkeypatch.setattr(consultazione, "catalogo", guasto)
    assert norme._catalogo_raccolta() == []


def test_indice_del_catalogo_si_ricostruisce_solo_se_cambia(monkeypatch):
    _catalogo_prova(monkeypatch)
    primo = norme.indice_catalogo({})
    assert norme.indice_catalogo({}) is primo
    assert ("285", "1992-04-30") in primo["per_estremi"] and len(primo["per_tipo"]["Decreto legislativo"]) == 3


def test_trova_articolo_nelle_tre_biblioteche(monkeypatch):
    from lex.normativa import cerdef_biblioteca, consultazione
    from lex.retrieval import normativa_catalog

    chiamate = []

    def collegati(act_id, *, article="", vigente=False, limit=3, **_k):
        chiamate.append(("biblioteca", act_id, vigente))
        return {"items": [{"id": 1, "number": article}, {"id": 2, "number": article}]}

    def raccolta(percorso, *, act, article="", limit=3, includi_archivio_generale=False, offset=0):
        chiamate.append(("raccolta", act, includi_archivio_generale))
        return {"items": [] if article == "9999" else [{"id": 3, "number": article}]}

    monkeypatch.setattr(cerdef_biblioteca, "linked_articles", collegati)
    monkeypatch.setattr(consultazione, "articoli", raccolta)
    monkeypatch.setattr(normativa_catalog, "consultation_path", lambda: Path("/raccolta.sqlite"))
    assert norme.trova_articolo(V + 5, "186")["id"] == 1
    # Codice civile: il R.D. 262/1942 contiene anche le preleggi, vale l'ultimo articolo con quel numero.
    assert norme.trova_articolo(V + 6, "1", PER_CHIAVE["cc"].urn)["id"] == 2
    assert norme.trova_articolo(10**12 + 7, "12")["id"] == 1
    assert norme.trova_articolo(85, "646")["id"] == 3 and norme.trova_articolo(85, "9999") is None
    assert chiamate[0] == ("biblioteca", V + 5, True) and chiamate[2] == ("biblioteca", 10**12 + 7, False)
    assert ("raccolta", 85, True) in chiamate

    def rotta(*_a, **_k):
        raise ValueError("articolo non valido")

    monkeypatch.setattr(consultazione, "articoli", rotta)
    assert norme.trova_articolo(85, "x") is None


def test_indice_articoli_della_raccolta_e_della_biblioteca_storica(monkeypatch):
    from lex.normativa import cerdef_biblioteca, consultazione
    from lex.retrieval import normativa_catalog

    monkeypatch.setattr(cerdef_biblioteca, "linked_articles", lambda act_id, limit=0, **_k: {
        "items": [{"id": 11, "number": "Art. 1", "title": "Oggetto"}]})
    monkeypatch.setattr(consultazione, "articoli", lambda percorso, **_k: {
        "items": [{"id": 21, "number": "2051", "title": "Danno cagionato da cosa in custodia"}]})
    monkeypatch.setattr(normativa_catalog, "consultation_path", lambda: Path("/raccolta.sqlite"))
    assert norme.indice_articoli(10**12 + 1) == [{"id": 11, "numero": "1", "rubrica": "Oggetto"}]
    assert norme.indice_articoli(85) == [{"id": 21, "numero": "2051", "rubrica": "Danno cagionato da cosa in custodia"}]


def test_testo_vigente_dalla_biblioteca_o_dalla_raccolta(monkeypatch):
    from lex.normativa import cerdef_biblioteca, consultazione, presentazione_articolo
    from lex.retrieval import normativa_catalog

    monkeypatch.setattr(cerdef_biblioteca, "linked_article", lambda i: {"id": i, "text": "biblioteca"})
    monkeypatch.setattr(consultazione, "dettaglio", lambda p, i, includi_archivio_generale=False: (
        {"id": i, "text": "raccolta"} if i == 85 else None))
    monkeypatch.setattr(normativa_catalog, "consultation_path", lambda: Path("/raccolta.sqlite"))
    monkeypatch.setattr(presentazione_articolo, "arricchisci", lambda voce: dict(voce, arricchito=True))
    assert norme.testo_vigente(V + 1) == {"id": V + 1, "text": "biblioteca", "arricchito": True}
    assert norme.testo_vigente(85)["text"] == "raccolta" and norme.testo_vigente(86) is None


# ---------------------------------------------------------------- cerca_norme: rami della domanda

def _raccolta_estesa(monkeypatch, *, articoli=None):
    _catalogo_prova(monkeypatch, articoli=articoli)
    raccolta = norme._catalogo_raccolta() + [
        {"id": 61, "label": "Legge 53/1994 — Facoltà di notificazioni di atti civili", "title": "Notificazioni in proprio",
         "tipo": "Legge", "numero": "53", "data_atto": "1994-01-21", "articles": 12, "materia": "Processo civile",
         "urn": "urn:nir:stato:legge:1994-01-21;53"},
        {"id": 62, "label": "Decreto ministeriale 53/1994", "title": "Altro atto", "tipo": "Decreto ministeriale",
         "numero": "53", "data_atto": "1994-03-02", "articles": 3, "urn": ""},
    ]
    monkeypatch.setattr(norme, "_catalogo_raccolta", lambda: raccolta)
    norme._CACHE_INDICE.clear()


def test_legge_per_estremi_senza_nome_noto(monkeypatch):
    _raccolta_estesa(monkeypatch)
    risultati, avviso = norme.cerca_norme(leggi_domanda("legge 53/1994"), config={}, scadenza=time.monotonic() + 5)
    assert not avviso and [r.dettagli["act_id"] for r in risultati] == [61]
    assert risultati[0].estremi == "L. 21/01/1994, n. 53" and "12 articoli · Processo civile" in risultati[0].brano
    assert risultati[0].link == "/ricerca-legale/codici?vista=storico&act=61"
    gruppi = norme._edizioni_per_estremi(norme.indice_catalogo({}), "", "53", "1994")
    assert [g[0]["id"] for g in gruppi] == [61, 62]
    assert norme._estremi_da_voce(gruppi[1][0]) == "D.M. 02/03/1994, n. 53"
    _, avviso = norme.cerca_norme(leggi_domanda("legge 999/1994"), config={}, scadenza=time.monotonic() + 5)
    assert avviso == "L. 999/1994 non è nella biblioteca del software."


def test_atto_noto_non_ancora_nella_biblioteca_porta_a_normattiva(monkeypatch):
    _catalogo_prova(monkeypatch)
    risultati, avviso = norme.cerca_norme(leggi_domanda("art. 33 codice del consumo"), config={},
                                          scadenza=time.monotonic() + 5)
    consumo = PER_CHIAVE["consumo"]
    assert avviso.startswith(f"{consumo.nome} ({consumo.sigla}) non è ancora nella biblioteca")
    assert risultati[0].titolo == consumo.nome and not risultati[0].dettagli["sfogliabile"]
    assert risultati[0].link_ufficiale.endswith("~art33") and risultati[0].fonti[0].nome == "Normattiva"


def test_articolo_presente_solo_in_un_altra_edizione(monkeypatch):
    articolo = {"id": 7001, "number": "299", "title": "Esercizio di fatto di poteri direttivi"}
    _catalogo_prova(monkeypatch, articoli={(51, "299"): articolo})
    risultati, avviso = norme.cerca_norme(leggi_domanda("art. 299 TUSL"), config={}, scadenza=time.monotonic() + 5)
    assert not avviso and risultati[0].dettagli["article_id"] == 7001 and risultati[0].dettagli["vista"] == "storico"
    assert risultati[0].link == "/ricerca-legale/codici?vista=storico&act=51&article=299"


def test_articolo_con_testo_vigente_e_note_di_aggiornamento(monkeypatch):
    articolo = {"id": V + 22752, "number": "186", "title": "Guida sotto l'influenza dell'alcool"}
    _catalogo_prova(monkeypatch, articoli={(V + 1301, "186"): articolo})
    monkeypatch.setattr(norme, "testo_vigente", lambda i: {
        "text": "Art. 186. testo", "verified_as_of": "2026-11-13", "note_aggiornamento": "Comma modificato dalla L. 177/2024.",
        "aggiornamento_note": {"avvisi": [{"testo": "Testo ricostruito dalle note"}, {"testo": ""}]}})
    risultati, _ = norme.cerca_norme(leggi_domanda("art. 186 cds"), config={}, scadenza=time.monotonic() + 5,
                                     con_testo=True)
    dettagli = risultati[0].dettagli
    assert risultati[0].brano == "Art. 186. testo" and dettagli["aggiornato_con_note"]
    assert dettagli["avvisi_note"] == ["Testo ricostruito dalle note"]
    assert dettagli["note_aggiornamento"].startswith("Comma modificato") and dettagli["testo_verificato_al"] == "13/11/2026"


def test_ricerca_per_parole_titoli_e_testo_degli_articoli(monkeypatch):
    _catalogo_prova(monkeypatch)
    trovati = [{"id": V + 22751, "number": "126-bis", "title": "Patente a punti", "text": "La patente a punti...",
                "act_id": V + 1301},
               {"id": 9, "number": "1", "title": "", "text": "patente", "act_id": 123}]  # atto fuori catalogo: escluso
    monkeypatch.setattr(norme, "_articoli_per_parole", lambda parole, scadenza, limite=12: trovati)
    risultati, avviso = norme.cerca_norme(leggi_domanda("patente punti"), config={}, scadenza=time.monotonic() + 5)
    assert not avviso and [r.titolo for r in risultati] == ["Art. 126-bis — Patente a punti"]
    assert risultati[0].punteggio == 70 and risultati[0].brano == "La patente a punti..."
    risultati, _ = norme.cerca_norme(leggi_domanda("strada"), config={}, scadenza=time.monotonic() + 5)
    assert risultati[0].dettagli["genere"] == "atto" and risultati[0].punteggio == 45

    def guasta(parole, scadenza, limite=12):
        raise sqlite3.OperationalError("no such table: normative_fts")

    monkeypatch.setattr(norme, "_articoli_per_parole", guasta)
    _, avviso = norme.cerca_norme(leggi_domanda("patente"), config={}, scadenza=time.monotonic() + 5)
    assert avviso == "La ricerca nel testo degli articoli non è disponibile in questo momento."


# ---------------------------------------------------------------- sentenze

def test_corte_dal_nome_dell_organo():
    assert sentenze.corte_di("Corte costituzionale") == "consulta"
    assert sentenze.corte_di("", "sentenzeweb") == "cassazione"
    assert sentenze.corte_di("Consiglio di Stato") == "amministrativa" and sentenze.corte_di("TAR Lazio") == "amministrativa"
    assert sentenze.corte_di("Tribunale di Milano") == "merito" and sentenze.corte_di("") == ""


def test_sentenze_che_citano_l_articolo(tmp_path):
    archivio = _corpus(tmp_path / "studio.db", [
        (1, "100", 2024, "Corte di Cassazione", "", "Responsabilità ex art. 2051 c.c. del custode."),
        (1, "101", 2022, "Corte di Cassazione", "", "Danno da cosa in custodia, art. 2051 codice civile."),
        (1, "102", 2023, "Corte di Cassazione", "", "Altro tema: usura."),
    ])
    d = leggi_domanda("art. 2051 c.c.")
    righe, totale = sentenze.cerca_in_archivio(archivio, d, nome_fonte="Archivio dello studio", scadenza=time.monotonic() + 5)
    assert totale == 2 and sorted(r["numero_sentenza"] for r in righe) == ["100", "101"]
    assert urlparse(righe[0]["url_pagina_ufficiale"]).hostname == "example.invalid"
    nessuna = leggi_domanda("art. 2052 c.c.")
    assert sentenze.cerca_in_archivio(archivio, nessuna, nome_fonte="x", scadenza=time.monotonic() + 5) == ([], 0)
    assert sentenze.cerca_in_archivio(archivio, leggi_domanda("Cassazione"), nome_fonte="x",
                                      scadenza=time.monotonic() + 5) == ([], 0)


def test_citazioni_non_disponibili(monkeypatch):
    from lex.normativa import citazioni_norma

    def guasto(*_a, **_k):
        raise RuntimeError("catalogo delle citazioni assente")

    monkeypatch.setattr(citazioni_norma, "interrogazioni", guasto)
    assert sentenze.interrogazioni_articolo(leggi_domanda("art. 2051 c.c.")) == []
    assert sentenze.interrogazioni_articolo(leggi_domanda("prescrizione")) == []


def test_brano_del_testo_senza_massima():
    brano = sentenze._brano_testo("Fatto " * 60 + "la prescrizione decorre " + "motivi " * 100, ["prescrizione"])
    assert brano.startswith("…") and "prescrizione decorre" in brano and brano.endswith("…")
    assert sentenze._brano_testo("testo breve", []) == "testo breve"


def test_giustizia_amministrativa_testi_e_catalogo_openga():
    ga = sentenze.risultato_ga({"numero": "202301456", "anno": "2023", "nome_sede": "Consiglio di Stato", "tipo": "Sentenza",
                                "pubblicato_il": "2023-02-14", "oggetto": "appalto  pubblico", "url": "https://ga.example/1"})
    assert ga.titolo == "Consiglio di Stato, sentenza n. 1456/2023" and ga.data == "14/02/2023"
    assert ga.brano == "Appalto pubblico" and "organo=Consiglio+di+Stato" in ga.link
    openga = sentenze.risultato_openga({"registro": "1456/2023", "published_at": "2023-02-14",
                                        "title": "Consiglio di Stato, sez. V — appalto", "content": "Esito: accolto",
                                        "reader_href": "/lettore", "official_url": "https://ga.example/1"})
    assert openga.chiave == ga.chiave and openga.titolo == "Consiglio di Stato, sez. V"
    riga = sentenze.risultato_da_riga({"id": 5, "organo_giudicante": "Consiglio di Stato", "numero_sentenza": "202301456",
                                       "anno_sentenza": 2023, "tipo_provvedimento": "Sentenza", "oggetto": "appalto"},
                                      nome_fonte="Archivio dello studio")
    assert riga.titolo == "Consiglio di Stato, sentenza n. 1456/2023" and riga.link == "/giurisprudenza/5"
    assert sentenze._sede("Consiglio di giustizia amministrativa per la Regione siciliana") == "cga"
    assert sentenze._sede("TAR Lombardia - Milano") == "lombardiamilano" and sentenze._sede("") == "ga"


def test_archivi_configurati(tmp_path, monkeypatch):
    from pct import sentenzeweb_corpus

    studio = tmp_path / "studio.db"
    studio.write_bytes(b"")
    monkeypatch.setattr(sentenzeweb_corpus, "configured_corpus", lambda config: type("C", (), {"db_path": "/sw.db"})())
    assert [n for n, _ in sentenze.archivi_sentenze({}, studio)] == [
        "Corte di cassazione — SentenzeWeb", "Archivio dello studio (Cassazione, Corte costituzionale, merito)"]

    def guasto(config):
        raise OSError("disco")

    monkeypatch.setattr(sentenzeweb_corpus, "configured_corpus", guasto)
    assert sentenze.archivi_sentenze({}, tmp_path / "assente.db") == []


def test_archivi_in_errore_e_giustizia_amministrativa(tmp_path):
    scadenza = time.monotonic() + 5
    assert sentenze.cerca_sentenze(leggi_domanda("TAR usura"), archivi=[], scadenza=scadenza) == ([], [], 0)

    def interrotto():
        raise sqlite3.OperationalError("interrupted")

    def guasto():
        raise RuntimeError("servizio")

    def sintassi():
        raise sqlite3.OperationalError("fts5: syntax error near")

    _, avvisi, _ = sentenze.cerca_sentenze(leggi_domanda("TAR usura"), archivi=[], scadenza=scadenza, ga=interrotto,
                                           openga=guasto)
    assert avvisi[0].startswith("Testi della giustizia amministrativa: non ha risposto in tempo")
    assert avvisi[1] == "Catalogo OpenGA della giustizia amministrativa: non disponibile in questo momento."
    rotto = tmp_path / "assente.db"  # archivio non montato: SQLite non lo apre in sola lettura
    risultati, avvisi, _ = sentenze.cerca_sentenze(
        leggi_domanda("usura"), archivi=[("Archivio dello studio", rotto)], scadenza=scadenza, ga=sintassi,
        openga=lambda: [{"registro": "1/2024", "published_at": "2024-01-02", "title": "TAR Lazio, sez. I — usura"}])
    assert avvisi == ["Archivio dello studio: archivio non leggibile in questo momento."]
    assert [r.titolo for r in risultati] == ["TAR Lazio, sez. I"]


# ---------------------------------------------------------------- prassi, Gazzetta, schede e modelli

def test_testo_di_ricerca_dalla_domanda():
    assert altre_fonti.testo_di_ricerca(leggi_domanda("cedolare secca")) == "cedolare secca"
    assert altre_fonti.testo_di_ricerca(leggi_domanda("art. 28 d.lgs. 81/2008")) == "28 81/2008"
    assert altre_fonti.testo_di_ricerca(leggi_domanda("TUSL")) == "81/2008"
    assert altre_fonti.testo_di_ricerca(leggi_domanda("legge 53/1994")) == "53/1994"
    assert altre_fonti.testo_di_ricerca(leggi_domanda("Cassazione")) == ""


def test_prassi_con_ente_e_anno(monkeypatch):
    from lex.retrieval import archivi_pubblici

    chiamate = []

    def leggi(testo, *, ente="", limite=8):
        chiamate.append((testo, ente))
        return [{"id": "INPS-2024-1", "ente": "INPS", "tipo": "Circolare", "numero": "1", "data": "2024-01-10",
                 "oggetto": "Congedo parentale", "brano": "Indicazioni  operative", "url": "https://inps.example/1"},
                {"id": "INPS-2023-9", "ente": "INPS", "tipo": "Messaggio", "numero": "9", "data": "2023-05-02"}]

    monkeypatch.setattr(archivi_pubblici, "cerca_prassi", leggi)
    risultati = altre_fonti.cerca_prassi(leggi_domanda("circolare INPS congedo parentale 2024"))
    assert chiamate == [("congedo parentale", "inps")] and [r.titolo for r in risultati] == ["Congedo parentale"]
    assert risultati[0].estremi == "INPS, circolare n. 1 del 10/01/2024" and risultati[0].brano == "Indicazioni operative"
    assert altre_fonti.cerca_prassi(leggi_domanda("Cassazione")) == []


def test_gazzetta_dagli_estremi_dell_intestazione(monkeypatch):
    from lex.retrieval import archivi_pubblici

    righe = [{"id": 1, "intestazione": "DECRETO 5 maggio 2024", "descrizione": "Vini a denominazione", "data_gu": "2024-05-20"},
             {"id": 2, "intestazione": "DECRETO LEGISLATIVO 1 marzo 2023, n. 32", "descrizione": "Codice dei contratti",
              "serie": "SG", "numero_gu": "72", "data_gu": "2023-03-25", "url": "https://gu.example/32"}]
    ordini = []

    def leggi(testo, **k):
        # Prima la rosa per pertinenza (bm25 dell'indice); con l'anno, se non basta, i più recenti di quell'anno.
        ordini.append(k["ordine"])
        return [righe[1]] if k["ordine"] == "pertinenza_rapida" else list(righe)

    monkeypatch.setattr(archivi_pubblici, "cerca_gazzetta", leggi)
    risultati = altre_fonti.cerca_gazzetta(leggi_domanda("contratti pubblici 2023"))
    assert ordini == ["pertinenza_rapida", "recenti"] and len(risultati) == 2
    assert risultati[0].chiave == "atto:2023-03-01:32" and risultati[0].titolo == "DECRETO LEGISLATIVO 1 marzo 2023, n. 32"
    assert risultati[0].estremi == "G.U. SG n. 72 del 25/03/2023" and risultati[1].chiave == "gu:1"
    assert altre_fonti._data_da_intestazione("DECRETO 1 brumaio 2023, n. 3") == ("", "")
    assert altre_fonti.cerca_gazzetta(leggi_domanda("Cassazione")) == []


def test_schede_di_istituto(monkeypatch):
    from lex.conoscenza import consultazione

    monkeypatch.setattr(consultazione, "cerca", lambda testo, limite=8: [
        {"id": "usucapione", "titolo": "Usucapione", "materia": "Civile", "ultimo_controllo": "2026-11-20",
         "sintesi": "Acquisto della proprietà per possesso continuato", "punteggio": 3, "stato": "verificata"}])
    risultati = altre_fonti.cerca_schede(leggi_domanda("usucapione"))
    assert risultati[0].link == "/ricerca-legale/conoscenza?scheda=usucapione" and risultati[0].data == "20/11/2026"
    assert altre_fonti.cerca_schede(leggi_domanda("Cassazione")) == []


def test_modelli_d_atto(monkeypatch):
    modello = {"codice": "decreto-ingiuntivo", "titolo": "Ricorso per decreto ingiuntivo", "materia": "Civile",
               "tipo": "Ricorso", "numero_riferimenti": 4, "stato_norme": "norme verificate"}
    monkeypatch.setattr(altre_fonti, "_MODELLI", [(modello, ["decreto", "ingiuntivo", "ricorso", "civile"])] * 10)
    assert altre_fonti.modelli_pronti()
    risultati = altre_fonti.cerca_modelli(leggi_domanda("decreto ingiuntivo"), limite=2)
    # Lo stesso modello ripetuto nel catalogo compare una volta sola (collaudo del 29/11/2026).
    assert len(risultati) == 1 and risultati[0].link == "/ricerca-legale/schede-atti?modello=decreto-ingiuntivo"
    assert risultati[0].brano == "4 norme collegate · norme verificate"
    assert altre_fonti.cerca_modelli(leggi_domanda("Cassazione")) == []


@pytest.mark.parametrize("limite", [1, 2])
def test_limite_modelli_conta_solo_corrispondenze_distinte(monkeypatch, limite):
    modelli = [
        ({"codice": "altro", "titolo": "Memoria difensiva", "materia": "Civile"}, ["memoria", "difensiva"]),
        ({"codice": "ricorso", "titolo": "Ricorso per decreto ingiuntivo", "materia": "Civile"},
         ["ricorso", "decreto", "ingiuntivo"]),
        ({"codice": "copia", "titolo": "RICORSO PER DECRETO INGIUNTIVO", "materia": "Civile"},
         ["ricorso", "decreto", "ingiuntivo"]),
        ({"codice": "opposizione", "titolo": "Opposizione a decreto ingiuntivo", "materia": "Civile"},
         ["opposizione", "decreto", "ingiuntivo"]),
        ({"codice": "esecuzione", "titolo": "Esecuzione del decreto ingiuntivo", "materia": "Civile"},
         ["esecuzione", "decreto", "ingiuntivo"]),
    ]
    monkeypatch.setattr(altre_fonti, "_MODELLI", modelli)

    risultati = altre_fonti.cerca_modelli(leggi_domanda("decreto ingiuntivo"), limite=limite)

    assert [r.chiave for r in risultati] == ["modello:ricorso", "modello:opposizione"][:limite]
    assert all(r.link.endswith(r.chiave.removeprefix("modello:")) for r in risultati)



def test_ricerca_unica_segnala_catalogo_modelli_in_preparazione(monkeypatch):
    from lex.ricerca_unica import cerca

    def modelli_in_preparazione(*args, **kwargs):
        raise altre_fonti.ModelliInPreparazione()

    monkeypatch.setattr(altre_fonti, "cerca_modelli", modelli_in_preparazione)
    monkeypatch.setattr(altre_fonti, "cerca_schede", lambda *args, **kwargs: [])
    esito = cerca("decreto ingiuntivo", ["modelli", "schede"], config={}, tempo=10)

    assert esito["gruppi"]["modelli"]["stato"] == "in_preparazione"
    assert esito["gruppi"]["modelli"]["risultati"] == []
    assert esito["gruppi"]["modelli"]["avvisi"]
    assert esito["gruppi"]["schede"]["stato"] == "ok"


def test_modelli_in_preparazione_e_caricamento(monkeypatch):
    from web.services import schede_fonti_runtime

    # Un caricamento reale avviato da un test precedente (ricerca su tutte le fonti) può essere ancora in corso:
    # si aspetta che finisca, altrimenti _carica_modelli() lo troverebbe occupato e uscirebbe subito.
    assert altre_fonti._MODELLI_LOCK.acquire(timeout=120)
    altre_fonti._MODELLI_LOCK.release()

    monkeypatch.setattr(altre_fonti, "_MODELLI", None)
    monkeypatch.setattr(altre_fonti.threading, "Thread", lambda **_k: type("T", (), {"start": lambda self: None})())
    with pytest.raises(altre_fonti.ModelliInPreparazione):
        altre_fonti.cerca_modelli(leggi_domanda("codice della strada"))
    monkeypatch.setattr(schede_fonti_runtime, "_modelli", lambda: [{"codice": "m1", "titolo": "Ricorso", "materia": "Civile"}])
    altre_fonti._carica_modelli()
    assert altre_fonti._MODELLI == [({"codice": "m1", "titolo": "Ricorso", "materia": "Civile"}, ["m1", "ricorso", "civile"])]
    # Un caricamento in sfondo avviato da un test precedente può tenere il lucchetto per un attimo (macchina carica).
    assert altre_fonti._MODELLI_LOCK.acquire(timeout=30)
    try:
        altre_fonti._carica_modelli()  # un altro caricamento in corso: non si ripete
    finally:
        altre_fonti._MODELLI_LOCK.release()


def test_modelli_d_atto_si_fermano_al_limite(monkeypatch):
    # Prova stabile del limite: modelli distinti oltre il limite chiesto (prima la riga era coperta solo per caso).
    modelli = [({"codice": f"m{n}", "titolo": f"Ricorso per decreto ingiuntivo {n}", "materia": "Civile"},
                ["decreto", "ingiuntivo", "ricorso", "civile"]) for n in range(1, 4)]
    monkeypatch.setattr(altre_fonti, "_MODELLI", modelli)
    risultati = altre_fonti.cerca_modelli(leggi_domanda("decreto ingiuntivo"), limite=2)
    assert [r.chiave for r in risultati] == ["modello:m1", "modello:m2"]


def test_senza_riscaldamento_una_ricerca_intera_entro_il_limite_dichiara_pronta(monkeypatch):
    # Prova stabile, senza dipendere dai tempi della macchina: a freddo e senza riscaldamento avviato, la prima
    # ricerca intera che risulta «già calda» dichiara pronto il processo.
    import lex.ricerca_unica as ricerca_unica

    monkeypatch.setattr(ricerca_unica, "_RISCALDAMENTO_AVVIATO", False)
    monkeypatch.setattr(ricerca_unica, "_gia_caldo", lambda gruppi, tempi: True)
    monkeypatch.setattr(ricerca_unica, "_lavori", lambda d, tipi, **_k: {"norme": lambda: ([], [], 0)})
    pronto = ricerca_unica._PRONTO.is_set()
    ricerca_unica._PRONTO.clear()
    try:
        esito = ricerca_unica.cerca("usucapione", ["norme"], config={})
        assert esito["ok"] and ricerca_unica._PRONTO.is_set()
    finally:
        if pronto:
            ricerca_unica._PRONTO.set()
        else:
            ricerca_unica._PRONTO.clear()
