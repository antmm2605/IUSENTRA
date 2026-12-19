"""Ricerca di riserva sulle fonti ufficiali (lex/ricerca_ufficiale): cerca, legge, cita alla lettera, riporta.

Casi chiesti dall'avvocato il 19/12/2026:
- fonte locale assente → ricerca ufficiale → risposta con citazione → importazione;
- dati di un cliente nella domanda → non escono;
- sito non raggiungibile → Lex lo dice e non inventa;
- fonte non ufficiale → segnalata e non usata come base;
- domanda successiva → risposta in locale.
La rete è finta: nessuna richiesta esce dal PC durante i test.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from lex.retrieval.filtro_ricerca_esterna import filtra_per_ricerca_esterna
from lex.ricerca_ufficiale import archivio, servizio
from lex.ricerca_ufficiale.passo import letterale
from lex.ricerca_ufficiale.rete import ClienteCortese, FonteNonRaggiungibile
from lex.ricerca_ufficiale.richiesta import richiesta_da_domanda

TESTO_CIRCOLARE = (
    "<p>1. Premessa</p><p>Con la presente circolare si forniscono le istruzioni per l'applicazione dell'articolo 1, "
    "comma 200, della legge 30 dicembre 2025, n. 199, in materia di esonero contributivo per le lavoratrici madri.</p>"
    "<p>2. Destinatarie</p><p>L'esonero spetta alle lavoratrici madri di due o più figli, titolari di un rapporto di "
    "lavoro dipendente, fino al compimento del decimo anno di età del figlio più piccolo, nel limite di spesa "
    "previsto dalla legge.</p><p>3. Misura</p><p>L'esonero è pari al cento per cento della quota dei contributi "
    "previdenziali a carico della lavoratrice, nel limite massimo annuo di 3.000 euro riparametrato su base mensile.</p>"
)
ELENCO_INPS = {"result": "OK", "data": {"results": [
    {"selectors": "circolari-e-messaggi.2026.02.circolare-numero-12-del-03-02-2026_15200",
     "path": "/content/dam/inps-site/it/scorporati/circolari-e-messaggi/2026/02/circolare-numero-12-del-03-02-2026_15200",
     "oggetto": "Esonero contributivo per le lavoratrici madri. Istruzioni operative", "numero": "12", "tipo": "Circolare"},
    {"selectors": "circolari-e-messaggi.2019.01.circolare-numero-12-del-25-01-2019_900",
     "path": "/content/dam/inps-site/it/scorporati/circolari-e-messaggi/2019/01/circolare-numero-12-del-25-01-2019_900",
     "oggetto": "Altra circolare con lo stesso numero", "numero": "12", "tipo": "Circolare"},
]}}
XHTML_UE = """<html><body><div class="eli-main-title"><p class="oj-doc-ti">REGOLAMENTO (UE) 2030/77 DEL PARLAMENTO
EUROPEO E DEL CONSIGLIO</p><p class="oj-doc-ti">del 3 marzo 2030</p><p class="oj-doc-ti">relativo alla prova</p></div>
<div class="eli-subdivision" id="art_1"><p class="oj-ti-art">Articolo 1</p><div class="eli-title"><p class="oj-sti-art">
Oggetto</p></div><p class="oj-normal">Il presente regolamento stabilisce le regole della prova documentale.</p></div>
<div class="eli-subdivision" id="art_2"><p class="oj-ti-art">Articolo 2</p><div class="eli-title"><p class="oj-sti-art">
Definizioni</p></div><p class="oj-normal">1. Ai fini del presente regolamento si intende per «prova» il documento
letto dalla fonte ufficiale.</p><p class="oj-normal">2. Ogni definizione si applica dalla data di entrata in vigore.</p>
</div></body></html>"""


class _Risposta:
    def __init__(self, url, stato=200, testo="", contenuto=None, tipo="text/html"):
        self.url, self.status_code = url, stato
        self.content = contenuto if contenuto is not None else testo.encode("utf-8")
        self.text = testo or self.content.decode("utf-8", "ignore")
        self.headers = {"Content-Type": tipo}


class _Sessione:
    """Sito finto: indirizzo (o suo inizio) → risposta. Annota tutto ciò che viene chiesto."""

    def __init__(self, pagine=None, errore=None):
        self.pagine, self.errore, self.chiamate, self.headers = pagine or {}, errore, [], {}

    def _rispondi(self, url, dati):
        self.chiamate.append((url, json.dumps(dati, ensure_ascii=False, default=str)))
        if self.errore and not url.endswith("/robots.txt"):
            raise self.errore
        for chiave, risposta in self.pagine.items():
            if url.startswith(chiave):
                return risposta(url) if callable(risposta) else risposta
        return _Risposta(url, 404)

    def get(self, url, params=None, timeout=None, headers=None, **_):
        return self._rispondi(url, params)

    def post(self, url, data=None, timeout=None, headers=None, **_):
        return self._rispondi(url, data)


def _sito_inps():
    def scheda(url):
        return _Risposta(url, testo=json.dumps({"testoCompleto": TESTO_CIRCOLARE}), tipo="application/json")
    return _Sessione({
        "https://www.inps.it/robots.txt": _Risposta("https://www.inps.it/robots.txt", testo="User-Agent: *\nAllow: /\n"),
        "https://www.inps.it/content/scorporati/search/": lambda url: _Risposta(url, testo=json.dumps(ELENCO_INPS)),
        "https://www.inps.it/content/dam/inps-site/it/scorporati/circolari-e-messaggi/2026/02/": scheda,
    })


def _rete(sessione, **altro):
    return ClienteCortese(sessione=sessione, pausa=0, robots={}, **altro)


@pytest.fixture()
def archivi(tmp_path, monkeypatch):
    monkeypatch.setenv("PCT_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEX_FONTI_RIPORTATE_DB", str(tmp_path / "fonti_riportate.sqlite"))
    monkeypatch.setenv("PCT_PRASSI_DB", str(tmp_path / "prassi.sqlite"))
    monkeypatch.setenv("GAZZETTA_UFFICIALE_DB", str(tmp_path / "gazzetta_ufficiale.sqlite"))
    monkeypatch.setenv("PCT_NORMATTIVA_DB", str(tmp_path / "normattiva.sqlite"))
    monkeypatch.setenv("PCT_GIURISPRUDENZA_DB", str(tmp_path / "giurisprudenza.json"))
    monkeypatch.delenv("LEX_RICERCA_UFFICIALE", raising=False)
    return tmp_path


DOMANDA = "Cosa prevede la circolare INPS n. 12 del 2026?"


# --- 1. fonte locale assente → ricerca ufficiale → risposta con citazione → importazione -------------------------

def test_fonte_assente_si_cerca_sul_sito_ufficiale_si_cita_alla_lettera_e_si_riporta(archivi):
    sessione = _sito_inps()
    esito = servizio.cerca_e_riporta(DOMANDA, rete=_rete(sessione))

    assert esito.stato == "trovata"
    assert esito.documento.titolo == "Circolare INPS n. 12 del 03/02/2026"          # quella del 2026, non del 2019
    assert letterale(esito.passo.testo, esito.documento.testo)
    testo = servizio.testo_risposta(esito)
    assert testo.startswith("Nel nostro archivio non c'è: l'ho cercato sulla fonte ufficiale (INPS).")
    assert f"«{esito.passo.testo}»" in testo
    assert "https://www.inps.it/it/it/inps-comunica/atti/circolari-messaggi-e-normativa/dettaglio." in testo
    assert f"letto il {esito.documento.letto_il[8:10]}/{esito.documento.letto_il[5:7]}/{esito.documento.letto_il[:4]}" in testo
    assert "L'ho riportato nel nostro archivio (archivio della prassi)" in testo

    # Importazione con il metodo dell'archivio della prassi: testo, indirizzo ufficiale, impronta.
    with sqlite3.connect(archivi / "prassi.sqlite") as conn:
        riga = conn.execute("SELECT ente, tipo, numero, data, url, stato, sha256, letto_il FROM documenti").fetchone()
    assert riga[:4] == ("INPS", "Circolare", "12", "2026-02-03") and riga[5] == "letto"
    assert riga[4].startswith("https://www.inps.it/") and riga[6] == esito.documento.sha256 and riga[7]
    registro = archivio.elenco_riportate()
    assert [(r["fonte"], r["archivio"], r["sha256"]) for r in registro] == [("inps", "archivio della prassi", esito.documento.sha256)]
    assert registro[0]["url"].startswith("https://www.inps.it/") and registro[0]["letto_il"] == esito.documento.letto_il


# --- 2. domanda successiva → risposta in locale ------------------------------------------------------------------

def test_la_domanda_successiva_si_risponde_dall_archivio_locale_senza_rete(archivi):
    prima = servizio.cerca_e_riporta(DOMANDA, rete=_rete(_sito_inps()))
    spenta = _Sessione(errore=AssertionError("la seconda domanda non deve uscire dal PC"))

    dopo = servizio.cerca_e_riporta("Che cosa dice la circolare INPS n. 12 del 2026?", rete=_rete(spenta))

    assert dopo.stato == "riportata_locale" and spenta.chiamate == []
    assert dopo.passo.testo == prima.passo.testo and dopo.documento.testo == prima.documento.testo
    testo = servizio.testo_risposta(dopo)
    assert testo.startswith("È nel nostro archivio: l'avevo riportato dalla fonte ufficiale (INPS) il ")
    assert f"«{prima.passo.testo}»" in testo and prima.documento.url in testo


def test_documento_gia_nell_archivio_per_altra_via_la_ricerca_non_parte(archivi):
    from pct.prassi.archivio import ArchivioPrassi, identificativo

    voce = {"ente": "INPS", "tipo": "Circolare", "numero": "12", "data": "2026-02-03", "oggetto": "x",
            "url": "https://www.inps.it/x", "url_testo": "https://www.inps.it/y"}
    locale = ArchivioPrassi(archivi / "prassi.sqlite")
    locale.aggiungi([voce])
    locale.salva_testo(identificativo("INPS", "Circolare", "12", "2026-02-03"),
                       "OGGETTO: esonero contributivo. Testo già acquisito dal lavoro notturno dell'archivio della prassi.")
    spenta = _Sessione(errore=AssertionError("fonte già in locale: nessuna richiesta esterna"))

    esito = servizio.cerca_e_riporta(DOMANDA, rete=_rete(spenta))

    assert esito.stato == "in_locale" and spenta.chiamate == []
    testo = servizio.testo_risposta(esito)
    assert testo.startswith("È nel nostro archivio (archivio della prassi).")
    assert "«OGGETTO: esonero contributivo. Testo già acquisito dal lavoro notturno dell'archivio della prassi.»" in testo
    assert "https://www.inps.it/x" in testo and archivio.elenco_riportate() == []


def test_norma_gia_in_biblioteca_la_legge_il_resto_di_lex(archivi):
    from lex.normativa.normattiva_importer import ensure_schema

    with sqlite3.connect(archivi / "normattiva.sqlite") as conn:
        ensure_schema(conn)
        conn.execute("INSERT INTO normative_documents (collection_name, zip_path, xml_entry, tipo_atto, numero, data_atto, "
                     "titolo, urn, vigenza, xml_sha256) VALUES ('Leggi', 'z', 'LEGGE_20120127_3/x.xml', 'Legge', '3', "
                     "'2012-01-27', 't', 'urn:nir:stato:legge:2012-01-27;3', 'VIGENTE', 'abc')")
    spenta = _Sessione(errore=AssertionError("norma già in biblioteca: nessuna richiesta esterna"))
    esito = servizio.cerca_e_riporta("Cosa prevede l'art. 6 della legge 3/2012?", rete=_rete(spenta))
    assert esito.stato == "in_locale" and servizio.testo_risposta(esito) == "" and spenta.chiamate == []


def test_decreto_del_presidente_non_passa_per_decreto_ministeriale(archivi, monkeypatch):
    """Caso reale della prova del 19/12/2026: «d.m. 1444/1968» trovava in Gazzetta il d.P.R. 1444/1968."""
    monkeypatch.setenv("PCT_NORMATTIVA_DB", str(archivi / "assente.sqlite"))
    akn = ('<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><preface><p><docType>DECRETO DEL '
           'PRESIDENTE DELLA REPUBBLICA</docType><docDate date="1968-11-19">19 novembre 1968</docDate><docNumber>1444'
           '</docNumber><docTitle>Dichiarazione di ente ospedaliero</docTitle></p></preface><body><article eId="art_1">'
           '<num>Art. 1</num><paragraph><content><p>Testo.</p></content></paragraph></article></body></act></akomaNtoso>')
    gu, nv = "https://www.gazzettaufficiale.it", "https://www.normattiva.it"
    atto = f"{gu}/atto/serie_generale/caricaDettaglioAtto/originario?atto.dataPubblicazioneGazzetta=1969-03-07&atto.codiceRedazionale=068U1444"
    sessione = _Sessione({
        f"{gu}/robots.txt": _Risposta(f"{gu}/robots.txt", 404), f"{nv}/robots.txt": _Risposta(f"{nv}/robots.txt", 404),
        f"{gu}/ricerca/atto/": lambda url: _Risposta(url, testo="<form></form>"),
        f"{gu}/do/ricerca/atto/": lambda url: _Risposta(atto, testo="<html></html>"),
        f"{gu}/atto/serie_generale/caricaDettaglioAtto": lambda url: _Risposta(
            url, testo="<div id='testa_atto_preview'>DECRETO DEL PRESIDENTE DELLA REPUBBLICA 19 novembre 1968, n. 1444</div><pre>Art. 1\nTesto.</pre>"),
        f"{nv}/atto/caricaDettaglioAtto": lambda url: _Risposta(url, testo='<a href="/do/atto/caricaAKN?dataGU=19690307&amp;codiceRedaz=068U1444&amp;dataVigenza=20261219">x</a>'),
        f"{nv}/do/atto/caricaAKN": lambda url: _Risposta(url, testo=akn, tipo="text/xml"),
    })
    esito = servizio.cerca_e_riporta("Cosa prevede l'art. 3 del d.m. 1444/1968?", rete=_rete(sessione), motore=lambda _t: [])
    assert esito.stato == "non_trovata" and esito.documento is None and archivio.elenco_riportate() == []


# --- 3. dati di un cliente nella domanda → non escono ------------------------------------------------------------

def test_i_dati_del_cliente_non_escono_verso_il_sito(archivi):
    sessione = _sito_inps()
    domanda = ("Cosa prevede la circolare INPS n. 12 del 2026 per la mia cliente Lucia Bianchetti, nata a Catanzaro, "
               "CF BNCLCU85M41C352K, tel. 0961 123456, lucia.bianchetti@example.it, causa RG 1234/2025, credito di 12.500 euro?")

    esito = servizio.cerca_e_riporta(domanda, rete=_rete(sessione))

    assert esito.stato == "trovata" and esito.parole_tolte > 0
    uscito = " ".join(f"{url} {dati}" for url, dati in sessione.chiamate).lower()
    uscito += " " + json.dumps(esito.uscite, ensure_ascii=False, default=str).lower()
    for dato in ("bianchetti", "lucia", "catanzaro", "bnclcu85m41c352k", "0961", "123456", "example.it", "1234/2025",
                 "12.500", "cliente"):
        assert dato not in uscito, dato
    # Gli indirizzi nascono solo dagli estremi pubblici: il numero della circolare, codificato dal servizio INPS.
    assert all(url.startswith("https://www.inps.it/") for url, _ in sessione.chiamate)
    # Nemmeno il registro e l'archivio locale ricevono i dati del cliente: ci va il documento, non la domanda.
    assert "bianchetti" not in json.dumps(archivio.elenco_riportate(), ensure_ascii=False).lower()


def test_la_richiesta_nasce_solo_dal_testo_filtrato():
    filtrato, richiesta = richiesta_da_domanda("risoluzione n. 5/E del 2026 per il sig. Mario Rossi di Lamezia Terme")
    assert filtrato.testo == "risoluzione n. 5/E del 2026"
    assert (richiesta.fonte, richiesta.tipo, richiesta.numero, richiesta.anno, richiesta.parole) == ("ade", "Risoluzione", "5", "2026", ())
    # Senza estremi giuridici non c'è niente da cercare fuori.
    assert richiesta_da_domanda("che cosa devo dire a Mario Rossi sulla sua causa?")[1] is None


@pytest.mark.parametrize("domanda, attesi", [
    ("art. 5 del regolamento (UE) 2024/1689", ("eurlex", "1689", "2024", "5")),
    ("direttiva 2004/38/CE", ("eurlex", "38", "2004", "")),
    ("sentenza della Corte costituzionale n. 192 del 2024", ("consulta", "192", "2024", "")),
    ("messaggio INPS n. 4258 del 18 dicembre 2026", ("inps", "4258", "2026", "")),
    ("circolare INAIL n. 50 del 2026", ("inail", "50", "2026", "")),
    ("provvedimento del Garante doc. web n. 9870832", ("garante", "9870832", "", "")),
    ("art. 3 legge 104/1992", ("normattiva", "104", "1992", "3")),
    ("d.lgs. 31 marzo 2023, n. 36 art. 1", ("normattiva", "36", "2023", "1")),
    ("decreto del Ministero della giustizia 7 agosto 2023 n. 110", ("normattiva", "110", "2023", "")),
    ("d.m. 147/2022 art. 2", ("gazzetta", "147", "2022", "2")),
    ("risposta n. 250 del 2026", ("ade", "250", "2026", "")),
    ("Cass. civ. sez. un. n. 12345/2025", ("cassazione", "12345", "2025", "")),
])
def test_estremi_riconosciuti(domanda, attesi):
    richiesta = richiesta_da_domanda(domanda)[1]
    assert (richiesta.fonte, richiesta.numero, richiesta.anno, richiesta.articolo) == attesi


@pytest.mark.parametrize("domanda", [
    "cosa prevede l'art. 2051 c.c.?",                 # codice: è nella biblioteca, non serve un numero d'atto
    "circolare n. 5 del 2024",                        # senza ente non si attribuisce a nessuno
    "circolare del signor Verdi n. 5 del 2020",       # un nome dopo «circolare» non è un ente
    "risoluzione n. 1/DF del 2024",                   # altro ente, non collegato
])
def test_estremi_non_attribuibili_non_fanno_partire_la_ricerca(domanda):
    assert richiesta_da_domanda(domanda)[1] is None


def test_il_filtro_lascia_uscire_la_prassi_con_l_ente_ma_non_i_nomi():
    assert filtra_per_ricerca_esterna("circolare INPS n. 12 del 2026 per Mario Rossi").testo == "circolare INPS n. 12 del 2026"
    assert filtra_per_ricerca_esterna("decreto del Ministero della giustizia 7 agosto 2023 n. 110").estremi == 1
    assert "rossi" not in filtra_per_ricerca_esterna("decreto del ministero Rossi Mario n. 5 del 2020").testo.lower()


# --- 4. sito non raggiungibile → Lex lo dice e non inventa -------------------------------------------------------

def test_sito_non_raggiungibile_lex_lo_dice_e_non_riporta_nessun_testo(archivi):
    sessione = _sito_inps()
    sessione.errore = ConnectionError("rete assente")

    esito = servizio.cerca_e_riporta(DOMANDA, rete=_rete(sessione), motore=lambda _t: [])

    assert esito.stato == "non_raggiungibile" and esito.documento is None and esito.passo is None
    testo = servizio.testo_risposta(esito)
    assert "Nel nostro archivio non c'è la circolare INPS n. 12 del 2026" in testo
    assert "non sono riuscito a leggerlo" in testo and "Non ti riporto un testo che non ho letto" in testo
    assert "«" not in testo and archivio.elenco_riportate() == [] and not (archivi / "prassi.sqlite").exists()


def test_documento_inesistente_sul_sito_non_si_inventa(archivi):
    esito = servizio.cerca_e_riporta("circolare INPS n. 999 del 2026", rete=_rete(_sito_inps()), motore=lambda _t: [])
    assert esito.stato == "non_trovata" and esito.documento is None
    assert "senza esito" in servizio.testo_risposta(esito) and archivio.elenco_riportate() == []


def test_tempo_massimo_superato_si_ferma_e_lo_dice(archivi):
    orologio = iter([0.0] + [100.0] * 50)
    rete = ClienteCortese(sessione=_sito_inps(), pausa=0, robots={}, secondi=10, adesso=lambda: next(orologio))
    esito = servizio.cerca_e_riporta(DOMANDA, rete=rete, motore=lambda _t: [])
    assert esito.stato == "non_raggiungibile" and "tempo massimo" in esito.motivo


def test_robots_che_vieta_la_pagina_viene_rispettato(archivi):
    sessione = _sito_inps()
    sessione.pagine["https://www.inps.it/robots.txt"] = _Risposta("https://www.inps.it/robots.txt",
                                                                  testo="User-agent: *\nDisallow: /content/\n")
    esito = servizio.cerca_e_riporta(DOMANDA, rete=_rete(sessione), motore=lambda _t: [])
    assert esito.stato == "non_raggiungibile" and "robots.txt" in esito.motivo
    assert [url for url, _ in sessione.chiamate] == ["https://www.inps.it/robots.txt"]


def test_robots_non_leggibile_per_errore_del_sito_non_si_legge_niente():
    sessione = _Sessione({"https://www.inps.it/robots.txt": _Risposta("https://www.inps.it/robots.txt", 503)})
    with pytest.raises(FonteNonRaggiungibile):
        _rete(sessione).get("https://www.inps.it/content/x.json")
    assert len(sessione.chiamate) == 1


# --- 5. fonte non ufficiale → segnalata e non usata come base ----------------------------------------------------

def test_fonte_non_ufficiale_segnalata_e_mai_usata_come_base(archivi):
    def motore(testo):
        assert "bianchetti" not in testo.lower()            # anche al motore generico arriva solo il testo filtrato
        return [{"title": "Circolare INPS 999/2026 commentata", "url": "https://www.brocardi.it/notizie/circolare-999.html",
                 "excerpt": "Secondo la circolare l'esonero spetta a tutti senza limiti."},
                {"title": "INPS - Circolari", "url": "https://www.inps.it/it/it/inps-comunica/atti.html"}]

    esito = servizio.cerca_e_riporta("cosa dice la circolare INPS n. 999 del 2026 per Lucia Bianchetti?",
                                     rete=_rete(_sito_inps()), motore=motore)

    assert esito.stato == "non_trovata" and esito.documento is None
    assert [(p["url"].split("/")[2], p["ufficiale"]) for p in esito.altre_pagine] == [("www.brocardi.it", False), ("www.inps.it", True)]
    testo = servizio.testo_risposta(esito)
    assert "https://www.brocardi.it/notizie/circolare-999.html (fonte non ufficiale, solo per orientarsi)" in testo
    assert "che non ho usato per rispondere" in testo
    assert "esonero spetta a tutti" not in testo and "«" not in testo         # il suo contenuto non entra nella risposta
    assert archivio.elenco_riportate() == []                                    # e non si importa


def test_un_sito_non_ufficiale_non_si_legge_mai():
    sessione = _Sessione()
    for url in ("https://www.brocardi.it/codice-civile/art2051.html", "http://www.inps.it/x", "https://inps.it.esempio.org/x"):
        with pytest.raises(FonteNonRaggiungibile):
            _rete(sessione).get(url)
    assert sessione.chiamate == []
    assert not servizio.dominio_ufficiale("https://www.brocardi.it/x") and servizio.dominio_ufficiale("https://www.inps.it/x")
    assert not servizio.dominio_ufficiale("https://inps.it.esempio.org/x")


# --- guardie anti-invenzione e confronto degli estremi -----------------------------------------------------------

def test_le_guardie_della_chat_fermano_un_riferimento_non_presente_nel_documento(archivi):
    esito = servizio.cerca_e_riporta(DOMANDA, rete=_rete(_sito_inps()), importa=False)
    buona = servizio.testo_risposta(esito)
    assert servizio.guardie("circolare INPS n. 12 del 2026", buona, esito.documento) == []
    inventata = buona + "\nLo conferma Cass. n. 22222/2023 e l'art. 77 del d.lgs. n. 81/2015."
    assert servizio.guardie("circolare INPS n. 12 del 2026", inventata, esito.documento)


def test_atto_con_estremi_diversi_da_quelli_chiesti_non_si_usa(archivi, monkeypatch):
    monkeypatch.setenv("PCT_NORMATTIVA_DB", str(archivi / "assente.sqlite"))
    akn = ('<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><preface><p><docType>DECRETO-LEGGE'
           '</docType><docDate date="2025-01-16">16 gennaio 2025</docDate><docNumber>1</docNumber><docTitle>Altro atto'
           '</docTitle></p></preface><body><article eId="art_1"><num>Art. 1</num><paragraph><content><p>Testo.</p>'
           '</content></paragraph></article></body></act></akomaNtoso>')
    sito = "https://www.normattiva.it"
    sessione = _Sessione({
        f"{sito}/robots.txt": _Risposta(f"{sito}/robots.txt", testo="User-agent: *\nDisallow: /ricerca/\n"),
        f"{sito}/uri-res/N2Ls": lambda url: _Risposta(url, testo='<a href="/do/atto/caricaAKN?dataGU=20250116&amp;codiceRedaz=25G00001&amp;dataVigenza=20261219">x</a>'),
        f"{sito}/do/atto/caricaAKN": lambda url: _Risposta(url, testo=akn, tipo="text/xml"),
        "https://www.gazzettaufficiale.it/robots.txt": _Risposta("https://www.gazzettaufficiale.it/robots.txt", 404),
    })
    esito = servizio.cerca_e_riporta("cosa dice la legge n. 1 del 2025?", rete=_rete(sessione), motore=lambda _t: [])
    assert esito.stato == "non_trovata" and esito.documento is None and archivio.elenco_riportate() == []


# --- atto dell'Unione: biblioteca, articolo e comma --------------------------------------------------------------

def _sito_ue():
    sito = "https://publications.europa.eu"
    return _Sessione({
        f"{sito}/robots.txt": _Risposta(f"{sito}/robots.txt", testo="User-agent: *\nAllow: /\n"),
        f"{sito}/resource/celex/32030R0077": lambda url: _Risposta(url, testo=XHTML_UE, tipo="application/xhtml+xml;charset=UTF-8"),
    })


def test_regolamento_ue_articolo_citato_alla_lettera_e_riportato_nella_biblioteca(archivi):
    from lex.normativa.normattiva_importer import ensure_schema

    with sqlite3.connect(archivi / "normattiva.sqlite") as conn:
        ensure_schema(conn)
    sessione = _sito_ue()

    esito = servizio.cerca_e_riporta("Cosa prevede l'art. 2 del regolamento (UE) 2030/77?", rete=_rete(sessione))

    assert esito.stato == "trovata" and esito.passo.che_cosa == "art. 2"
    assert "si intende per «prova» il documento letto dalla fonte ufficiale" in esito.passo.testo
    testo = servizio.testo_risposta(esito)
    assert "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:32030R0077" in testo
    assert "non consolidato con le modifiche successive" in testo           # si dice che testo è
    assert esito.importazione == {"archivio": "biblioteca delle norme", "esito": "riportato", "motivo": ""}
    with sqlite3.connect(archivi / "normattiva.sqlite") as conn:
        atto = conn.execute("SELECT collection_name, zip_path, tipo_atto, numero, vigenza, xml_sha256 FROM normative_documents").fetchone()
        articoli = conn.execute("SELECT count(*) FROM normative_articles").fetchone()[0]
    assert atto[0] == archivio.COLLEZIONE and atto[1] == "ricerca_ufficiale:https://publications.europa.eu/resource/celex/32030R0077"
    assert atto[2:5] == ("Regolamento (UE)", "77", "ORIGINALE") and atto[5] == esito.documento.sha256 and articoli == 2

    # Domanda successiva, altro comma: dall'archivio locale, senza rete.
    spenta = _Sessione(errore=AssertionError("non deve uscire"))
    dopo = servizio.cerca_e_riporta("art. 2 comma 2 del regolamento (UE) 2030/77", rete=_rete(spenta))
    assert dopo.stato == "riportata_locale" and dopo.passo.che_cosa == "art. 2, comma 2" and spenta.chiamate == []
    assert dopo.passo.testo == "2. Ogni definizione si applica dalla data di entrata in vigore."


def test_articolo_che_non_esiste_non_viene_sostituito_con_un_altro(archivi):
    esito = servizio.cerca_e_riporta("art. 9 del regolamento (UE) 2030/77", rete=_rete(_sito_ue()), importa=False)
    assert esito.stato == "trovata" and esito.passo is None
    testo = servizio.testo_risposta(esito)
    assert "Nel testo non c'è l'art. 9" in testo and "«" not in testo.replace("«prova»", "")


# --- chat --------------------------------------------------------------------------------------------------------

def test_in_chat_risponde_solo_alle_richieste_di_lettura_per_estremi(archivi, monkeypatch):
    from lex import http_fonte_ufficiale as chat

    chiamate = []
    vero = servizio.cerca_e_riporta
    monkeypatch.setattr(servizio, "cerca_e_riporta", lambda domanda, **k: chiamate.append(domanda) or vero(domanda, rete=_rete(_sito_inps())))

    assert chat.fonte_ufficiale_http_payload("Redigi un ricorso citando la circolare INPS n. 12 del 2026") is None
    assert chat.fonte_ufficiale_http_payload("Cosa scade oggi?") is None
    assert chiamate == ["Cosa scade oggi?"]                    # atto da scrivere: non si interroga nemmeno il servizio

    payload = chat.fonte_ufficiale_http_payload(DOMANDA)
    assert payload["query_type"] == "fonte_ufficiale" and payload["legal_reference_guard_active"] is True
    assert payload["answer"].startswith("Nel nostro archivio non c'è: l'ho cercato sulla fonte ufficiale (INPS).")
    assert payload["sources"][0]["url"].startswith("https://www.inps.it/") and payload["sources"][0]["sha256"]
    assert payload["official_source_search"]["imported"] is True

    seconda = chat.fonte_ufficiale_http_payload(DOMANDA)
    assert seconda["official_source_search"]["status"] == "riportata_locale" and seconda["web_fallback_used"] is False


def test_spegnimento(archivi, monkeypatch):
    monkeypatch.setenv("LEX_RICERCA_UFFICIALE", "0")
    spenta = _Sessione(errore=AssertionError("spenta"))
    assert servizio.cerca_e_riporta(DOMANDA, rete=_rete(spenta)).stato == "non_pertinente" and spenta.chiamate == []


def test_atto_abrogato_la_nota_di_abrogazione_non_passa_per_testo_in_vigore():
    from lex.ricerca_ufficiale.documento import Documento
    from lex.ricerca_ufficiale.passo import scegli

    nota = "((PROVVEDIMENTO ABROGATO DAL DECRETO 24 OTTOBRE 2023, N. 150))"
    documento = Documento(fonte="normattiva", ente="Normattiva", titolo="DECRETO 18/10/2010, n. 180", tipo="D.M.", numero="180",
                          anno="2010", data="2010-10-18", url="https://www.normattiva.it/x", url_testo="https://www.normattiva.it/x",
                          testo=f"Art. 4\n{nota}", versione="testo vigente al 19/12/2026 (Normattiva)",
                          articoli=[{"numero": "4", "rubrica": "", "intestazione": "Art. 4", "testo": nota}])
    richiesta = richiesta_da_domanda("art. 4 del decreto del Ministero della giustizia 18 ottobre 2010 n. 180")[1]
    esito = servizio.Esito("trovata", richiesta=richiesta, documento=documento, passo=scegli(documento, articolo="4"))
    testo = servizio.testo_risposta(esito)
    assert f"«{nota}»" in testo and "la fonte ufficiale segnala che questa disposizione è abrogata" in testo


def test_una_ricerca_senza_esito_non_si_ripete_subito(archivi, monkeypatch):
    sessione = _sito_inps()
    prima = servizio.cerca_e_riporta("circolare INPS n. 999 del 2026", rete=_rete(sessione), motore=lambda _t: [])
    fatte = len(sessione.chiamate)
    dopo = servizio.cerca_e_riporta("circolare INPS n. 999 del 2026", rete=_rete(sessione), motore=lambda _t: [])
    assert (prima.stato, dopo.stato) == ("non_trovata", "non_trovata") and len(sessione.chiamate) == fatte
    assert "ricerca fatta alle" in dopo.motivo and "«" not in servizio.testo_risposta(dopo)
    # Passato il tempo di attesa, si cerca di nuovo.
    vero = servizio.time.time
    monkeypatch.setattr(servizio.time, "time", lambda: vero() + 7 * 3600)
    servizio.cerca_e_riporta("circolare INPS n. 999 del 2026", rete=_rete(sessione), motore=lambda _t: [])
    assert len(sessione.chiamate) > fatte


def _sito_ade_mesi():
    """Archivio delle risoluzioni dell'Agenzia come sul sito il 19/12/2026: la pagina dell'anno elenca i dodici mesi in
    ordine alfabetico e il mese di luglio 2020 ha l'indirizzo «/portale/luglio-20202», senza la parola «risoluzioni»."""
    base = "https://www.agenziaentrate.gov.it"
    mesi = sorted(["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "agosto", "settembre", "ottobre",
                   "novembre", "dicembre"])
    collegamenti = "".join(f'<a href="{base}/portale/{m}-2020-risoluzioni">{m}</a>' for m in mesi)
    collegamenti += f'<a href="{base}/portale/luglio-20202">luglio</a><a href="{base}/portale/luglio-2020-circolari">c</a>'
    luglio = ('<p>Risoluzione n. 40 del 10/07/2020</p><a href="/documents/20143/ris40.pdf">Trattamento IVA delle '
              'prestazioni di prova</a>')
    pagine = {
        base + "/portale/normativa-e-prassi/risoluzioni/archivio-risoluzioni/risoluzioni-2020":
            lambda u: _Risposta(u, testo=collegamenti),
        base + "/portale/normativa-e-prassi/risoluzioni/archivio-risoluzioni": (lambda u: _Risposta(
            u, testo=f'<a href="/portale/normativa-e-prassi/risoluzioni/archivio-risoluzioni/risoluzioni-2020">2020</a>')),
        base + "/portale/normativa-e-prassi/risoluzioni": lambda u: _Risposta(u, testo="<p>nessuna</p>"),
        base + "/portale/luglio-20202": lambda u: _Risposta(u, testo=luglio),
        base + "/documents/20143/ris40.pdf": lambda u: _Risposta(u, contenuto=b"%PDF finto", tipo="application/pdf"),
    }
    pagine.update({f"{base}/portale/{m}-2020-risoluzioni": (lambda u: _Risposta(u, testo="<p>vuota</p>")) for m in mesi})
    return _Sessione(pagine)


def test_agenzia_entrate_legge_tutti_i_mesi_dell_anno_anche_con_indirizzo_irregolare(monkeypatch):
    # Prova sull'8080 del 19/12/2026: «risoluzione n. 40/E del 2020» data per inesistente; è nella pagina di luglio.
    from lex.ricerca_ufficiale import connettori_prassi

    monkeypatch.setattr("pct.prassi.fonti.testo_pdf", lambda _c: "Testo della risoluzione. " * 20)
    sessione = _sito_ade_mesi()
    richiesta = richiesta_da_domanda("Cosa dice la risoluzione dell'Agenzia delle Entrate n. 40/E del 2020?")[1]
    documento = connettori_prassi.agenzia_entrate(richiesta, _rete(sessione))
    assert (documento.numero, documento.data, documento.url) == ("40", "2020-07-10", "https://www.agenziaentrate.gov.it/portale/luglio-20202")
    assert not any("circolari" in url for url, _ in sessione.chiamate)
