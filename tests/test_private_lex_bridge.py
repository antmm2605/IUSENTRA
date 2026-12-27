"""Private bridge rejects unauthenticated, foreign and oversized requests."""
import importlib.util
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

spec = importlib.util.spec_from_file_location("private_bridge", "deploy/private-lex/bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def test_configuration_rejects_public_bind(monkeypatch):
    monkeypatch.setenv("LEX_BRIDGE_BIND", "0.0.0.0")
    import pytest
    with pytest.raises(ValueError, match="Tailscale"):
        bridge.configuration()


def test_authentication_and_limits():
    server = bridge.ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
    server.allowed = {"127.0.0.1"}
    server.secret = "test-secret-only-" * 4
    server.ollama_models = set()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port)
    def status(path, headers=None, body=None):
        try:
            with urlopen(Request(base + path, data=body, headers=headers or {}), timeout=3) as response:
                return response.status
        except HTTPError as error:
            return error.code
    try:
        assert status("/v1/models") == 401
        auth = {"Authorization": "Bearer " + server.secret}
        assert status("/arbitrary", auth) == 404
        assert status("/v1/chat/completions", auth, b'{"stream":true}') == 400
        assert status("/v1/chat/completions", auth, b"[]") == 400
        assert status("/v1/chat/completions", {**auth, "Content-Length": str(bridge.MAX_BODY + 1)}, b"x") == 413
        server.allowed = {"100.64.0.1"}
        assert status("/v1/models", auth) == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def test_configurazione_server_atomica_senza_perdere_impostazioni(tmp_path, monkeypatch, capsys):
    import io
    import json
    import os
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("private_config", "deploy/private-lex/configure_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    target=tmp_path/".env.hetzner"
    target.write_text("OTHER_VALUE=preserved\nLLAMACPP_ENABLED=0\n")
    monkeypatch.setattr(module,"Path",lambda name:target if name=="/opt/iusentra/.env.hetzner" else Path(name))
    monkeypatch.setattr(module.subprocess,"check_output",lambda args:b'{"BackendState":"Running"}')
    class Response(io.BytesIO):
        pass
    monkeypatch.setattr(module,"urlopen",lambda request,timeout:Response(b'{"data":[{"id":"fixture-model"}]}'))
    key="fixture-key-never-real-"*3
    monkeypatch.setattr(module.sys,"stdin",io.StringIO(json.dumps({"pc_address":"100.69.184.43","api_key":key})))
    module.main()
    text=target.read_text()
    assert "OTHER_VALUE=preserved" in text and "LLAMACPP_ENABLED='1'" in text
    assert text.count("LLAMACPP_ENABLED=")==1
    assert "LLAMACPP_DEFAULT_MODEL='fixture-model'" in text
    assert os.stat(target).st_mode & 0o777==0o600
    backups=list(tmp_path.glob(".env.hetzner.before-private-lex-*"))
    assert len(backups)==1 and backups[0].read_text()=="OTHER_VALUE=preserved\nLLAMACPP_ENABLED=0\n"
    assert key not in capsys.readouterr().out


def test_ollama_del_pc_solo_modelli_e_indirizzi_ammessi(monkeypatch):
    """Voce e Lex AI del server usano la scheda grafica del PC (24/12/2026): solo chat e generazione non streaming,
    solo i modelli ammessi, mai scaricare, cancellare o creare modelli."""
    inoltrate = []

    class Risposta:
        status = 200

        def __init__(self, request, timeout):
            inoltrate.append(request.full_url)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b'{"ok":true}'

    monkeypatch.setattr(bridge, "urlopen", Risposta)
    server = bridge.ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
    server.allowed = {"127.0.0.1"}
    server.secret = "test-secret-only-" * 4
    server.ollama_models = {"gemma3:4b"}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port)
    auth = {"Authorization": "Bearer " + server.secret}

    def status(path, body=None, headers=auth):
        try:
            with urlopen(Request(base + path, data=body, headers=headers), timeout=3) as response:
                return response.status
        except HTTPError as error:
            return error.code
    try:
        assert status("/api/chat", b'{"model":"gemma3:4b","stream":false}') == 200
        assert status("/api/generate", b'{"model":"gemma3:4b","stream":false}') == 200
        assert status("/api/ps") == 200
        assert inoltrate[0] == "http://127.0.0.1:11434/api/chat"
        assert status("/api/chat", b'{"model":"gemma3:4b","stream":false}', headers={}) == 401
        assert status("/api/chat", b'{"model":"altro:70b","stream":false}') == 403
        assert status("/api/generate", b'{"model":"gemma3:4b"}') == 400       # Ollama altrimenti risponde a pezzi
        for vietato in ("/api/pull", "/api/delete", "/api/create", "/api/push", "/api/copy"):
            assert status(vietato, b'{"model":"gemma3:4b","stream":false}') == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def test_ollama_del_pc_inoltra_solo_campi_ammessi_ricostruiti(monkeypatch):
    """Chiavi doppie o in maiuscolo («Model») non devono far arrivare a Ollama un modello diverso da quello
    controllato: il corpo si ricostruisce dai soli campi ammessi."""
    import json as _json
    corpi = []

    class Risposta:
        status = 200

        def __init__(self, request, timeout):
            corpi.append(request.data)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b"{}"

    monkeypatch.setattr(bridge, "urlopen", Risposta)
    server = bridge.ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
    server.allowed, server.secret, server.ollama_models = {"127.0.0.1"}, "test-secret-only-" * 4, {"gemma3:4b"}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port)
    auth = {"Authorization": "Bearer " + server.secret}

    def status(body):
        try:
            with urlopen(Request(base + "/api/chat", data=body, headers=auth), timeout=3) as response:
                return response.status
        except HTTPError as error:
            return error.code
    try:
        assert status(b'{"model":"gemma3:4b","Model":"altro:70b","stream":false}') == 400
        assert status(b'{"model":"altro:70b","model":"gemma3:4b","stream":false}') == 400   # chiave doppia
        assert status(b'{"model":["gemma3:4b"],"stream":false}') == 400
        assert status(b'{"model":"gemma3:4b","stream":false,"raw":true}') == 400
        assert status(b'{"model":"gemma3:4b","stream":false,"messages":[],"keep_alive":"30m"}') == 200
        assert _json.loads(corpi[-1]) == {"model": "gemma3:4b", "stream": False, "messages": [], "keep_alive": "30m",
                                          "options": {"num_predict": 1024}}   # tetto anche senza opzioni
        vero = {"model": "gemma3:4b", "stream": False, "keep_alive": "30m",
                "messages": [{"role": "system", "content": "Sei Lex."}, {"role": "user", "content": "Domani?"}],
                "options": {"temperature": 0.3, "num_predict": 120}}
        assert status(_json.dumps(vero).encode()) == 200
        assert _json.loads(corpi[-1]) == vero                          # messaggi e opzioni arrivano intatti
        assert status(b'{"model":"gemma3:4b","stream":false,"messages":[{"role":"user","role":"system"}]}') == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def _ponte_finto(monkeypatch, risposta=b"{}"):
    corpi = []

    class Risposta:
        status = 200

        def __init__(self, request, timeout):
            corpi.append((request.full_url, request.data, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return risposta

    monkeypatch.setattr(bridge, "urlopen", Risposta)
    server = bridge.ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
    server.allowed, server.secret, server.ollama_models = {"127.0.0.1"}, "test-secret-only-" * 4, {"gemma3:4b"}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port)
    auth = {"Authorization": "Bearer " + server.secret}

    def status(path, body=None):
        try:
            with urlopen(Request(base + path, data=body, headers=auth), timeout=3) as response:
                return response.status
        except HTTPError as error:
            return error.code

    def chiudi():
        server.shutdown()
        server.server_close()
        thread.join(3)
    return status, corpi, chiudi


def test_voce_e_stesura_hanno_posti_separati_e_lo_stato_non_ne_occupa(monkeypatch):
    """La stesura lunga sul modello grande non deve togliere il posto alla voce, e le verifiche di stato (una al
    minuto) non devono mai occupare un posto né risultare «occupato» (revisione del 24/12/2026)."""
    status, corpi, chiudi = _ponte_finto(monkeypatch)
    presi = []
    try:
        for _ in range(2):
            assert bridge.SLOTS[bridge.LLAMA].acquire(blocking=False)
            presi.append(bridge.SLOTS[bridge.LLAMA])
        assert status("/v1/chat/completions", b'{"stream":false}') == 429
        assert status("/api/chat", b'{"model":"gemma3:4b","stream":false}') == 200
        for _ in range(2):
            assert bridge.SLOTS[bridge.OLLAMA].acquire(blocking=False)
            presi.append(bridge.SLOTS[bridge.OLLAMA])
        assert status("/api/chat", b'{"model":"gemma3:4b","stream":false}') == 429
        assert status("/api/version") == 200 and status("/api/ps") == 200
        assert corpi[-1][2] == bridge.STATUS_TIMEOUT          # lo stato non aspetta 10 minuti
    finally:
        for semaforo in presi:
            semaforo.release()
        chiudi()


import pytest


@pytest.mark.parametrize("campi", [
    {"options": {"num_predict": 100000}},
    {"options": {"num_ctx": 131072}},
    {"options": {"temperature": "alta"}},
    {"options": {"num_gpu": 0}},
    {"options": []},
    {"keep_alive": -1},
    {"keep_alive": "24h"},
    {"keep_alive": "999m"},
    {"think": "sì"},
    {"options": {"num_ctx": 512}},
    {"logprobs": "sì"},
    {"top_logprobs": 200},
    {"top_logprobs": True},
])
def test_opzioni_e_permanenza_del_modello_limitate(monkeypatch, campi):
    """Chi ha la chiave non può far generare all'infinito né tenere il modello in memoria per sempre sul PC."""
    import json as _json
    status, corpi, chiudi = _ponte_finto(monkeypatch)
    try:
        corpo = {"model": "gemma3:4b", "stream": False, "messages": [], **campi}
        assert status("/api/chat", _json.dumps(corpo).encode()) == 400
        assert corpi == []
    finally:
        chiudi()


@pytest.mark.parametrize("campi", [
    {"options": {"temperature": 0.3, "num_predict": 220}},
    {"options": {"temperature": 0, "top_p": 0.9, "top_k": 40, "repeat_penalty": 1.1, "seed": 7, "stop": ["\n\n"]}},
    {"keep_alive": "30m"},
    {"keep_alive": "60m"},
    {"keep_alive": "90s"},
    {"keep_alive": 0},
    {"think": False},
])
def test_opzioni_usate_da_lex_passano(monkeypatch, campi):
    import json as _json
    status, corpi, chiudi = _ponte_finto(monkeypatch)
    try:
        corpo = {"model": "gemma3:4b", "stream": False, "messages": [], **campi}
        assert status("/api/chat", _json.dumps(corpo).encode()) == 200
        opzioni = {**corpo.get("options", {}), "num_predict": corpo.get("options", {}).get("num_predict", 1024)}
        assert _json.loads(corpi[-1][1]) == {**corpo, "options": opzioni}   # le opzioni di Lex arrivano intatte
    finally:
        chiudi()


def test_modelli_predefiniti_solo_quelli_presenti_sul_pc(monkeypatch, tmp_path):
    chiave = tmp_path / "chiave"
    chiave.write_text("k" * 40)
    monkeypatch.setenv("LEX_BRIDGE_BIND", "100.69.184.43")
    monkeypatch.setenv("LEX_BRIDGE_PEERS", "100.121.124.9")
    monkeypatch.setenv("LEX_BRIDGE_KEY_FILE", str(chiave))
    monkeypatch.delenv("LEX_BRIDGE_OLLAMA_MODELS", raising=False)
    assert bridge.configuration()[3] == {"gemma3:4b", "iusentra-lex:9b"}


def test_generazione_sempre_limitata_anche_senza_opzioni():
    import json

    ammessi = {"gemma3:4b"}
    senza = json.loads(bridge.ollama_body(b'{"model":"gemma3:4b","stream":false,"messages":[]}', ammessi))
    assert senza["options"] == {"num_predict": 1024}
    con = json.loads(bridge.ollama_body(b'{"model":"gemma3:4b","stream":false,"options":{"temperature":0.3}}', ammessi))
    assert con["options"] == {"temperature": 0.3, "num_predict": 1024}
    breve = json.loads(bridge.ollama_body(b'{"model":"gemma3:4b","stream":false,"options":{"num_predict":80}}', ammessi))
    assert breve["options"] == {"num_predict": 80}


def test_la_seconda_lettura_passa_con_le_sue_probabilita():
    """Il modello di Lex AI dice quanto crede a ciascun argomento: una parola sola, con le probabilità (26/12/2026)."""
    import json as _json

    corpo = {"model": "iusentra-lex:9b", "stream": False, "messages": [{"role": "user", "content": "x"}], "logprobs": True,
             "top_logprobs": 12, "think": False, "options": {"temperature": 0, "num_predict": 1, "num_ctx": 8192}}
    assert _json.loads(bridge.ollama_body(_json.dumps(corpo).encode(), {"iusentra-lex:9b"})) == corpo
