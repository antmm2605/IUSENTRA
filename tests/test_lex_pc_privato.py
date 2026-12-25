"""La voce di Lex usa la scheda grafica del PC dello studio attraverso il ponte privato, solo per gli studi ammessi, e
torna sul server (o legge la frase dei dati) se il PC non risponde (24/12/2026)."""
from types import SimpleNamespace

import pytest
import requests
from flask import Flask, g

from web.services import lex_pc_privato as pc
from web.services import lex_voce_motore as motori

CHIAVE = "k" * 40


@pytest.fixture
def configurato(monkeypatch):
    monkeypatch.setenv("LLAMACPP_BASE_URL", "http://100.69.184.43:8091/v1")
    monkeypatch.setenv("LLAMACPP_API_KEY", CHIAVE)
    monkeypatch.setenv("PCT_LEX_PC_PRIVATO_STUDI", "studio-avvocato")
    monkeypatch.delenv("PCT_LEX_PC_PRIVATO", raising=False)
    monkeypatch.delenv("PCT_LEX_VOCE_SOLO_PC", raising=False)
    monkeypatch.setitem(pc._stato, "fino", 0.0)
    monkeypatch.setitem(pc._stato, "pronto", False)
    monkeypatch.setitem(pc._stato, "giro", 0)
    # Di norma la verifica gira in un thread; qui subito, per leggerne l'esito (la prova che non si aspetta è sotto).
    monkeypatch.setattr(pc, "_in_sottofondo", lambda funzione, *argomenti: funzione(*argomenti))
    app = Flask(__name__)
    with app.test_request_context():
        g.tenant = SimpleNamespace(slug="studio-avvocato")
        yield


class _R:
    def __init__(self, codice):
        self.status_code = codice


@pytest.mark.parametrize("url, chiave", [
    ("http://8.8.8.8:8091/v1", CHIAVE),            # indirizzo pubblico: mai
    ("http://100.69.184.43:8091/v1", "corta"),     # chiave mancante o corta
    ("", CHIAVE),
    ("http://[100.64", CHIAVE),                    # indirizzo malformato: nessun errore, si resta sul server
])
def test_ponte_solo_su_indirizzo_tailscale_e_con_chiave(configurato, monkeypatch, url, chiave):
    monkeypatch.setenv("LLAMACPP_BASE_URL", url)
    monkeypatch.setenv("LLAMACPP_API_KEY", chiave)
    assert pc.ponte() is None


def test_ponte_solo_per_gli_studi_ammessi(configurato, monkeypatch):
    assert pc.ponte() == ("http://100.69.184.43:8091", {"Authorization": "Bearer " + CHIAVE})
    g.tenant = SimpleNamespace(slug="altro-studio")
    assert pc.ponte() is None                       # i dati di un altro studio non vanno sul PC
    g.tenant = SimpleNamespace(slug="studio-avvocato ")
    assert pc.ponte() is None                       # studio quasi omonimo: non passa
    g.tenant = SimpleNamespace(slug="studio-avvocato")
    monkeypatch.delenv("PCT_LEX_PC_PRIVATO_STUDI")
    assert pc.ponte() is None                       # senza elenco nessuno studio passa dal PC


def test_ponte_spegnibile(configurato, monkeypatch):
    monkeypatch.setenv("PCT_LEX_PC_PRIVATO", "0")
    assert pc.ponte() is None


def test_fuori_da_una_richiesta_nessun_ponte(monkeypatch):
    monkeypatch.setenv("LLAMACPP_BASE_URL", "http://100.69.184.43:8091/v1")
    monkeypatch.setenv("LLAMACPP_API_KEY", CHIAVE)
    monkeypatch.setenv("PCT_LEX_PC_PRIVATO_STUDI", "studio-avvocato")
    assert pc.ponte() is None


def test_pc_raggiungibile_controllato_una_volta_al_minuto(configurato, monkeypatch):
    controlli = []
    monkeypatch.setattr(pc.requests, "get", lambda url, headers, timeout: controlli.append((url, timeout)) or _R(200))
    assert pc.disponibile() and pc.disponibile()
    assert controlli == [("http://100.69.184.43:8091/api/version", pc.ATTESA_VERIFICA)]


@pytest.mark.parametrize("codice, pronto", [(200, True), (429, True), (404, False), (401, False), (503, False)])
def test_ponte_occupato_non_vuol_dire_spento(configurato, monkeypatch, codice, pronto):
    monkeypatch.setattr(pc.requests, "get", lambda *a, **k: _R(codice))
    assert (pc.disponibile() is not None) is pronto


def test_pc_spento_si_usa_il_server_o_la_frase_dei_dati(configurato, monkeypatch):
    def spento(*a, **k):
        raise requests.ConnectTimeout()

    monkeypatch.setattr(pc.requests, "get", spento)
    monkeypatch.setattr(motori, "_indirizzo", lambda: "http://ollama:11434")
    assert motori._destinazione() == motori.Motore("http://ollama:11434", {}, None)
    monkeypatch.setenv("PCT_LEX_VOCE_SOLO_PC", "1")
    assert motori._destinazione() is None


def test_errore_di_collegamento_al_pc_non_sospende_la_voce(configurato, monkeypatch):
    monkeypatch.setitem(pc._stato, "fino", 1e12)
    monkeypatch.setitem(pc._stato, "pronto", True)
    usati = []

    def post(url, headers, timeout, json):
        usati.append((url, headers.get("Authorization")))
        raise requests.ConnectTimeout()

    monkeypatch.setattr(motori.requests, "post", post)
    motore = motori._destinazione()
    assert motore == motori.Motore("http://100.69.184.43:8091", {"Authorization": "Bearer " + CHIAVE}, True, True)
    assert motori.chiama([], massimo=10, attesa=4, motore=motore) is None   # niente _Lento: spento, non lento
    assert usati == [("http://100.69.184.43:8091/api/chat", "Bearer " + CHIAVE)]
    assert pc._stato["pronto"] is False


@pytest.fixture
def sottofondo(monkeypatch):
    """I lavori in sottofondo si registrano senza partire: si vede che la richiesta non li aspetta."""
    avviati = []
    monkeypatch.setattr(pc, "_in_sottofondo", lambda funzione, *argomenti: avviati.append((funzione, argomenti)))
    return avviati


def test_nella_richiesta_la_verifica_del_pc_non_si_aspetta(configurato, monkeypatch, sottofondo):
    monkeypatch.setattr(pc.requests, "get", lambda *a, **k: pytest.fail("verifica di rete dentro la richiesta"))
    assert pc.disponibile() is None                 # esito precedente: non ancora verificato
    assert len(sottofondo) == 1 and pc.disponibile() is None and len(sottofondo) == 1   # una sola al minuto
    monkeypatch.setattr(pc.requests, "get", lambda *a, **k: _R(200))
    funzione, argomenti = sottofondo[0]
    assert funzione(*argomenti) is True
    assert pc.disponibile() is not None


def test_errore_di_collegamento_durante_la_verifica_prevale(configurato, monkeypatch, sottofondo):
    pc.disponibile()
    funzione, argomenti = sottofondo[0]
    pc.segna_non_raggiungibile()                    # la voce ha appena trovato il PC spento
    monkeypatch.setattr(pc.requests, "get", lambda *a, **k: _R(200))
    assert funzione(*argomenti) is False and pc._stato["pronto"] is False
