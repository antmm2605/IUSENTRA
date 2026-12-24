"""Authenticated private-network bridge to an existing loopback llama-server.
No prompt, response or credential is written to logs.
"""
import hmac
import ipaddress
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MAX_BODY = 2 * 1024 * 1024
MAX_RESPONSE = 16 * 1024 * 1024
SLOTS = threading.BoundedSemaphore(2)
LLAMA = "http://127.0.0.1:8090"
OLLAMA = "http://127.0.0.1:11434"
LLAMA_ROUTES = {("GET", "/v1/models"), ("POST", "/v1/chat/completions"), ("GET", "/props"),
                ("POST", "/apply-template"), ("POST", "/tokenize")}
# Voce e Lex AI del server sulla scheda grafica del PC (24/12/2026): solo lettura dello stato, chat e generazione,
# mai scaricare, creare, copiare o cancellare modelli.
OLLAMA_ROUTES = {("GET", "/api/version"), ("GET", "/api/ps"), ("POST", "/api/chat"), ("POST", "/api/generate")}
OLLAMA_MODELS = "gemma3:4b,iusentra-lex-v3:9b"
# Il corpo verso Ollama si ricostruisce solo da questi campi: chiavi doppie o scritte diversamente («Model»)
# non possono far leggere a Ollama un modello diverso da quello controllato.
OLLAMA_FIELDS = {"model", "messages", "prompt", "system", "stream", "keep_alive", "options", "format", "think"}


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
    if payload["model"] not in allowed_models:
        return False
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
        if not SLOTS.acquire(blocking=False):
            self.answer(429, b'{"error":"local model busy"}')
            return
        try:
            request = Request(upstream_base + self.path, data=body,
                              headers={"Content-Type": "application/json"}, method=self.command)
            with urlopen(request, timeout=600) as upstream:
                result = upstream.read(MAX_RESPONSE + 1)
                if len(result) > MAX_RESPONSE:
                    self.answer(502, b'{"error":"response limit exceeded"}')
                else:
                    self.answer(upstream.status, result)
        except HTTPError:
            self.answer(502, b'{"error":"local model rejected request"}')
        except (URLError, TimeoutError, OSError):
            self.answer(503, b'{"error":"local model unavailable"}')
        finally:
            SLOTS.release()


def main():
    host, allowed, secret, models = configuration()
    server = ThreadingHTTPServer((host, 8091), Handler)
    server.daemon_threads = True
    server.allowed, server.secret, server.ollama_models = allowed, secret, models
    server.serve_forever()


if __name__ == "__main__":
    main()
