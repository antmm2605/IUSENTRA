"""24/12/2026: a voce Lex usa un modello più piccolo e tenuto in memoria (sul server senza scheda video il 9B
superava i 60 secondi); la chat scritta resta sul modello principale."""
from __future__ import annotations

from flask import Flask, g

from lex.providers import ollama_provider


def _runtime():
    return {"chat_model": "iusentra-lex-v3:9b", "keep_alive": "10m", "api_base_url": "http://ollama:11434/api"}


def test_voce_con_modello_dichiarato_usa_il_modello_della_voce(monkeypatch):
    monkeypatch.setenv("PCT_LEX_VOCE_MODELLO", "gemma3:4b")
    monkeypatch.setenv("PCT_LEX_VOCE_KEEP_ALIVE", "30m")
    monkeypatch.setattr(ollama_provider, "_resolve_runtime", _runtime)
    with Flask(__name__).test_request_context():
        g.lex_voce = True
        runtime = ollama_provider._runtime_della_richiesta()
    assert runtime["chat_model"] == "gemma3:4b" and runtime["keep_alive"] == "30m"


def test_chat_scritta_resta_sul_modello_principale(monkeypatch):
    monkeypatch.setenv("PCT_LEX_VOCE_MODELLO", "gemma3:4b")
    monkeypatch.setattr(ollama_provider, "_resolve_runtime", _runtime)
    with Flask(__name__).test_request_context():
        runtime = ollama_provider._runtime_della_richiesta()
    assert runtime["chat_model"] == "iusentra-lex-v3:9b"


def test_voce_senza_modello_dichiarato_resta_sul_principale(monkeypatch):
    monkeypatch.delenv("PCT_LEX_VOCE_MODELLO", raising=False)
    monkeypatch.setattr(ollama_provider, "_resolve_runtime", _runtime)
    with Flask(__name__).test_request_context():
        g.lex_voce = True
        assert ollama_provider._runtime_della_richiesta()["chat_model"] == "iusentra-lex-v3:9b"
    assert ollama_provider._runtime_della_richiesta()["chat_model"] == "iusentra-lex-v3:9b"  # fuori da una richiesta
