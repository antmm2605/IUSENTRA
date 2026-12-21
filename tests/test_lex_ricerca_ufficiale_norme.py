"""Connettori delle norme (lex/ricerca_ufficiale/connettori_norme.py): Normattiva, Gazzetta Ufficiale, EUR-Lex.

Rete finta, nessuna richiesta esce dal PC. Si verifica che l'atto letto abbia esattamente gli estremi chiesti
(numero, anno, tipo): un atto diverso, un testo senza articoli o non leggibile non diventa mai la base della risposta.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from lex.ricerca_ufficiale import connettori_norme as norme
from lex.ricerca_ufficiale.documento import NonTrovato
from lex.ricerca_ufficiale.rete import ClienteCortese, FonteNonRaggiungibile
from lex.ricerca_ufficiale.richiesta import Richiesta
from tests.test_lex_ricerca_ufficiale import XHTML_UE, _Risposta, _Sessione

NV, GU = norme.NORMATTIVA, norme.GAZZETTA
PUB = "https://publications.europa.eu"


def _cliente(pagine):
    robots = {f"{base}/robots.txt": _Risposta(f"{base}/robots.txt", 404) for base in (NV, GU, PUB)}
    return ClienteCortese(sessione=_Sessione({**robots, **pagine}), pausa=0, robots={})


def _akn(tipo="DECRETO LEGISLATIVO", data="2023-03-10", numero="24", articoli=True):
    corpo = ('<article eId="art_1"><num>Art. 1.</num><heading>(Oggetto)</heading><paragraph><content><p>Il presente '
             'decreto disciplina la protezione delle persone che segnalano violazioni.</p></content></paragraph></article>'
             '<article eId="art_2"><num>Art. 2-bis</num><paragraph><content><p>Definizioni.</p></content></paragraph></article>'
             if articoli else "")
    return (f'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><meta><identification>'
            f'<FRBRWork><FRBRalias name="urn:nir" value="urn:nir:stato:decreto.legislativo:{data};{numero}"/></FRBRWork>'
            f'</identification></meta><preface><p><docType>{tipo}</docType><docDate date="{data}">10 marzo 2023</docDate>'
            f'<docNumber>{numero}</docNumber><docTitle>Attuazione della direttiva sul whistleblowing</docTitle></p></preface>'
            f'<body>{corpo}</body></act></akomaNtoso>')


def _richiesta(**campi):
    dati = {"fonte": "normattiva", "tipo": "D.Lgs.", "numero": "24", "anno": "2023", "urn": "stato:decreto.legislativo",
            "tipo_ufficiale": "DECRETO LEGISLATIVO"}
    dati.update(campi)
    return Richiesta(**dati)


def _normattiva(akn):
    return {f"{NV}/uri-res/": lambda url: _Risposta(url, testo='<a href="/do/atto/caricaAKN?dataGU=20230315&amp;'
                                                              'codiceRedaz=23G00032&amp;dataVigenza=20261221">x</a>'),
            f"{NV}/do/atto/caricaAKN": lambda url: _Risposta(url, testo=akn, tipo="text/xml")}


# --- Normattiva ---------------------------------------------------------------------------------------------------------

def test_atto_vigente_letto_da_normattiva_con_i_suoi_articoli():
    documento = norme.normattiva(_richiesta(), _cliente(_normattiva(_akn())))
    assert documento.titolo.startswith("DECRETO LEGISLATIVO 10/03/2023, n. 24")
    assert [a["numero"] for a in documento.articoli] == ["1", "2bis"]
    assert documento.articoli[0]["rubrica"] == "Oggetto" and documento.extra["vigenza"] == "2026-12-21"
    assert documento.versione == "testo vigente al 21/12/2026 (Normattiva)"


def test_normattiva_senza_atto_o_con_un_atto_diverso_non_si_usa():
    with pytest.raises(NonTrovato, match="indirizzo permanente"):
        norme.normattiva(_richiesta(urn=""), _cliente({}))
    with pytest.raises(NonTrovato, match="non ha un atto"):
        norme.normattiva(_richiesta(), _cliente({}))                            # pagina 404
    senza_collegamento = {f"{NV}/uri-res/": lambda url: _Risposta(url, testo="<html>nessun atto</html>")}
    with pytest.raises(NonTrovato, match="non ha un atto"):
        norme.normattiva(_richiesta(), _cliente(senza_collegamento))
    with pytest.raises(FonteNonRaggiungibile, match="non ha restituito il testo"):
        norme.normattiva(_richiesta(), _cliente(_normattiva("<non xml")))
    with pytest.raises(NonTrovato, match="estremi diversi"):
        norme.normattiva(_richiesta(), _cliente(_normattiva(_akn(tipo="DECRETO DEL PRESIDENTE DELLA REPUBBLICA"))))
    with pytest.raises(NonTrovato, match="articoli leggibili"):
        norme.normattiva(_richiesta(), _cliente(_normattiva(_akn(articoli=False))))


# --- Gazzetta Ufficiale -------------------------------------------------------------------------------------------------

def _ricerca_gu(*codici):
    collegamenti = "".join(f'<a href="/atto/serie_generale/caricaDettaglioAtto/originario?atto.dataPubblicazioneGazzetta='
                           f'2024-03-{12 + i}&amp;atto.codiceRedazionale={c}">x</a>' for i, c in enumerate(codici))
    return {f"{GU}/ricerca/atto/": lambda url: _Risposta(url, testo="<form></form>"),
            f"{GU}/do/ricerca/atto/": lambda url: _Risposta(f"{GU}/do/ricerca/atto/esito", testo=collegamenti)}


@pytest.fixture()
def testi_gu(monkeypatch):
    from pct.gazzetta import testo_atto

    testi: dict[str, object] = {}

    def leggi_testo(url, sessione):
        codice = url.rsplit("=", 1)[1]
        letto = testi.get(codice)
        if letto is None:
            raise testo_atto.TestoNonDisponibile("assente")
        return letto

    monkeypatch.setattr(testo_atto, "leggi_testo", leggi_testo)
    return testi


def _letto(intestazione, testo="Art. 1\nOggetto\nIl decreto stabilisce le tariffe.\nArt. 2\n1. Entra in vigore."):
    return SimpleNamespace(intestazione=intestazione, testo=testo, url_testo=f"{GU}/atto/testo", articoli=2)


def test_decreto_ministeriale_letto_dalla_gazzetta_se_normattiva_non_lo_ha(testi_gu):
    testi_gu["24A01234"] = _letto("DECRETO 20 febbraio 2024, n. 15 Tariffe")
    richiesta = Richiesta(fonte="gazzetta", tipo="D.M.", numero="15", anno="2024", data="2024-02-20")
    documento = norme.gazzetta(richiesta, _cliente(_ricerca_gu("24A01234")))
    assert documento.titolo == "DECRETO 20 febbraio 2024, n. 15" and documento.data == "2024-02-20"
    assert [a["numero"] for a in documento.articoli] == ["1", "2"] and documento.articoli[0]["rubrica"] == "Oggetto"
    assert documento.extra["codice_redazionale"] == "24A01234"


def test_gazzetta_scarta_gli_atti_diversi_e_non_sceglie_fra_due(testi_gu):
    richiesta = Richiesta(fonte="gazzetta", tipo="D.M.", numero="15", anno="2024")
    with pytest.raises(NonTrovato, match="non ha trovato un atto"):
        norme.gazzetta(richiesta, _cliente(_ricerca_gu()))
    testi_gu.update({
        "24A00001": _letto("DECRETO DEL PRESIDENTE DELLA REPUBBLICA 20 febbraio 2024, n. 15"),   # d.P.R., non d.m.
        "24A00002": _letto("DECRETO 20 febbraio 2023, n. 15"),                                   # altro anno
        "24A00003": _letto("LEGGE 20 febbraio 2024, n. 15"),                                     # altro tipo
    })
    with pytest.raises(NonTrovato, match="non restituisce un atto di questo tipo"):
        norme.gazzetta(richiesta, _cliente(_ricerca_gu("24A00001", "24A00002", "24A00003", "24A00009")))
    testi_gu.update({"24A00004": _letto("DECRETO 20 febbraio 2024, n. 15"), "24A00005": _letto("DECRETO 1 marzo 2024, n. 15")})
    with pytest.raises(NonTrovato, match="più atti con questo numero"):
        norme.gazzetta(richiesta, _cliente(_ricerca_gu("24A00004", "24A00005")))


def test_sessione_della_gazzetta_inoltra_anche_le_richieste_post():
    pagine = {f"{GU}/do/": lambda url: _Risposta(url, testo="ok")}
    assert norme._SessioneGazzetta(_cliente(pagine)).post(f"{GU}/do/x", data={"a": "1"}).text == "ok"


# --- EUR-Lex ------------------------------------------------------------------------------------------------------------

RICHIESTA_UE = Richiesta(fonte="eurlex", tipo="Regolamento (UE)", numero="77", anno="2030", celex="32030R0077")


def test_regolamento_ue_dal_testo_xhtml_e_articoli_non_numerati_scartati():
    xhtml = XHTML_UE.replace("</body>", '<div class="eli-subdivision" id="art_x"><p>Allegato</p></div>'
                                        "<script>traccia()</script></body>")
    pagine = {f"{PUB}/resource/celex/": lambda url: _Risposta(url, testo=xhtml, tipo="application/xhtml+xml")}
    documento = norme.eurlex(RICHIESTA_UE, _cliente(pagine))
    assert [a["numero"] for a in documento.articoli] == ["1", "2"] and documento.data == "2030-03-03"
    assert "traccia()" not in documento.testo


def test_eurlex_estremi_o_formato_non_validi():
    with pytest.raises(NonTrovato, match="non riconosciuti"):
        norme.eurlex(Richiesta(fonte="eurlex", tipo="Regolamento (UE)", numero="77", anno="2030", celex="x"), _cliente({}))
    pdf_altro = {f"{PUB}/resource/celex/": lambda url: _Risposta(url, testo="%PDF", tipo="application/pdf")}
    with pytest.raises(NonTrovato, match="formato leggibile"):
        norme.eurlex(RICHIESTA_UE, _cliente(pdf_altro))
    altro_atto = XHTML_UE.replace("2030/77", "2030/78")
    pagine = {f"{PUB}/resource/celex/": lambda url: _Risposta(url, testo=altro_atto, tipo="text/html")}
    with pytest.raises(NonTrovato, match="non ha gli estremi chiesti"):
        norme.eurlex(RICHIESTA_UE, _cliente(pagine))


TESTO_PDF_UE = ("REGOLAMENTO (CEE) N. 77/2030 DEL CONSIGLIO\ndel 3 marzo 2030\nrelativo alla prova\n"
                "Articolo 1\nOggetto\nIl presente regolamento stabilisce le regole.\nArticolo 2\n1. Si applica da subito.\n")


def test_atto_ue_meno_recente_letto_dal_pdf(monkeypatch):
    monkeypatch.setattr("pct.prassi.fonti.testo_pdf", lambda contenuto: contenuto.decode("utf-8"))

    class Sessione(_Sessione):
        def get(self, url, params=None, timeout=None, headers=None, **_):
            if (headers or {}).get("Accept") == "application/xhtml+xml":
                self.chiamate.append((url, ""))
                return _Risposta(url, 404)
            return super().get(url, params=params, timeout=timeout, headers=headers)

    def cliente(contenuto, tipo="application/pdf"):
        pagine = {f"{PUB}/robots.txt": _Risposta(f"{PUB}/robots.txt", 404),
                  f"{PUB}/resource/celex/": lambda url: _Risposta(url, contenuto=contenuto, tipo=tipo)}
        return ClienteCortese(sessione=Sessione(pagine), pausa=0, robots={})

    documento = norme.eurlex(RICHIESTA_UE, cliente(TESTO_PDF_UE.encode("utf-8")))
    assert documento.versione.endswith("(letto dal PDF ufficiale)") and documento.data == "2030-03-03"
    assert [(a["numero"], a["rubrica"]) for a in documento.articoli] == [("1", "Oggetto"), ("2", "")]

    with pytest.raises(NonTrovato, match="non ha il testo in italiano"):
        norme.eurlex(RICHIESTA_UE, cliente(b"x", tipo="text/html"))
    monkeypatch.setattr("pct.prassi.fonti.testo_pdf", lambda contenuto: (_ for _ in ()).throw(ValueError("rotto")))
    with pytest.raises(NonTrovato, match="non è leggibile"):
        norme.eurlex(RICHIESTA_UE, cliente(b"%PDF"))
    monkeypatch.setattr("pct.prassi.fonti.testo_pdf", lambda contenuto: "Comunicazione senza estremi di atti.")
    with pytest.raises(NonTrovato, match="non ha gli estremi chiesti"):
        norme.eurlex(RICHIESTA_UE, cliente(b"%PDF"))
