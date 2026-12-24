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
        assert _json.loads(corpi[-1]) == {"model": "gemma3:4b", "stream": False, "messages": [], "keep_alive": "30m"}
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
