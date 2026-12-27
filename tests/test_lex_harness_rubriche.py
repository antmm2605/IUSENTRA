"""Lex senza modello: le domande di diritto senza fatti trovano la norma vigente dalla rubrica ufficiale."""
from __future__ import annotations

import pytest

from lex.harness.http import payload_harness
from lex.harness.rubriche import candidati, disposizione, leggibile, rispondi_da_rubrica

DOMANDA = "Entro quale termine deve costituirsi il convenuto nel rito ordinario? Cita la norma."


@pytest.fixture(autouse=True)
def _senza_archivio_vivo(monkeypatch):
    monkeypatch.setenv("LEX_HARNESS_ARCHIVIO_VIVO", "0")
    monkeypatch.setenv("LEX_HARNESS_GIURISPRUDENZA", "0")


def test_costituzione_del_convenuto_nel_rito_ordinario_e_art_166():
    assert [c.citazione for c in candidati(DOMANDA)] == ["art. 166 c.p.c."]
    esito = rispondi_da_rubrica(DOMANDA, "parere")
    assert esito is not None and esito.norme == ["cpc:166"]
    # Testo vigente dopo il d.lgs. 149/2022: settanta giorni prima dell'udienza di comparizione.
    assert "almeno settanta giorni prima dell'udienza di comparizione" in esito.testo
    assert "normattiva.it" in esito.testo and "28/02/2023" in esito.testo
    assert "AGGIORNAMENTO" not in esito.testo


def test_rito_del_lavoro_sceglie_art_416_e_non_166():
    assert [c.citazione for c in candidati("Entro quale termine deve costituirsi il convenuto nel rito del lavoro?")] \
        == ["art. 416 c.p.c."]


def test_rubrica_non_interamente_richiamata_non_vince():
    # «Costituzione dell'attore» non risponde a una domanda sul convenuto.
    assert "art. 165 c.p.c." not in [c.citazione for c in candidati(DOMANDA)]
    assert candidati("Cosa devo fare?") == []


def test_numeri_e_note_di_normattiva():
    assert leggibile("163bis") == "163-bis" and leggibile("473bis12") == "473-bis.12"
    assert disposizione("Art. 1. Testo ((12)). --------------- AGGIORNAMENTO (12) nota") == "Art. 1. Testo."


def test_payload_harness_risponde_senza_modello(monkeypatch):
    from lex.harness import decisione

    monkeypatch.setattr(decisione, "decidi", lambda domanda: None)
    payload = payload_harness(DOMANDA, risposta_certa=lambda _d: "")
    assert payload is not None
    assert payload["lex_harness"]["rule"] == "norma_per_rubrica"
    assert "art. 166 c.p.c." in payload["answer"]
    assert any("art. 166" in f["title"] for f in payload["sources"])


def test_articolo_fuori_catalogo_letto_dai_testi_dei_codici_senza_archivio_dal_vivo():
    """Collaudo 21/11: la lettura a freddo dell'art. 416 c.p.c. dall'archivio di 5 GB richiedeva 134 s."""
    import time

    inizio = time.monotonic()
    esito = rispondi_da_rubrica("Entro quale termine deve costituirsi il convenuto nel rito del lavoro?", "termine")
    assert time.monotonic() - inizio < 2
    assert esito is not None and esito.norme == ["cpc:416"]
    assert "almeno dieci giorni prima della udienza" in esito.testo
    assert "~art416" in esito.testo


def test_url_normattiva_come_nell_istantanea():
    from lex.harness.rubriche import url_normattiva

    assert url_normattiva("cpc", "473bis12").endswith("1443~art473bis.12")
    assert url_normattiva("cpc", "163bis").endswith("1443~art163bis")

def test_la_rubrica_non_rimpiazza_il_codice_del_rito():
    assert candidati("Termine di costituzione del convenuto nel processo amministrativo davanti al TAR?") == []


# --------------------------------------------------------------- tutti i codici e testi unici (collaudo 07/12/2026)
def test_rubriche_di_tutti_i_codici_e_testi_unici_della_biblioteca():
    from lex.harness import rubriche
    from lex.ricerca_unica.nomi_atti import ATTI_NOTI

    indice = rubriche._indice()
    altri = set(indice) - {"cc", "cpc", "cp", "cpp"}
    assert {"cds", "consumo", "tub", "tuir", "tui", "cpa", "ccii", "privacy", "tue"} <= altri
    assert altri <= {a.chiave for a in ATTI_NOTI}


def test_atto_nominato_si_cerca_solo_in_quell_atto():
    from lex.harness.rubriche import candidati

    trovati = candidati("Quali sono i limiti di velocità nel codice della strada?")
    assert [(c.citazione, c.rubrica) for c in trovati] == [("art. 142 d.lgs. 285/1992", "Limiti di velocita'")]
    recesso = candidati("Nel codice del consumo quanto dura il diritto di recesso?")
    assert recesso and all(c.sigla == "consumo" and c.citazione.endswith("d.lgs. 206/2005") for c in recesso)


@pytest.mark.parametrize("domanda", [
    "Scrivimi la ricetta della carbonara",
    "Una direttiva non recepita non può mai essere invocata da un privato contro lo Stato?",
    "Il datore di lavoro non ha versato i contributi per cinque anni: il lavoratore perde il diritto alla pensione "
    "per quegli anni?",
    "Il mio cliente ha comprato casa e il venditore non vuole consegnare le chiavi: cosa possiamo fare per avere "
    "l'immobile e il risarcimento dei danni subiti nel frattempo?",
])
def test_sotto_la_soglia_di_pertinenza_nessun_articolo(domanda):
    from lex.harness.rubriche import candidati

    assert candidati(domanda) == []


def test_testo_vigente_degli_altri_atti_dai_testi_archiviati():
    from lex.harness.rubriche import candidati, testo_vigente

    c = candidati("Quali sono i limiti di velocità nel codice della strada?")[0]
    riga = testo_vigente(c)
    assert riga and "Limiti di velocit" in riga["testo"] and riga["url"].endswith("1992-04-30;285~art142")


def test_domanda_sul_contenuto_di_un_atto_nominato_riceve_l_articolo():
    from lex.http_norma_per_rubrica import norma_per_rubrica_http_payload

    p = norma_per_rubrica_http_payload("Quali sono i limiti di velocità nel codice della strada?")
    assert p is not None and "art. 142 d.lgs. 285/1992" in p["answer"] and "130 km/h" in p["answer"]
    assert any("1992-04-30;285~art142" in f["url"] for f in p["sources"])
    # Con i fatti di un caso decide l'harness; senza atto nominato si prosegue.
    assert norma_per_rubrica_http_payload("Quali sono i limiti di velocità? Il mio cliente ha preso una multa il 03/12/2026") is None
    assert norma_per_rubrica_http_payload("Quali sono i limiti di velocità?") is None
