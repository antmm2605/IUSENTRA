"""Verifiche tecniche sul testo effettivo della biblioteca Normattiva."""
import json

import pytest

from web.services.lex_colloquio_studio import Clarify, norm, rg
from web.services.lex_lettura_norme import ARCHIVE, archived, reference


@pytest.mark.parametrize("atto,key", [
    ("D.Lgs. n. 24/2023", "dlgs_24_2023"),
    ("D.P.R. 62/2013", "dpr_62_2013"),
    ("legge 40 del 2004", "legge_40_2004"),
    ("decreto legge 179 barra 2012", "dl_179_2012"),
])
def test_riferimenti_biblioteca(atto, key):
    _, actual, article = reference(norm(f"Leggi l’articolo 1 del {atto}"))
    assert actual == key and article == "1"
    with (ARCHIVE / f"{key}.jsonl").open(encoding="utf-8") as stream:
        original = next(row for row in map(json.loads, stream) if row["articolo"] == article)
    assert archived(actual, article) == original


def test_sigla_non_univoca():
    with pytest.raises(Clarify):
        reference(norm("Leggi l’articolo 1 del D.P.M. 24/2023"))


def test_data_non_e_ruolo():
    assert not rg("14/09/2027")


def test_piu_risultati_lettura_della_sola_edizione_datata(monkeypatch):
    from lex.retrieval import normativa
    from web.services.lex_lettura_norme import leggi

    row = archived("dlgs_24_2023", "1")
    monkeypatch.setattr(normativa, "search_normativa_sources", lambda *args, **kwargs: [row, row])
    q = norm("Leggi l’articolo 1 del D.Lgs. 24/2023?")
    state = {}
    chunks = []
    for _ in range(20):
        answer, citation, state = leggi(q, state, "")
        assert row["consolidato_al"] in citation
        if not chunks:
            assert "più risultati" in answer and row["consolidato_al"] in answer
        part = answer.split("va verificata. ")[-1].removeprefix("Proseguo. ")
        chunks.append(part.removesuffix(" Mi dica continua per il seguito."))
        if "lettura" not in state:
            break
    assert " ".join(chunks) == " ".join(row["testo"].split())


def test_intenti_atto_e_contesto():
    from web.services.lex_lettura_atti import richiesta, tema_domanda

    assert richiesta("analizza a fondo il fascicolo", {})
    assert richiesta("leggi il documento numero due", {})
    assert richiesta("cosa dispone il decreto", {})
    assert not richiesta("leggi il decreto legge 179 del 2012", {})
    assert not richiesta("firma il documento", {})
    assert not richiesta("prossime udienze dello studio", {"atto": True})
    assert not richiesta("continua", {"atto": True})
    assert richiesta("continua", {"atto": True, "pos": 490})
    assert tema_domanda("quali sono i termini") == "termini"
    assert tema_domanda("quanto ha liquidato") == "importi"


def test_accesso_atto_senza_sessione():
    from flask import Flask

    from web.services.lex_lettura_atti import leggi_atto

    with Flask(__name__).test_request_context(), pytest.raises(PermissionError):
        leggi_atto("leggi documento uno", "leggi documento uno", {}, "")


def test_nome_visualizzato_e_selezione_numerica():
    from web.services.lex_lettura_atti import nome_richiesto

    assert nome_richiesto("Leggi documento due") == ""
    assert nome_richiesto("Leggi il documento numero 3") == ""
    assert nome_richiesto("Leggi il documento chiamato «Memoria.pdf.p7m»") == "Memoria.pdf.p7m"
    assert nome_richiesto("Analizza il documento Note scritte") == "Note scritte"
    assert nome_richiesto("Leggi il file denominato Ricorso.pdf") == "Ricorso.pdf"


def test_separazione_dispositivo_e_istanze():
    from web.services.lex_lettura_atti import passaggio, tema_domanda

    richiesta = "La parte chiede un termine di trenta giorni per le note scritte."
    for tema in ("decisione", "termini", "udienza"):
        assert not passaggio(richiesta, tema)
        assert not passaggio("Ricorso. Si cita «P.Q.M. assegna trenta giorni».", tema)
    atto = richiesta + " P.Q.M. rigetta l’istanza."
    assert "rigetta" in passaggio(atto, "decisione")
    assert not passaggio(atto, "termini")
    assert not passaggio(atto, "udienza")
    assert "rigetta" not in passaggio(atto, "domande")
    assert "dieci" in passaggio(atto + " Assegna invece dieci giorni.", "termini")
    assert tema_domanda("che termine ha chiesto") == "domande"
    assert tema_domanda("che termine ha disposto il giudice") == "termini"


def test_dispositivo_con_elenco_lungo():
    from web.services.lex_lettura_atti import passaggio

    ordine = "DISPONE la sostituzione dell’udienza con note scritte;"
    termine = "ASSEGNA alle parti termine perentorio sino alla data della predetta udienza;"
    body = ordine + " " + termine + " AVVISA " + "altri avvertimenti " * 60
    assert passaggio(body, "termini") == termine
    assert ordine in passaggio(body, "udienza")
    assert termine in passaggio(body, "decisione")


@pytest.mark.parametrize("autorita", ["Il GdL", "Il G.d.L.", "Il G. d. L.", "Il giudice del lavoro"])
def test_rinvio_in_verbale_dopo_istanze(autorita):
    from web.services.lex_lettura_atti import passaggio

    ordine = f"{autorita} Rinvia per la discussione all’udienza."
    testo = "Verbale. La parte chiede l’accoglimento. " + ordine
    assert passaggio(testo, "decisione") == ordine
    assert passaggio(testo, "udienza") == ordine
    assert not passaggio("Ricorso. Si richiama «" + ordine + "»", "decisione")
    assert not passaggio(testo, "termini")
