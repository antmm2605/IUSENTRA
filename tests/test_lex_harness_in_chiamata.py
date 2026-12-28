"""27/12/2026, telefonata vera: otto secondi per «solve et repete» e oltre sessanta per una frase sentita male."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from flask import Flask, g

from lex.harness import decisione, giudice, http, in_chiamata, vicini


@pytest.fixture
def voce():
    with Flask(__name__).app_context():
        g.lex_voce = True
        yield g


@pytest.fixture
def senza_modelli(monkeypatch):
    """Ogni chiamata a un modello è un errore della prova: la risposta certa non ne ha bisogno."""
    def vietato(*_, **__):
        raise AssertionError("una risposta certa non chiama modelli")

    for modulo, nome in ((vicini, "embed"), (giudice, "pesi"), (giudice, "problema_da_avvocato"), (decisione, "decidi")):
        monkeypatch.setattr(modulo, nome, vietato)


@pytest.mark.parametrize("domanda,parole", [
    ("Che cosa vuol dire solve et repete?", "paga e poi chiedi"),
    ("Che cosa significa periculum in mora?", "periculum in mora"),
    ("Che cosa prevede il titolo terzo del libro, quarto del codice civile?", "Dei singoli contratti"),
])
def test_risposta_certa_prima_di_ogni_modello(senza_modelli, domanda, parole):
    from lex.orchestrator_http import _harness_http_payload

    inizio = time.monotonic()
    risposta = _harness_http_payload(domanda, attachments=None, data={})
    assert parole.lower() in risposta["answer"].lower()
    assert time.monotonic() - inizio < 3


def test_una_domanda_aperta_non_e_del_dizionario():
    assert http.payload_del_dizionario("Il mio datore di lavoro non mi paga lo stipendio") is None


def _letta(monkeypatch, regola, certezza):
    monkeypatch.setattr(decisione, "decidi", lambda _: None if regola is None else SimpleNamespace(regola=regola, certezza=certezza))


def test_frase_sentita_male_si_chiede_di_ripetere(voce, monkeypatch):
    _letta(monkeypatch, "per_residenza_domicilio", 0.23)
    esito = in_chiamata.payload_non_capita("E per i tuoi dimora che questo significa?")
    assert esito["answer"] == in_chiamata.NON_CAPITA and esito["lex_harness"]["rule"] == "non_capita"


@pytest.mark.parametrize("domanda,regola,certezza,fascicolo", [
    ("Riassumimi le novità della riforma Cartabia", "ar_motivi_aggiunti", 0.1, ""),   # lavoro per Lex AI
    ("E per i tuoi dimora che questo significa?", "per_residenza_domicilio", 0.8, ""),  # argomento riconosciuto
    ("E per i tuoi dimora che questo significa?", "_studio", 0.3, ""),                  # riguarda lo studio
    ("E per i tuoi dimora che questo significa?", "per_residenza_domicilio", 0.2, "F1"),  # si parla di una pratica
    ("E per i tuoi dimora che questo significa?", None, 0.0, ""),                       # nessuna lettura: decide Lex AI
])
def test_le_altre_domande_vanno_avanti(voce, monkeypatch, domanda, regola, certezza, fascicolo):
    _letta(monkeypatch, regola, certezza)
    assert in_chiamata.payload_non_capita(domanda, fascicolo=fascicolo) is None


def test_nella_chat_scritta_non_cambia_nulla(monkeypatch):
    _letta(monkeypatch, "per_residenza_domicilio", 0.1)
    assert in_chiamata.payload_non_capita("E per i tuoi dimora che questo significa?") is None
    assert in_chiamata.secondi_rimasti(120.0) == 120.0
    assert in_chiamata.significati(10.0) == 10.0


def test_il_modello_che_scrive_si_ferma_alla_scadenza_del_turno(voce, monkeypatch):
    monkeypatch.setenv("PCT_LEX_VOCE_SECONDI", "12")
    in_chiamata.scade()
    assert 9 < in_chiamata.secondi_rimasti(300.0) <= 11
    assert in_chiamata.secondi_rimasti(4.0) == 4.0
    voce.lex_voce_scade = time.monotonic() - 5
    assert in_chiamata.secondi_rimasti(300.0) == 1.0
    assert in_chiamata.significati(10.0) == in_chiamata.SECONDI_SIGNIFICATO


def test_limite_scritto_male_vale_quello_di_sempre(monkeypatch):
    monkeypatch.setenv("PCT_LEX_VOCE_SECONDI", "tanti")
    assert in_chiamata.limite() == in_chiamata.SECONDI


def test_la_chiamata_al_modello_porta_la_scadenza(voce, monkeypatch):
    from lex.providers import ollama_provider

    visti = []

    class Finto:
        def __init__(self, _indirizzo, timeout):
            visti.append(timeout)

        def chat(self, _modello, **_):
            return {"message": {"content": "ok"}}

    monkeypatch.setattr(ollama_provider, "OllamaHttpClient", Finto)
    voce.lex_voce_scade = time.monotonic() + 9
    ollama_provider._call_ollama({"messages": []}, "http://127.0.0.1:1/api", timeout=300)
    assert visti and 6 <= visti[0] <= 8


def test_il_modello_dei_significati_si_prepara_al_saluto(monkeypatch):
    from web.services import lex_voce_motore as motori

    lavori, letti = [], []
    monkeypatch.setattr(motori, "_preparato_alle", {})
    monkeypatch.setattr(motori, "_in_sottofondo", lambda funzione, base, *a: lavori.append(funzione))
    motori.prepara_significati()
    motori.prepara_significati()
    assert len(lavori) == 1  # una volta sola ogni trenta secondi
    monkeypatch.setattr(vicini, "embed", lambda testi, **_: letti.append(testi))
    lavori[0]()
    assert letti == [["pronto"]]

    def spento(*_, **__):
        raise OSError("servizio spento")

    monkeypatch.setattr(vicini, "embed", spento)
    lavori[0]()  # senza il servizio decidono le regole: nessun errore al telefono


def test_una_battuta_non_riconosciuta_e_una_frase_sentita_male(voce, monkeypatch):
    """«Quali udienze ho a gennaio?» sentito «Quali cosa immagina io?»: ventiquattro secondi di ricerca (27/12/2026)."""
    _letta(monkeypatch, "_conversazione", 0.67)
    assert in_chiamata.payload_non_capita("Quali cosa immagina io?")["answer"] == in_chiamata.NON_CAPITA


def test_a_voce_il_modello_lento_non_legge_dati_a_caso(voce):
    from lex.providers import ollama_provider as p

    richiesta = SimpleNamespace(query="Grazie, la sera dopo.", metadata={}, history=[])
    bozza = p._deterministic_runtime_fallback(richiesta, {}, [], "chat", {"model_error_kind": "timeout", "timeout_s": 300})
    assert bozza.text == in_chiamata.TROPPO_TEMPO and "300" not in bozza.text
