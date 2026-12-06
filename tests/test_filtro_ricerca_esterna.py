"""Filtro unico verso i motori di ricerca esterni (decisione dell'avvocato del 06/12/2026).

Ogni domanda che esce verso DuckDuckGo, Yahoo, Google, Ecosia o SearXNG passa da
``lex/retrieval/filtro_ricerca_esterna.py``: escono solo estremi normativi, estremi di sentenze, lessico giuridico
e parole tecniche dei siti ufficiali. I dati qui sotto sono fittizi.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from lex.retrieval import filtro_ricerca_esterna as filtro
from lex.retrieval import official_web
from lex.retrieval.filtro_ricerca_esterna import filtra_per_ricerca_esterna

RADICE = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _senza_anagrafica_e_cache(monkeypatch):
    filtro.imposta_fornitore_anagrafica(lambda parole: [])
    monkeypatch.setattr(official_web, "_SEARCH_CACHE", {})
    yield
    filtro.imposta_fornitore_anagrafica(None)


def _esce(domanda: str, **kwargs: Any) -> str:
    return filtra_per_ricerca_esterna(domanda, **kwargs).testo


# ---------------------------------------------------------------------------
# Dati personali: non escono mai
# ---------------------------------------------------------------------------

def test_caso_dell_avvocato_esce_solo_la_parte_giuridica():
    domanda = ("Mario Rossi CF RSSMRA80A01H501U ha ricevuto un decreto ingiuntivo da Banca X per 12.000 euro, "
               "termine opposizione art. 641 c.p.c.")
    assert _esce(domanda) == "decreto ingiuntivo termine opposizione art. 641 c.p.c."


@pytest.mark.parametrize(
    ("domanda", "atteso"),
    [
        ("mario rossi ha ricevuto un decreto ingiuntivo, termine opposizione art. 641 c.p.c.",
         "decreto ingiuntivo termine opposizione art. 641 c.p.c."),
        ("giovanna esposito chiede il mantenimento dopo la separazione",
         "chiede mantenimento dopo separazione"),
        ("Edil Appalti Generali srl contratto di appalto con la ditta Bianchi risoluzione per inadempimento",
         "contratto appalto risoluzione inadempimento"),
        ("il sig. Giudice abita in Via Garibaldi 12, Milano: sfratto per morosità", "sfratto morosità"),
        ("avv. Conte difende Lucia Ferri: querela per diffamazione", "querela diffamazione"),
        ("RG 1234/2025 Tribunale di Roma udienza del 12/03/2026 termine memoria",
         "Tribunale udienza termine memoria"),
        ("N. 4567/2024 R.G. procedimento penale n. 999/2023 RGNR querela diffamazione", "querela diffamazione"),
        ("mario.rossi@example.com tel. 333 1234567 IBAN IT60X0542811101000000123456 targa AB123CD licenziamento",
         "licenziamento"),
        ("P.IVA 01234567890 Alfa S.p.A. cartella di pagamento", "cartella pagamento"),
        ("decreto ingiuntivo n. 1234/2025 notificato il 3 maggio 2025 a Paolo Neri, opposizione",
         "decreto ingiuntivo notificato opposizione"),
    ],
)
def test_nomi_societa_indirizzi_e_numeri_di_ruolo_non_escono(domanda, atteso):
    assert _esce(domanda) == atteso


@pytest.mark.parametrize("dato", ["rossi", "mario", "RSSMRA80A01H501U", "1234/2025", "12.000", "Garibaldi",
                                  "Milano", "example", "333", "AB123CD", "01234567890", "Neri", "Banca"])
def test_nessun_dato_personale_nel_testo_che_esce(dato):
    domande = [
        "Mario Rossi CF RSSMRA80A01H501U decreto ingiuntivo Banca X 12.000 euro art. 641 c.p.c.",
        "RG 1234/2025 Via Garibaldi 3 Milano mario.rossi@example.com 333 1234567 targa AB123CD sfratto",
        "P.IVA 01234567890 Paolo Neri banca Rossi opposizione",
    ]
    for domanda in domande:
        assert dato.lower() not in _esce(domanda).lower()


def test_parola_giuridica_che_fa_parte_di_un_nome_dell_anagrafica_non_esce():
    filtro.imposta_fornitore_anagrafica(lambda parole: ["Mario Giudice", "Condominio Sole Mare"])
    assert _esce("Mario Giudice chiede il risarcimento del danno al giudice") == "chiede risarcimento danno giudice"
    assert "condominio" not in _esce("delibera del Condominio Sole Mare impugnazione").lower()
    assert _esce("impugnazione delibera condominio") == "impugnazione delibera condominio"


def test_cognome_che_e_una_parola_giuridica_si_toglie_solo_scritto_come_nome():
    filtro.imposta_fornitore_anagrafica(lambda parole: ["Giudice"])
    assert _esce("ricorso per il sig Giudice contro il giudice") == "ricorso giudice"
    assert _esce("ricusazione del giudice") == "ricusazione giudice" or "giudice" in _esce("ricusazione del giudice")


def test_anagrafica_letta_dal_database_dello_studio_solo_per_le_parole_rimaste():
    filtro.imposta_fornitore_anagrafica(None)

    class StudioDb:
        def __init__(self):
            self.parametri: list[tuple] = []

        def fetchall_readonly(self, sql, parametri):
            self.parametri.append(parametri)
            if "FROM clienti" in sql and "giudice" in parametri:
                return [("Mario", "Giudice", "")]
            return []

    studio = StudioDb()
    from flask import Flask

    app = Flask(__name__)
    with app.test_request_context("/"):
        import web.helpers as helpers

        originale = helpers._studio_db
        helpers._studio_db = lambda *a, **k: studio
        try:
            uscita = _esce("Mario Giudice: risarcimento del danno, competenza del giudice")
        finally:
            helpers._studio_db = originale
    assert uscita == "risarcimento danno competenza giudice"
    interrogate = {p[0] for p in studio.parametri}
    assert "mario" not in interrogate  # una parola non giuridica non si cerca nemmeno in anagrafica


# ---------------------------------------------------------------------------
# Le ricerche utili restano utili
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "domanda",
    [
        "testo vigente legge bilancio 2026",
        "26G00056",
        "art. 267 TFUE",
        "interpello 123/2025",
        "D.Lgs. 13 marzo 2026, n. 39",
        "D.Lgs. 39/2026",
        "regolamento (UE) 2016/679",
        "Cass. civ., sez. III, 12 marzo 2024, n. 1234",
        "ECLI:IT:CASS:2020:12345CIV",
        "sentenza n. 242/2019 Corte cost.",
        "risoluzione n. 12/E del 2024",
        "CELEX 32016R0679",
        "causa C-311/18",
        "art. 2, comma 3-bis, lett. a) l. 241/1990",
        "legge Gelli Bianco responsabilità medica",
    ],
)
def test_le_ricerche_giuridiche_escono_intere(domanda):
    risultato = filtra_per_ricerca_esterna(domanda)
    assert risultato.cercabile
    assert risultato.testo == domanda


def test_testi_di_prassi_e_pratica_professionale_restano_cercabili():
    domanda = 'licenziamento per giusta causa "studio legale" avvocati prassi operativa commento professionale'
    assert _esce(domanda) == "licenziamento giusta causa studio legale avvocati prassi operativa commento professionale"
    assert _esce("testo articoli art. 640 c.p. art. 646 c.p.") == "testo articoli art. 640 c.p. art. 646 c.p."
    assert _esce("in via preliminare eccezione di prescrizione") == "preliminare eccezione prescrizione"


def test_parole_che_contengono_sigle_non_diventano_estremi():
    assert _esce("cassa integrazione guadagni") == "cassa integrazione guadagni"
    assert "tar" not in _esce("targa veicolo sequestro").split()


@pytest.mark.parametrize("domanda", ["ciao come stai", "Giovanni Bianchi nato il 3 maggio 1980 a Napoli",
                                     "Mario Rossi 333 1234567", ""])
def test_senza_niente_di_giuridico_non_si_cerca(domanda):
    assert not filtra_per_ricerca_esterna(domanda).cercabile


# ---------------------------------------------------------------------------
# Le ricerche reali passano dal filtro
# ---------------------------------------------------------------------------

class _Risposta:
    def __init__(self, text: str = "", status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code


def test_ricerca_sui_siti_ufficiali_manda_solo_il_testo_filtrato():
    inviati: list[dict[str, Any]] = []

    def finto_get(url, **kwargs):
        inviati.append({"url": url, **dict(kwargs.get("params") or {})})
        return _Risposta('<div class="result"><a class="result__a" href="https://www.normattiva.it/uri-res/N2Ls?'
                         'urn:nir:stato:regio.decreto:1940-10-28;1443~art641">Art. 641 c.p.c.</a></div>')

    risultati = official_web.search_recognized_official_web(
        "Mario Rossi CF RSSMRA80A01H501U ha ricevuto un decreto ingiuntivo da Banca X per 12.000 euro, "
        "termine opposizione art. 641 c.p.c.",
        source_ids=["normattiva"],
        request_get=finto_get,
        limit_results=1,
    )
    assert risultati and "normattiva.it" in risultati[0]["url"]
    motori = [voce for voce in inviati if "duckduckgo" in voce["url"] or "yahoo" in voce["url"]]
    assert motori
    for voce in motori:
        testo = voce.get("q") or voce.get("p")
        assert testo.endswith("decreto ingiuntivo termine opposizione art. 641 c.p.c.")
        assert "Rossi" not in testo and "RSSMRA" not in testo and "12.000" not in testo


def test_senza_termini_giuridici_la_ricerca_esterna_non_parte_e_si_traccia_senza_la_domanda(caplog):
    chiamate: list[str] = []
    diagnostica: list[dict[str, Any]] = []

    def finto_get(url, **kwargs):
        chiamate.append(url)
        return _Risposta("")

    caplog.set_level("INFO")
    assert official_web.search_free_public_web("Mario Rossi 333 1234567 via Verdi", request_get=finto_get,
                                                diagnostics=diagnostica) == []
    assert official_web.search_recognized_official_web("Mario Rossi via Verdi", source_ids=["normattiva"],
                                                       request_get=finto_get) == []
    assert chiamate == []
    assert diagnostica and diagnostica[0]["status"] == "skipped_privacy_filter"
    assert "Rossi" not in str(diagnostica) and "Rossi" not in caplog.text and "333" not in caplog.text


def test_ricerca_web_libera_manda_solo_il_testo_filtrato():
    inviati: list[str] = []

    def finto_get(url, **kwargs):
        params = dict(kwargs.get("params") or {})
        inviati.append(params.get("q") or params.get("p") or "")
        return _Risposta("")

    official_web.search_free_public_web("lucia ferri, Via Roma 3: sfratto per morosità art. 658 c.p.c.",
                                        request_get=finto_get)
    assert inviati and set(inviati) == {"sfratto morosità art. 658 c.p.c."}


def test_local_deep_research_riceve_solo_il_testo_filtrato():
    from lex.integrations.local_deep_research_client import (
        LocalDeepResearchClient,
        LocalDeepResearchPolicyError,
    )

    class Sessione:
        def __init__(self):
            self.corpo: dict[str, Any] = {}

        def post(self, url, json=None, **kwargs):
            self.corpo = dict(json or {})

            class R:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {"research_id": "r1"}

            return R()

    sessione = Sessione()
    client = LocalDeepResearchClient(base_url="http://ldr.local", username="u", password="p", session=sessione)
    client._csrf_token = "t"
    client.start_research("Mario Bianchi prescrizione decennale responsabilità contrattuale art. 2946 c.c.",
                          allow_sensitive=True)
    assert sessione.corpo["query"] == "prescrizione decennale responsabilità contrattuale art. 2946 c.c."
    with pytest.raises(LocalDeepResearchPolicyError):
        client.start_research("Mario Bianchi via Verdi", allow_sensitive=True)


# ---------------------------------------------------------------------------
# Guardia: nessuna nuova chiamata a un motore esterno fuori dal filtro
# ---------------------------------------------------------------------------

_MOTORI = re.compile(
    r"duckduckgo\.com|google\.[a-z.]+/search|googleapis\.com/customsearch|search\.yahoo\.com|ecosia\.org|"
    r"bing\.com/search|search\.brave\.com|startpage\.com|api\.search\.brave|serpapi|qwant\.com|yandex\.[a-z]+/search"
)
_AMMESSI = {"lex/retrieval/official_web.py"}


def test_guardia_gli_indirizzi_dei_motori_stanno_solo_nel_modulo_filtrato():
    elenco = subprocess.run(["git", "ls-files", "*.py"], cwd=RADICE, capture_output=True, text=True, check=True)
    fuori: list[str] = []
    for percorso in elenco.stdout.split():
        if percorso.startswith(("tests/", "lex/tests/")) or "/tests/" in percorso:
            continue
        try:
            testo = (RADICE / percorso).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _MOTORI.search(testo) and percorso not in _AMMESSI:
            fuori.append(percorso)
    assert fuori == [], f"Chiamate a motori esterni fuori dal filtro unico: {fuori}"


def test_guardia_nel_modulo_i_motori_si_interrogano_solo_con_il_testo_filtrato():
    sorgente = (RADICE / "lex/retrieval/official_web.py").read_text(encoding="utf-8")
    albero = ast.parse(sorgente)
    costanti = {"_OFFICIAL_SEARCH_URL", "_OFFICIAL_SEARCH_ENGINES", "_FREE_SEARCH_URLS"}
    funzioni_che_usano_i_motori: set[str] = set()
    for nodo in ast.walk(albero):
        if isinstance(nodo, ast.FunctionDef):
            nomi = {n.id for n in ast.walk(nodo) if isinstance(n, ast.Name)}
            if nomi & costanti:
                funzioni_che_usano_i_motori.add(nodo.name)
                chiamate = {c.func.id for c in ast.walk(nodo)
                            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
                assert "_interroga_motore" in chiamate, f"{nodo.name} usa un motore senza _interroga_motore"
                assert "fetch" not in chiamate, f"{nodo.name} chiama il motore direttamente"
    assert funzioni_che_usano_i_motori == {"search_recognized_official_web", "search_free_public_web"}
    with pytest.raises(ValueError):
        official_web._interroga_motore(lambda *a, **k: None, "https://html.duckduckgo.com/html/", "q",
                                       "Mario Rossi decreto ingiuntivo")  # type: ignore[arg-type]
