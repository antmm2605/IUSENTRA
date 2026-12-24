"""La voce di Lex usa la scheda grafica del PC dello studio attraverso il ponte privato, e torna sul server se il
PC non risponde (24/12/2026)."""
import pytest
import requests

from web.services import lex_colloquio_naturale as naturale
from web.services import lex_pc_privato as pc

CHIAVE = "k" * 40


@pytest.fixture
def configurato(monkeypatch):
    monkeypatch.setenv("LLAMACPP_BASE_URL", "http://100.69.184.43:8091/v1")
    monkeypatch.setenv("LLAMACPP_API_KEY", CHIAVE)
    monkeypatch.delenv("PCT_LEX_PC_PRIVATO", raising=False)
    monkeypatch.setitem(pc._stato, "fino", 0.0)
    monkeypatch.setitem(pc._stato, "pronto", False)


@pytest.mark.parametrize("url, chiave", [
    ("http://8.8.8.8:8091/v1", CHIAVE),            # indirizzo pubblico: mai
    ("http://100.69.184.43:8091/v1", "corta"),     # chiave mancante o corta
    ("", CHIAVE),
])
def test_ponte_solo_su_indirizzo_tailscale_e_con_chiave(monkeypatch, url, chiave):
    monkeypatch.setenv("LLAMACPP_BASE_URL", url)
    monkeypatch.setenv("LLAMACPP_API_KEY", chiave)
    assert pc.ponte() is None


def test_ponte_spegnibile(configurato, monkeypatch):
    assert pc.ponte() == ("http://100.69.184.43:8091", {"Authorization": "Bearer " + CHIAVE})
    monkeypatch.setenv("PCT_LEX_PC_PRIVATO", "0")
    assert pc.ponte() is None


def test_pc_raggiungibile_controllato_una_volta_al_minuto(configurato, monkeypatch):
    controlli = []

    class R:
        status_code = 200

    monkeypatch.setattr(pc.requests, "get", lambda url, headers, timeout: controlli.append(url) or R())
    assert pc.disponibile() and pc.disponibile()
    assert controlli == ["http://100.69.184.43:8091/api/version"]


def test_pc_spento_si_usa_il_server(configurato, monkeypatch):
    def spento(*a, **k):
        raise requests.ConnectTimeout()

    monkeypatch.setattr(pc.requests, "get", spento)
    monkeypatch.setattr(naturale, "_indirizzo", lambda: "http://ollama:11434")
    assert naturale._destinazione() == ("http://ollama:11434", {}, False)


def test_errore_di_collegamento_al_pc_non_sospende_la_voce(configurato, monkeypatch):
    monkeypatch.setitem(pc._stato, "fino", 1e12)
    monkeypatch.setitem(pc._stato, "pronto", True)
    usati = []

    def post(url, headers, timeout, json):
        usati.append((url, headers.get("Authorization")))
        raise requests.ConnectTimeout()

    monkeypatch.setattr(naturale.requests, "post", post)
    assert naturale._chiama([], massimo=10, attesa=4) is None          # niente _Lento: il PC è spento, non lento
    assert usati == [("http://100.69.184.43:8091/api/chat", "Bearer " + CHIAVE)]
    assert pc._stato["pronto"] is False


def test_sul_server_non_si_carica_il_modello_della_voce(monkeypatch):
    caricamenti = []
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "_destinazione", lambda: ("http://ollama:11434", {}, False))
    monkeypatch.setattr(naturale, "_caricato", lambda: False)
    monkeypatch.setattr(naturale, "_carica_in_sottofondo", lambda: caricamenti.append(1))
    monkeypatch.setattr(naturale, "_lento_fino", 0.0)
    monkeypatch.setattr(naturale, "_preparato_alle", 0.0)
    naturale.prepara()
    assert caricamenti == []
