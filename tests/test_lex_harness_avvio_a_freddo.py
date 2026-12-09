"""Avvio a freddo dei servizi del riconoscimento (lex/harness/attesa.py): server finti, lenti solo quando serve.

La prima chiamata ha un limite largo; dopo un ritardo si ritenta alla domanda successiva; la pausa scatta solo dopo tre
ritardi di fila o a server spento. A freddo Lex non deve tornare alle sole regole: con le sole regole l'impugnazione
della sentenza del giudice del lavoro diventava «impugnazione del licenziamento» (termine e atto sbagliati).
"""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from lex.harness import attesa, classificatore, vicini, wiki
from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import scegli_scelta
from lex.harness.normalizzazione import normalizza_richiesta

APPELLO_LAVORO = ("Devo impugnare la sentenza del giudice del lavoro che ha rigettato il ricorso sul licenziamento della "
                  "mia assistita.")


@pytest.fixture
def server():
    """Server finto per embedding (/api/embed) e classificatore (/chat/completions). stato["lente"]: quante delle prossime
    chiamate rispondono dopo stato["ritardo"] secondi; stato["chiamate"]: quante ne sono arrivate."""
    stato = {"lente": 0, "ritardo": 0.6, "chiamate": 0, "regola": "lav_appello"}

    class Gestore(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            stato["chiamate"] += 1
            if stato["lente"] > 0:
                stato["lente"] -= 1
                time.sleep(stato["ritardo"])
            if self.path.endswith("/api/embed"):
                risposta = {"embeddings": [[1.0, 0.0] for _ in corpo["input"]]}
            else:
                testo = json.dumps({"regola": stato["regola"], "lato": None, "confidenza": "alta"})
                risposta = {"choices": [{"message": {"content": testo}}]}
            dati = json.dumps(risposta).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(dati)))
                self.end_headers()
                self.wfile.write(dati)
            except OSError:
                pass                                     # il cliente ha già rinunciato

        def log_message(self, *_a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Gestore)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    stato["url"] = f"http://127.0.0.1:{s.server_address[1]}"
    yield stato
    s.shutdown()
    s.server_close()


@pytest.fixture(autouse=True)
def pulito(monkeypatch):
    for m in (classificatore, vicini, wiki):
        m.azzera()
    monkeypatch.setenv("LEX_WIKI_INDICE", "")
    monkeypatch.delenv("LEX_RICONOSCIMENTO", raising=False)
    yield
    for m in (classificatore, vicini, wiki):
        m.azzera()


def _classificatore(monkeypatch, server, corto="0.2", freddo="5"):
    monkeypatch.setenv("LEX_CLASSIFICATORE_URL", server["url"] + "/v1")
    monkeypatch.setenv("LEX_CLASSIFICATORE_TIMEOUT", corto)
    monkeypatch.setenv("LEX_SERVIZI_LIMITE_FREDDO", freddo)


def test_prima_chiamata_lenta_il_classificatore_risponde_lo_stesso(monkeypatch, server):
    _classificatore(monkeypatch, server)
    server["lente"] = 1                                 # lenta solo la prima: 0,6 s contro un limite corto di 0,2 s
    esito = classificatore.classifica("Prima domanda dopo l'avvio del server.")
    assert esito is not None and esito.regola == "lav_appello"
    assert attesa.CLASSIFICATORE.caldo and not attesa.CLASSIFICATORE.in_pausa()
    # A servizio caldo vale il limite corto.
    assert attesa.CLASSIFICATORE.limite(0.2) == 0.2
    assert classificatore.classifica("Seconda domanda, a servizio caldo.").regola == "lav_appello"


def test_dopo_un_ritardo_si_ritenta_e_la_pausa_scatta_al_terzo_di_fila(monkeypatch, server):
    _classificatore(monkeypatch, server, freddo="0.2")  # anche il limite largo è corto: ogni chiamata lenta è un ritardo
    server["lente"] = 2
    assert classificatore.classifica("Domanda uno.") is None
    assert not attesa.CLASSIFICATORE.in_pausa() and attesa.CLASSIFICATORE.ritardi == 1
    assert classificatore.classifica("Domanda due.") is None and not attesa.CLASSIFICATORE.in_pausa()
    # Alla domanda successiva si ritenta davvero (nessuna pausa, nessun «no» rimasto in memoria): il server ora è pronto.
    assert classificatore.classifica("Domanda uno.").regola == "lav_appello" and server["chiamate"] == 3
    assert attesa.CLASSIFICATORE.ritardi == 0
    server["lente"] = 3
    for n in range(3):
        assert classificatore.classifica(f"Domanda lenta {n}.") is None
    assert attesa.CLASSIFICATORE.in_pausa()
    prima = server["chiamate"]
    assert classificatore.classifica("Domanda in pausa.") is None and server["chiamate"] == prima


def test_server_spento_pausa_subito(monkeypatch):
    with socket.socket() as s:                          # una porta libera su cui nessuno ascolta
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    monkeypatch.setenv("LEX_CLASSIFICATORE_URL", f"http://127.0.0.1:{porta}/v1")
    assert classificatore.classifica("Domanda a server spento.") is None
    assert attesa.CLASSIFICATORE.in_pausa()


def test_riconosce_il_ritardo_dal_server_spento():
    import urllib.error

    assert attesa.e_un_ritardo(TimeoutError()) and attesa.e_un_ritardo(urllib.error.URLError(TimeoutError("timed out")))
    assert not attesa.e_un_ritardo(urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")))
    assert not attesa.e_un_ritardo(ValueError("risposta non valida"))


def _indice(tmp_path, regola: str):
    np.save(tmp_path / "vettori.npy", np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (12, 1)))
    (tmp_path / "etichette.json").write_text(json.dumps({"regole": [regola] * 12, "lati": {regola: None}}), encoding="utf-8")
    return str(tmp_path)


def _scelta(testo: str, variante: str | None = None):
    return scegli_scelta(comprendi(testo), leggi_fatti(normalizza_richiesta(testo)), variante)


def test_embedding_lento_alla_prima_chiamata_lex_non_torna_alle_sole_regole(monkeypatch, server, tmp_path):
    monkeypatch.setenv("LEX_VICINI_INDICE", _indice(tmp_path, "lav_appello"))
    monkeypatch.setenv("LEX_VICINI_URL", server["url"])
    monkeypatch.setenv("LEX_VICINI_TIMEOUT", "0.2")
    monkeypatch.setenv("LEX_SERVIZI_LIMITE_FREDDO", "5")
    monkeypatch.delenv("LEX_CLASSIFICATORE_URL", raising=False)
    # Le sole regole sbagliano: è questo l'errore pericoloso che usciva a freddo.
    assert _scelta(APPELLO_LAVORO, "R").regola[0] == "impugnazione_licenziamento"
    server["lente"] = 1
    s = _scelta(APPELLO_LAVORO)
    assert s.fonte.startswith("vicini") and attesa.EMBEDDING.caldo
    assert s.regola is None or s.regola[0] in ("lav_appello", "appello_lavoro")
    assert "lav_appello" in s.precisazione or (s.regola and s.regola[0] in ("lav_appello", "appello_lavoro"))


def test_embedding_in_ritardo_una_volta_la_domanda_successiva_usa_di_nuovo_i_vicini(monkeypatch, server, tmp_path):
    monkeypatch.setenv("LEX_VICINI_INDICE", _indice(tmp_path, "lav_appello"))
    monkeypatch.setenv("LEX_VICINI_URL", server["url"])
    monkeypatch.setenv("LEX_VICINI_TIMEOUT", "0.2")
    monkeypatch.setenv("LEX_SERVIZI_LIMITE_FREDDO", "0.2")
    server["lente"] = 1
    assert vicini.riconosci("Prima domanda, in ritardo.") is None and not attesa.EMBEDDING.in_pausa()
    esito = vicini.riconosci("Seconda domanda.")
    assert esito is not None and esito.regola == "lav_appello"


@pytest.fixture
def gateway_occupato():
    """Gateway finto che risponde 503 («occupato», come il gateway Docker con i posti pieni) alle prime stato["occupate"]
    chiamate, poi l'embedding; registra l'intestazione di priorità ricevuta."""
    stato = {"occupate": 0, "chiamate": 0, "priorita": []}

    class Gestore(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            stato["chiamate"] += 1
            stato["priorita"].append(self.headers.get("X-Iusentra-Priorita"))
            if stato["occupate"] > 0:
                stato["occupate"] -= 1
                codice, risposta = 503, {"error": "Embedding locale occupato"}
            else:
                codice, risposta = 200, {"embeddings": [[1.0, 0.0] for _ in corpo["input"]]}
            dati = json.dumps(risposta).encode()
            self.send_response(codice)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(dati)))
            self.end_headers()
            self.wfile.write(dati)

        def log_message(self, *_a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Gestore)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    stato["url"] = f"http://127.0.0.1:{s.server_address[1]}"
    yield stato
    s.shutdown()
    s.server_close()


def test_gateway_occupato_si_ritenta_entro_il_limite_e_i_vicini_rispondono(monkeypatch, gateway_occupato, tmp_path):
    """09/12/2026: con i lotti della ricerca semantica il gateway rispondeva 503 e Lex tornava alle sole regole (e un 503
    metteva il servizio in pausa per un minuto). Ora si ritenta entro LEX_VICINI_TIMEOUT, con la priorità della chat."""
    monkeypatch.setenv("LEX_VICINI_INDICE", _indice(tmp_path, "lav_appello"))
    monkeypatch.setenv("LEX_VICINI_URL", gateway_occupato["url"])
    monkeypatch.setenv("LEX_VICINI_TIMEOUT", "3")
    gateway_occupato["occupate"] = 4
    esito = vicini.riconosci("Devo impugnare la sentenza del giudice del lavoro.")
    assert esito is not None and esito.regola == "lav_appello"
    assert gateway_occupato["chiamate"] == 5 and set(gateway_occupato["priorita"]) == {"chat"}
    assert not attesa.EMBEDDING.in_pausa()


def test_gateway_sempre_occupato_scade_come_ritardo_senza_pausa_e_lo_scrive_nel_log(monkeypatch, gateway_occupato, tmp_path,
                                                                                     caplog):
    monkeypatch.setenv("LEX_VICINI_INDICE", _indice(tmp_path, "lav_appello"))
    monkeypatch.setenv("LEX_VICINI_URL", gateway_occupato["url"])
    monkeypatch.setenv("LEX_VICINI_TIMEOUT", "0.5")
    monkeypatch.setenv("LEX_SERVIZI_LIMITE_FREDDO", "0.5")
    gateway_occupato["occupate"] = 10_000
    with caplog.at_level("WARNING", logger="lex.harness.vicini"):
        assert vicini.riconosci("Domanda con il gateway pieno.") is None
    assert not attesa.EMBEDDING.in_pausa()
    assert any("vicini più prossimi non disponibili dopo" in r.getMessage() and "LEX_VICINI_TIMEOUT" in r.getMessage()
               for r in caplog.records)


def test_limite_predefinito_dei_vicini_e_quello_misurato(monkeypatch):
    monkeypatch.delenv("LEX_VICINI_TIMEOUT", raising=False)
    assert vicini.limite_chat() == vicini.LIMITE_CHAT == 10.0
    monkeypatch.setenv("LEX_VICINI_TIMEOUT", "4")
    assert vicini.limite_chat() == 4.0
