"""Connettori della prassi (lex/ricerca_ufficiale/connettori_prassi.py): Agenzia delle Entrate, INPS, INAIL, Garante.

Rete finta, nessuna richiesta esce dal PC. Per ogni ente: il documento trovato con i suoi estremi esatti, e il
documento che non c'è, che non è più pubblicato o che non ha testo leggibile, detto all'avvocato senza inventare.
"""
from __future__ import annotations

import json

import pytest

from lex.ricerca_ufficiale import connettori_prassi as prassi
from lex.ricerca_ufficiale.documento import NonTrovato
from lex.ricerca_ufficiale.rete import ClienteCortese
from lex.ricerca_ufficiale.richiesta import Richiesta
from tests.test_lex_ricerca_ufficiale import _Risposta, _Sessione

TESTO_LUNGO = ("Con la presente circolare si forniscono chiarimenti sull'applicazione della disciplina in materia di "
               "esonero contributivo e di detrazioni per i contribuenti, con esempi pratici e istruzioni operative per "
               "gli uffici territoriali e per i professionisti incaricati della trasmissione delle dichiarazioni. ") * 2


def _cliente(pagine):
    robots = {f"https://{h}/robots.txt": _Risposta(f"https://{h}/robots.txt", 404)
              for h in ("www.agenziaentrate.gov.it", "www.inps.it", "www.inail.it", "www.garanteprivacy.it")}
    return ClienteCortese(sessione=_Sessione({**robots, **pagine}), pausa=0, robots={})


@pytest.fixture()
def pdf_finto(monkeypatch):
    letti = {}

    def testo_pdf(contenuto):
        if contenuto == b"rotto":
            raise ValueError("PDF danneggiato")
        letti["pdf"] = contenuto
        return contenuto.decode("utf-8")

    monkeypatch.setattr("pct.prassi.fonti.testo_pdf", testo_pdf)
    return letti


# --- Agenzia delle Entrate ------------------------------------------------------------------------------------------------

ADE = prassi.ADE
ELENCO_CIRCOLARI = ADE + "/portale/normativa-e-prassi/circolari"
ARCHIVIO_CIRCOLARI = ADE + "/portale/normativa-e-prassi/circolari/archivio-circolari"


def _pagina_ade(*voci, collegamenti=()):
    righe = [f'<a href="{u}">elenco</a>' for u in collegamenti]
    for tipo, numero, data, pdf in voci:
        righe.append(f"<p>{tipo} n. {numero}/E del {data}</p>")
        if pdf:
            righe.append(f'<a href="{pdf}">Oggetto della {tipo.lower()} {numero}</a>')
    return "\n".join(righe)


def _richiesta_ade(numero="7", anno="2024", tipo="Circolare"):
    return Richiesta(fonte="ade", tipo=tipo, numero=numero, anno=anno)


def test_circolare_dell_agenzia_trovata_nella_pagina_del_mese(pdf_finto):
    mese = ADE + "/portale/circolari-marzo-2024"
    # Le chiavi più lunghe prima: il sito finto risponde con la prima che fa da inizio all'indirizzo.
    pagine = {
        ARCHIVIO_CIRCOLARI + "/circolari-2024": lambda url: _Risposta(
            url, testo=_pagina_ade(collegamenti=("/portale/circolari-marzo-2024",))),
        ARCHIVIO_CIRCOLARI: _Risposta(ARCHIVIO_CIRCOLARI, 404),
        ELENCO_CIRCOLARI: _Risposta(ELENCO_CIRCOLARI, testo=_pagina_ade(
            ("Circolare", "3", "10/01/2026", "/documents/c3.pdf"), ("Circolare", "9", "11/01/2026", ""),
            collegamenti=(
                "/portale/normativa-e-prassi/circolari/archivio-circolari/circolari-2024",
                "/portale/normativa-e-prassi/risoluzioni/risoluzioni-2024",     # altro tipo: non si segue
                "/documents/2024/altro.pdf",                                     # documento: non è un elenco
                "https://www.esempio.it/2024/circolari",                         # altro sito: non si segue
                "/portale/altro-2024"))),                                         # né tipo né mese: non si segue
        mese: _Risposta(mese, testo=_pagina_ade(("Circolare", "7", "15/03/2024", "/documents/20143/c7-2024.pdf"))),
        ADE + "/documents/20143/c7-2024.pdf": _Risposta(ADE + "/documents/20143/c7-2024.pdf",
                                                        contenuto=TESTO_LUNGO.encode("utf-8"), tipo="application/pdf"),
    }
    documento = prassi.agenzia_entrate(_richiesta_ade(), _cliente(pagine))
    assert documento.titolo == "Circolare n. 7/E del 15/03/2024" and documento.url == mese
    assert documento.extra["voce"]["numero"] == "7" and documento.data == "2024-03-15"
    assert "esonero contributivo" in documento.testo


def test_documento_dell_agenzia_assente_o_illeggibile(pdf_finto):
    pdf = ADE + "/documents/c7.pdf"
    voce = _pagina_ade(("Circolare", "7", "15/03/2024", "/documents/c7.pdf"))
    with pytest.raises(NonTrovato, match="negli elenchi ufficiali"):
        prassi.agenzia_entrate(_richiesta_ade(numero="8"), _cliente({ELENCO_CIRCOLARI: _Risposta(ELENCO_CIRCOLARI, testo=voce)}))

    base = {ELENCO_CIRCOLARI: _Risposta(ELENCO_CIRCOLARI, testo=voce)}
    with pytest.raises(NonTrovato, match="PDF non è più pubblicato"):
        prassi.agenzia_entrate(_richiesta_ade(), _cliente(base))
    with pytest.raises(NonTrovato, match="non è leggibile"):
        prassi.agenzia_entrate(_richiesta_ade(), _cliente({**base, pdf: _Risposta(pdf, contenuto=b"rotto")}))
    with pytest.raises(NonTrovato, match="non contiene testo leggibile"):
        prassi.agenzia_entrate(_richiesta_ade(), _cliente({**base, pdf: _Risposta(pdf, contenuto=b"breve")}))


def test_risposta_a_interpello_senza_suffisso_e(pdf_finto):
    elenco = ADE + "/portale/normativa-e-prassi/risposte-agli-interpelli/interpelli"
    pdf = ADE + "/documents/r12.pdf"
    pagine = {elenco: _Risposta(elenco, testo="<p>Risposta n. 12 del 02/02/2025</p><a href=\"/documents/r12.pdf\">Oggetto</a>"),
              pdf: _Risposta(pdf, contenuto=TESTO_LUNGO.encode("utf-8"))}
    documento = prassi.agenzia_entrate(_richiesta_ade(numero="12", anno="2025", tipo="Risposta"), _cliente(pagine))
    assert documento.titolo == "Risposta n. 12 del 02/02/2025"


# --- INPS ---------------------------------------------------------------------------------------------------------------

def _inps(scheda):
    from pct.prassi.fonti import INPS

    voce = {"selectors": "circolari-e-messaggi.2026.02.circolare-numero-12-del-03-02-2026_15200",
            "path": "/content/dam/inps-site/it/scorporati/circolari-e-messaggi/2026/02/circolare-numero-12-del-03-02-2026_15200",
            "oggetto": "Esonero", "numero": "12", "tipo": "Circolare"}
    pagine = {f"{INPS}/content/scorporati/search/": lambda url: _Risposta(url, testo=json.dumps({"result": "OK", "data": {"results": [voce]}}))}
    if scheda is not None:
        pagine[f"{INPS}/content/dam/inps-site/it/scorporati/circolari-e-messaggi/2026/02/"] = scheda
    return _cliente(pagine)


RICHIESTA_INPS = Richiesta(fonte="inps", tipo="Circolare", numero="12", anno="2026")


def test_inps_elenco_scheda_o_testo_non_leggibili():
    from pct.prassi.fonti import INPS

    rotto = _cliente({f"{INPS}/content/scorporati/search/": lambda url: _Risposta(url, testo="non json")})
    with pytest.raises(NonTrovato, match="elenco leggibile"):
        prassi.inps(RICHIESTA_INPS, rotto)
    with pytest.raises(NonTrovato, match="scheda non è più pubblicata"):
        prassi.inps(RICHIESTA_INPS, _inps(None))
    with pytest.raises(NonTrovato, match="scheda ufficiale del documento non è leggibile"):
        prassi.inps(RICHIESTA_INPS, _inps(lambda url: _Risposta(url, testo="{rotto")))
    with pytest.raises(NonTrovato, match="non contiene il testo"):
        prassi.inps(RICHIESTA_INPS, _inps(lambda url: _Risposta(url, testo=json.dumps({"testoCompleto": "<p>breve</p>"}))))
    with pytest.raises(NonTrovato, match="non ha un documento con questi estremi"):
        prassi.inps(Richiesta(fonte="inps", tipo="Circolare", numero="12", anno="2019"), _inps(None))


# --- INAIL --------------------------------------------------------------------------------------------------------------

DETTAGLIO_INAIL = ("https://www.inail.it/portale/it/atti-e-documenti/note-provvedimenti-e-istruzioni-operative/"
                   "normativa-circolari-inail/dettaglio.2025.04.circolare-n-15-del-10-aprile-2025.html")


def _elenco_inail():
    return _Risposta(prassi.INAIL_ELENCO, testo=(
        f'<a href="{DETTAGLIO_INAIL}">Circolare n. 15 del 10 aprile 2025 - pubblicato il 11/04/2025</a>'))


def test_circolare_inail_dalla_pagina_e_dal_pdf_integrale(pdf_finto):
    pdf = "https://www.inail.it/portale/it/atti/circolare-15-2025.pdf"
    pagina = (f"<html><body><nav>menu</nav><main><h1>Circolare n. 15</h1><p>Breve presentazione della circolare 15.</p>"
              f"<a href=\"{pdf}\">Testo della circolare</a></main><footer>x</footer></body></html>")
    integrale = "Circolare n. 15 del 10 aprile 2025. " + TESTO_LUNGO
    pagine = {prassi.INAIL_ELENCO: _elenco_inail(), DETTAGLIO_INAIL: _Risposta(DETTAGLIO_INAIL, testo=pagina),
              pdf: _Risposta(pdf, contenuto=integrale.encode("utf-8"))}
    documento = prassi.inail(Richiesta(fonte="inail", tipo="Circolare", numero="15", anno="2025"), _cliente(pagine))
    assert documento.titolo == "Circolare n. 15 del 10 aprile 2025" and documento.data == "2025-04-10"
    assert documento.url_testo == pdf and documento.testo.startswith("Circolare n. 15 del 10 aprile 2025.")

    solo_pagina = (f"<html><body><main><p>Circolare n. 15. {TESTO_LUNGO}</p>"
                   f"<a href=\"{pdf}\">Testo della circolare</a></main></body></html>")
    pagine.update({DETTAGLIO_INAIL: _Risposta(DETTAGLIO_INAIL, testo=solo_pagina), pdf: _Risposta(pdf, contenuto=b"rotto")})
    documento = prassi.inail(Richiesta(fonte="inail", tipo="Circolare", numero="15", anno="2025"), _cliente(pagine))
    assert documento.url_testo == DETTAGLIO_INAIL                               # PDF illeggibile: vale la pagina


def test_circolare_inail_assente_o_senza_testo():
    richiesta = Richiesta(fonte="inail", tipo="Circolare", numero="15", anno="2025")
    with pytest.raises(NonTrovato, match="circolari INAIL più recenti"):
        prassi.inail(Richiesta(fonte="inail", tipo="Circolare", numero="99", anno="2025"),
                     _cliente({prassi.INAIL_ELENCO: _elenco_inail()}))
    with pytest.raises(NonTrovato, match="non è più pubblicata"):
        prassi.inail(richiesta, _cliente({prassi.INAIL_ELENCO: _elenco_inail()}))
    vuota = _Risposta(DETTAGLIO_INAIL, testo="<html><body><main>Pagina in aggiornamento.</main></body></html>")
    with pytest.raises(NonTrovato, match="non contiene il testo"):
        prassi.inail(richiesta, _cliente({prassi.INAIL_ELENCO: _elenco_inail(), DETTAGLIO_INAIL: vuota}))


# --- Garante ------------------------------------------------------------------------------------------------------------

GARANTE = "https://www.garanteprivacy.it/home/docweb/-/docweb-display/docweb/"


def test_provvedimento_del_garante_letto_dal_blocco_di_stampa():
    pagina = ("<html><head><title>Provvedimento del 8 maggio 2025 [10123456] - Garante Privacy</title></head><body>"
              "<div id='div-to-print'>Vedi anche altri documenti</div>"
              f"<div id='div-to-print'>Vedi anche: elenco. [doc. web n. 10123456] Il Garante. {TESTO_LUNGO}</div>"
              "<script>x()</script></body></html>")
    documento = prassi.garante(Richiesta(fonte="garante", tipo="Provvedimento", numero="10123456", anno="2025"),
                               _cliente({GARANTE + "10123456": _Risposta(GARANTE + "10123456", testo=pagina)}))
    assert documento.titolo == "Provvedimento del 8 maggio 2025 [10123456]" and documento.data == "2025-05-08"
    assert documento.testo.startswith("[doc. web n. 10123456]") and documento.tipo == "Provvedimento"


def test_documento_del_garante_inesistente_o_di_altro_numero():
    richiesta = Richiesta(fonte="garante", tipo="Provvedimento", numero="1", anno="2025")
    with pytest.raises(NonTrovato, match="non pubblica un documento"):
        prassi.garante(richiesta, _cliente({}))
    altro = "<html><head><title>Newsletter [999]</title></head><body><div id='div-to-print'>breve</div></body></html>"
    with pytest.raises(NonTrovato, match="non pubblica un documento"):
        prassi.garante(richiesta, _cliente({GARANTE + "1": _Risposta(GARANTE + "1", testo=altro)}))
