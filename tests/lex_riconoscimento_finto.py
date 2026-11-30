"""Server llama.cpp finto e aiuti comuni ai test del riconoscimento dello strumento (classificatore, varianti).
"""
from __future__ import annotations

import json
import math
import threading
import time

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lex.harness import classificatore
from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import scegli, scegli_scelta

OPPOSIZIONE = "Ho ricevuto un decreto ingiuntivo notificato ieri per 12.000 euro, voglio oppormi: cosa devo fare?"
CAPARRA = ("Abbiamo versato 20.000 euro di caparra confirmatoria per una casa e il venditore non si presenta al rogito: "
           "cosa possiamo fare?")


def risposta_finta(contenuto: str, prob: float = 0.99, alternative: list[tuple[str, float]] | None = None) -> dict:
    """Risposta in stile llama.cpp: il valore della regola diviso in due token, il primo con le alternative."""
    i = contenuto.index('"regola": "') + len('"regola": "') if '"regola": "' in contenuto else -1
    token = []
    if i > 0:
        fine = contenuto.find('"', i)
        meta = i + max(1, (fine - i) // 2)
        lp = math.log(prob) / 2
        alt = [{"token": t, "logprob": math.log(p)} for t, p in (alternative or [])]
        token = [{"token": contenuto[:i], "logprob": 0.0},
                 {"token": contenuto[i:meta], "logprob": lp, "top_logprobs": [{"token": contenuto[i:meta], "logprob": lp}] + alt},
                 {"token": contenuto[meta:fine], "logprob": lp},
                 {"token": contenuto[fine:], "logprob": 0.0}]
    return {"choices": [{"message": {"content": contenuto}, "logprobs": {"content": token}}]}


class Finto(BaseHTTPRequestHandler):
    risposta: dict = {}
    attesa = 0.0
    richieste: list[dict] = []

    def do_POST(self):  # noqa: N802
        corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).richieste.append(corpo)
        time.sleep(type(self).attesa)
        dati = json.dumps(type(self).risposta).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dati)))
        self.end_headers()
        self.wfile.write(dati)

    def log_message(self, *a):
        pass


@pytest.fixture
def server(monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Finto)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    Finto.attesa, Finto.richieste = 0.0, []
    monkeypatch.setenv("LEX_CLASSIFICATORE_URL", f"http://127.0.0.1:{srv.server_address[1]}/v1")
    monkeypatch.setenv("LEX_CLASSIFICATORE_TIMEOUT", "1")
    classificatore.azzera()
    yield Finto
    srv.shutdown()
    srv.server_close()
    classificatore.azzera()


def solo_regole(testo: str):
    import os
    url = os.environ.pop("LEX_CLASSIFICATORE_URL", None)
    try:
        return scegli(comprendi(testo), leggi_fatti(testo))
    finally:
        if url:
            os.environ["LEX_CLASSIFICATORE_URL"] = url


def scelta(testo: str, variante: str):
    return scegli_scelta(comprendi(testo), leggi_fatti(testo), variante)




class EmbedFinto(BaseHTTPRequestHandler):
    """Ollama finto per /api/embed: restituisce sempre il vettore impostato."""
    vettore: list[float] = [1.0, 0.0, 0.0]

    def do_POST(self):  # noqa: N802
        corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        dati = json.dumps({"embeddings": [type(self).vettore for _ in corpo["input"]]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dati)))
        self.end_headers()
        self.wfile.write(dati)

    def log_message(self, *a):
        pass


@pytest.fixture
def embedding(monkeypatch, tmp_path):
    """Indice dei vicini con quattro esempi su tre assi e un Ollama finto; restituisce la classe per scegliere il vettore."""
    import numpy as np

    from lex.harness import vicini

    vettori = np.array([[1, 0, 0], [0.98, 0.2, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    vettori /= np.linalg.norm(vettori, axis=1, keepdims=True)
    np.save(tmp_path / "vettori.npy", vettori.astype(np.float16))
    (tmp_path / "etichette.json").write_text(json.dumps({
        "regole": ["caparra_confirmatoria", "caparra_confirmatoria", "recesso_contratto", None],
        "lati": {"caparra_confirmatoria": "attivo", "recesso_contratto": "attivo"}}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), EmbedFinto)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("LEX_VICINI_INDICE", str(tmp_path))
    monkeypatch.setenv("LEX_VICINI_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    vicini.azzera()
    yield EmbedFinto
    srv.shutdown()
    srv.server_close()
    vicini.azzera()
