"""Un solo contesto per chat, riscaldamento e stesura (LEX_NUM_CTX): Ollama ricarica il modello se num_ctx cambia.

Misura del 09/12/2026 sull'8080: il riscaldamento del widget caricava iusentra-lex:9b senza num_ctx (4096 token), la
bozza lo chiedeva a 16384 e lo ricaricava, la domanda successiva di nuovo."""
from __future__ import annotations

from pct import local_ai
from lex.harness import scrittura


class _Client(local_ai.OllamaHttpClient):
    def __init__(self):
        self.payloads = []

    def _request(self, method, path, payload=None, timeout=None):  # noqa: D401
        self.payloads.append((path, payload))
        return {"response": "ok", "message": {"content": "ok"}}


def test_riscaldamento_generazione_e_chat_usano_lex_num_ctx(monkeypatch):
    monkeypatch.setenv("LEX_NUM_CTX", "16384")
    c = _Client()
    c.warmup_model("iusentra-lex:9b")
    c.generate_completion("iusentra-lex:9b", "ciao")
    c.chat("iusentra-lex:9b", messages=[{"role": "user", "content": "ciao"}])
    c.generate_completion("iusentra-lex:9b", "ciao", options={"temperature": 0})
    assert [p["options"]["num_ctx"] for _, p in c.payloads] == [16384] * 4
    assert c.payloads[-1][1]["options"]["temperature"] == 0


def test_chi_indica_il_contesto_lo_conserva(monkeypatch):
    monkeypatch.setenv("LEX_NUM_CTX", "16384")
    c = _Client()
    c.generate_completion("m", "x", options={"num_ctx": 2048})
    assert c.payloads[0][1]["options"]["num_ctx"] == 2048


def test_scrittura_del_harness_usa_lex_num_ctx(monkeypatch):
    monkeypatch.setenv("LEX_NUM_CTX", "16384")
    assert scrittura._num_ctx() == 16384
