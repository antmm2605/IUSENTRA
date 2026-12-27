"""Authenticated private-network bridge to an existing loopback llama-server.
No prompt, response or credential is written to logs.
"""
import hmac
import ipaddress
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MAX_BODY = 2 * 1024 * 1024
MAX_RESPONSE = 16 * 1024 * 1024
LLAMA = "http://127.0.0.1:8090"
OLLAMA = "http://127.0.0.1:11434"
# Posti separati: una stesura lunga sul modello grande non toglie il posto alla voce, e viceversa.
SLOTS = {LLAMA: threading.BoundedSemaphore(2), OLLAMA: threading.BoundedSemaphore(2)}
# Le letture di stato (una al minuto dal server) non occupano posti e non aspettano la generazione.
STATUS_ROUTES = {("GET", "/api/version"), ("GET", "/api/ps")}
STATUS_TIMEOUT = 5
LLAMA_ROUTES = {("GET", "/v1/models"), ("POST", "/v1/chat/completions"), ("GET", "/props"),
                ("POST", "/apply-template"), ("POST", "/tokenize")}
# Voce e Lex AI del server sulla scheda grafica del PC (24/12/2026): solo lettura dello stato, chat e generazione,
# mai scaricare, creare, copiare o cancellare modelli.
OLLAMA_ROUTES = {("GET", "/api/version"), ("GET", "/api/ps"), ("POST", "/api/chat"), ("POST", "/api/generate")}
OLLAMA_MODELS = "gemma3:4b,iusentra-lex:9b"
# Il corpo verso Ollama si ricostruisce solo da questi campi: chiavi doppie o scritte diversamente («Model»)
# non possono far leggere a Ollama un modello diverso da quello controllato.
OLLAMA_FIELDS = {"model", "messages", "prompt", "system", "stream", "keep_alive", "options", "format", "think",
                 "logprobs", "top_logprobs"}
# Opzioni di generazione ammesse, con i loro limiti: niente generazioni infinite, contesti enormi o modello tolto
# dalla scheda grafica; il modello resta in memoria al più un'ora.
OLLAMA_OPTIONS = {"temperature": (0, 2), "top_p": (0, 1), "top_k": (0, 200), "repeat_penalty": (0, 3),
                  "num_predict": (1, 1024), "seed": (0, 2**31 - 1), "num_ctx": (1024, 8192)}
KEEP_ALIVE_MAX = 3600


def keep_alive_ok(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 0 <= value <= KEEP_ALIVE_MAX
    match = re.fullmatch(r"(\d{1,4})([sm])", value) if isinstance(value, str) else None
    return bool(match) and int(match[1]) * (60 if match[2] == "m" else 1) <= KEEP_ALIVE_MAX


def options_ok(options):
    if not isinstance(options, dict):
        return False
    return all(option_ok(key, value) for key, value in options.items())


def option_ok(key, value):
    if key == "stop":
        return isinstance(value, list) and len(value) <= 4 and all(isinstance(v, str) and len(v) <= 32 for v in value)
    if key not in OLLAMA_OPTIONS or isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return OLLAMA_OPTIONS[key][0] <= value <= OLLAMA_OPTIONS[key][1]


def unique_keys(pairs):
    """Oggetto JSON senza chiavi doppie, a ogni livello."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def ollama_body(raw, allowed_models):
    """Corpo ricostruito per Ollama, oppure None se la richiesta non è ammessa."""
    payload = json.loads(raw or b"", object_pairs_hook=unique_keys)
    if not isinstance(payload, dict) or not set(payload) <= OLLAMA_FIELDS:
        return None
    if payload.get("stream") is not False or not isinstance(payload.get("model"), str):
        return None
    if "options" in payload and not options_ok(payload["options"]):
        return None
    if "keep_alive" in payload and not keep_alive_ok(payload["keep_alive"]):
        return None
    if "think" in payload and not isinstance(payload["think"], bool):
        return None
    if "logprobs" in payload and not isinstance(payload["logprobs"], bool):
        return None
    if "top_logprobs" in payload and (type(payload["top_logprobs"]) is not int or not 0 <= payload["top_logprobs"] <= 20):
        return None
    if payload["model"] not in allowed_models:
        return False
    # Senza «num_predict» Ollama genererebbe senza limite fino al timeout: il tetto vale sempre.
    payload["options"] = {**payload.get("options", {}), "num_predict": payload.get("options", {}).get("num_predict", 1024)}
    return json.dumps(payload).encode()


def configuration():
    host = os.environ["LEX_BRIDGE_BIND"]
    address = ipaddress.ip_address(host)
    if address not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("Bind must be a Tailscale IPv4 address")
    allowed = {str(ipaddress.ip_address(value.strip())) for value in os.environ["LEX_BRIDGE_PEERS"].split(",")}
    secret = Path(os.environ["LEX_BRIDGE_KEY_FILE"]).read_text().strip()
    if len(secret) < 32:
        raise ValueError("Private API key is missing or too short")
    models = {m.strip() for m in os.environ.get("LEX_BRIDGE_OLLAMA_MODELS", OLLAMA_MODELS).split(",") if m.strip()}
    return host, allowed, secret, models


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def answer(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self):
        self.proxy()

    def do_POST(self):
        self.proxy()

    def proxy(self):
        if self.client_address[0] not in self.server.allowed:
            self.answer(403, b'{"error":"peer denied"}')
            return
        supplied = self.headers.get("Authorization", "")
        if not hmac.compare_digest(supplied, "Bearer " + self.server.secret):
            self.answer(401, b'{"error":"authentication required"}')
            return
        route = (self.command, self.path)
        if route not in LLAMA_ROUTES | OLLAMA_ROUTES:
            self.answer(404, b'{"error":"unsupported endpoint"}')
            return
        upstream_base = OLLAMA if route in OLLAMA_ROUTES else LLAMA
        if self.headers.get("Transfer-Encoding"):
            self.answer(400, b'{"error":"transfer encoding unsupported"}')
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = -1
        if size < 0 or size > MAX_BODY:
            self.answer(413, b'{"error":"invalid body size"}')
            return
        self.connection.settimeout(15)
        body = self.rfile.read(size) if size else None
        if self.command == "POST" and upstream_base == OLLAMA:
            try:
                rebuilt = ollama_body(body, self.server.ollama_models)
            except (ValueError, TypeError):
                rebuilt = None
            if rebuilt is None:
                self.answer(400, b'{"error":"non-streaming JSON object required"}')
                return
            if rebuilt is False:
                self.answer(403, b'{"error":"model not allowed"}')
                return
            body = rebuilt
        elif self.command == "POST":
            try:
                payload = json.loads(body or b"")
                if not isinstance(payload, dict) or payload.get("stream"):
                    raise ValueError()
            except (ValueError, TypeError):
                self.answer(400, b'{"error":"non-streaming JSON object required"}')
                return
        if route in STATUS_ROUTES:
            self.answer(*forward(upstream_base, self.command, self.path, body, STATUS_TIMEOUT))
            return
        slots = SLOTS[upstream_base]
        if not slots.acquire(blocking=False):
            self.answer(429, b'{"error":"local model busy"}')
            return
        try:
            result = forward(upstream_base, self.command, self.path, body, 600)
        finally:
            slots.release()  # il posto si libera prima di rispondere: la richiesta seguente lo trova libero
        self.answer(*result)


def forward(upstream_base, method, path, body, timeout):
    """Stato e corpo della risposta del modello locale, senza scrivere nulla nei log."""
    try:
        request = Request(upstream_base + path, data=body, headers={"Content-Type": "application/json"}, method=method)
        with urlopen(request, timeout=timeout) as upstream:
            result = upstream.read(MAX_RESPONSE + 1)
            if len(result) > MAX_RESPONSE:
                return 502, b'{"error":"response limit exceeded"}'
            return upstream.status, result
    except HTTPError:
        return 502, b'{"error":"local model rejected request"}'
    except (URLError, TimeoutError, OSError):
        return 503, b'{"error":"local model unavailable"}'


def main():
    host, allowed, secret, models = configuration()
    server = ThreadingHTTPServer((host, 8091), Handler)
    server.daemon_threads = True
    server.allowed, server.secret, server.ollama_models = allowed, secret, models
    server.serve_forever()


if __name__ == "__main__":
    main()
