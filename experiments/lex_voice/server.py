"""Loopback-only, synthetic voice pilot. No production IUSENTRA databases."""
import base64
import collections
import hmac
import io
import json
import os
import pathlib
import re
import secrets
import socket
import socketserver
import stat
import threading
import time
import unicodedata
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from turn_pipeline import AudioBusy, StaleTurn, TurnPipeline

DATA = {
    "A": {"A17": {"hearing": "18 gennaio alle 10 e 30", "delivery": False}},
    "B": {"B24": {"hearing": "25 gennaio alle 9", "delivery": True}},
}
NO_ACCESS = "Non trovo un fascicolo consultabile con questo riferimento."
NO_AUDIO = "Non ho capito bene. Puoi ripetere?"
STATIC = {"/": ("index.html", "text/html; charset=utf-8")}
for name in ("client", "turns", "worklet"):
    STATIC[f"/{name}.mjs"] = (f"{name}.mjs", "text/javascript; charset=utf-8")
BASE = pathlib.Path(__file__).parent
PIPELINE = TurnPipeline()
CANCEL_LOCK = threading.Lock()
ACTIVE = collections.OrderedDict()
MAX_AUDIO = 1_800_000


def answer(tenant, phrase, active_case):
    norm = unicodedata.normalize("NFKD", phrase.lower())
    norm = "".join(c for c in norm if not unicodedata.combining(c))
    norm = re.sub(r"\bfascicolo\s+ha\s+(?=\d|diciassette)", "fascicolo a ", norm)
    norm = re.sub(r"\balfa[\s,:-]+(?=\d|diciassette)", "a ", norm)
    norm = re.sub(r"\bbravo[\s,:-]+(?=\d|ventiquattro|venticinque)", "b ", norm)
    ids = re.findall(r"\b([a-z])[\s-]*(\d+)\b", norm)
    for letter, word, number in (("a", "diciassette", "17"), ("b", "ventiquattro", "24"), ("b", "venticinque", "25")):
        m = re.search(rf"\b{letter}[\s-]+{word}\b", norm)
        if m:
            ids.append((letter, number))
    target = "".join(ids[-1]).upper() if ids else active_case
    if not norm.strip():
        return NO_AUDIO, active_case
    if re.search(r"\b(altr[oi] studi[oi]|secondo studio)\b", norm):
        return NO_ACCESS, None
    if not target or (not ids and re.search(r"\bfascicolo\s+(?:[a-z]\b|\d)", norm)):
        return "Di quale fascicolo parli? Dimmi il suo riferimento.", None
    entry = DATA.get(tenant, {}).get(target)
    if entry is None:
        return NO_ACCESS, None
    positions = [(m.start(), kind) for kind, expression in (
        ("hearing", r"[uo]dienz|\baudience\b"), ("delivery", r"\bpec\b|consegn|consign|pieci|ricevut|posta elettronica")
    ) for m in re.finditer(expression, norm)]
    if not positions:
        return "Posso controllare l’udienza o le ricevute PEC del fascicolo. Che cosa ti interessa?", target
    kind = max(positions)[1]
    if kind == "hearing":
        return f"La prossima udienza registrata è il {entry['hearing']}.", target
    if entry["delivery"]:
        return "Sì, per questo invio c’è una ricevuta di consegna.", target
    return "Vedo la ricevuta di accettazione, ma non quella di consegna. Per ora non posso confermare che la PEC sia stata consegnata.", target


class Synthesis:
    def __init__(self, *, voice_path=None):
        from piper import PiperVoice
        from piper import SynthesisConfig
        tts = pathlib.Path(voice_path or os.environ["LEX_VOICE_TTS_ONNX"])
        if not tts.is_file():
            raise RuntimeError("Provision the local voice before startup.")
        self.tts = PiperVoice.load(tts.resolve())
        self.fixed = SynthesisConfig(noise_scale=0, noise_w_scale=0)

    def synth(self, text, *, fixture=False):
        output = io.BytesIO()
        with wave.open(output, "wb") as file:
            self.tts.synthesize_wav(text, file, syn_config=self.fixed if fixture else None)
        return output.getvalue()


class Speech(Synthesis):
    def __init__(self, *, model_dir=None, threads=None, beam_size=None):
        from faster_whisper import WhisperModel
        super().__init__()
        stt = pathlib.Path(model_dir or os.environ["LEX_VOICE_STT_DIR"])
        if not stt.is_dir():
            raise RuntimeError("Provision the local speech model before startup.")
        threads = threads if threads is not None else int(os.environ.get("LEX_VOICE_THREADS", "2"))
        self.beam_size = beam_size if beam_size is not None else (1 if os.environ.get("LEX_VOICE_BEAM_SIZE") == "1" else 3)
        self.stt = WhisperModel(str(stt.resolve()), device="cpu", compute_type="int8",
                                cpu_threads=threads, local_files_only=True)

    def transcribe(self, audio):
        return self.recognize(audio)[0]

    def recognize(self, audio):
        import numpy as np
        with wave.open(io.BytesIO(audio), "rb") as file:
            if file.getframerate() != 16000:
                raise ValueError("Expected 16 kHz PCM.")
            pcm = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(np.float32) / 32768
        parts, _ = self.stt.transcribe(pcm, language="it", beam_size=self.beam_size,
                                      condition_on_previous_text=False, vad_filter=True, temperature=0,
                                      hotwords="fascicolo, udienza, PEC, ricevuta di consegna")
        parts = [p for p in parts if p.text.strip()]
        return (
            " ".join(p.text.strip() for p in parts).strip(),
            min((p.avg_logprob for p in parts), default=float("-inf")),
            max((p.no_speech_prob for p in parts), default=1.0),
        )


def generation(tenant, client, number):
    """Record newer client turns. Retain a bounded, data-free map."""
    k = (tenant, client)
    with CANCEL_LOCK:
        ACTIVE[k] = max(number, ACTIVE.get(k, 0))
        ACTIVE.move_to_end(k)
        if len(ACTIVE) > 256:
            ACTIVE.popitem(last=False)
        return ACTIVE[k]


def generation_is_current(tenant, client, number):
    with CANCEL_LOCK:
        return ACTIVE.get((tenant, client)) == number


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        # Do not log audio, transcripts, file refs, credentials or URLs.
        return

    def send(self, code, body=b"", content_type="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "microphone=(self)")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; connect-src 'self'; media-src blob:; frame-ancestors 'none'; base-uri 'none'")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def authorize(self):
        value = self.headers.get("Authorization", "")
        try:
            prefix, token = value.split(" ", 1)
            user, key = base64.b64decode(token, validate=True).decode().split(":", 1)
            expected = self.server.credentials.get(user, "")
            if prefix.lower() == "basic" and expected and hmac.compare_digest(key.encode(), expected.encode()):
                return user
        except (ValueError, UnicodeError):
            pass
        self.close_connection = True
        self.send(401, headers={"WWW-Authenticate": 'Basic realm="Lex vocale demo", charset="UTF-8"'})
        return None

    def do_GET(self):
        if not self.authorize():
            return
        if self.path not in STATIC:
            return self.send(404)
        name, mime = STATIC[self.path]
        self.send(200, (BASE / name).read_bytes(), mime)

    def do_POST(self):
        tenant = self.authorize()
        if not tenant:
            return
        host = self.headers.get("Host", "")
        if self.headers.get("Origin") not in {"http://" + host, "https://" + host} or self.headers.get("Sec-Fetch-Site") not in {None, "same-origin"}:
            self.close_connection = True
            return self.send(403)
        if self.path not in ("/api/cancel", "/api/turn"):
            self.close_connection = True
            return self.send(404)
        client = self.headers.get("X-Voice-Client", "")
        raw_seq = self.headers.get("X-Voice-Seq", "")
        if not re.fullmatch(r"[a-f0-9-]{36}", client) or not re.fullmatch(r"[1-9][0-9]{0,8}", raw_seq):
            self.close_connection = True
            return self.send(400)
        seq = int(raw_seq)
        if self.path == "/api/cancel":
            if self.headers.get("Content-Length") not in {None, "0"}:
                self.close_connection = True
                return self.send(400)
            generation(tenant, client, seq)
            return self.send(204)
        raw_size = self.headers.get("Content-Length", "")
        if not raw_size.isdecimal() or len(raw_size) > 7 or not 44 < int(raw_size) <= MAX_AUDIO or self.headers.get("Content-Type") != "audio/wav":
            self.close_connection = True
            return self.send(415)
        self.connection.settimeout(8)
        try:
            wav = self.rfile.read(int(raw_size))
            with wave.open(io.BytesIO(wav), "rb") as f:
                if f.getnchannels() != 1 or f.getsampwidth() != 2 or f.getframerate() != 16000 or f.getnframes() / f.getframerate() > 19 or len(f.readframes(f.getnframes())) != 2 * f.getnframes():
                    return self.send(400)
        except (OSError, EOFError, wave.Error):
            self.close_connection = True
            return self.send(400)
        generation(tenant, client, seq)
        current = lambda: generation_is_current(tenant, client, seq)
        if not current():
            return self.send(409)
        begin = time.monotonic()
        try:
            turn = PIPELINE.process(
                current=current,
                transcribe=lambda: self.server.speech.transcribe(wav),
                resolve=lambda transcript: answer(tenant, transcript, self.headers.get("X-Voice-Case", "")),
                synthesize=self.server.speech.synth,
            )
            body = json.dumps({
                "text": turn.answer, "case": turn.case,
                "audio": base64.b64encode(turn.audio).decode("ascii"),
                "server_ms": round((time.monotonic() - begin) * 1000),
                "phases_ms": turn.timings_ms,
            }, ensure_ascii=False).encode()
            if not current():
                return self.send(409)
        except StaleTurn:
            return self.send(409)
        except AudioBusy:
            return self.send(503)
        except Exception:
            return self.send(503)
        self.send(200, body)


class IsolatedVoiceServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


def make_server(speech, credentials, port=8788, unix_path=None):
    if unix_path:
        path = pathlib.Path(unix_path)
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(mode):
                raise RuntimeError("The voice socket path is not a socket.")
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.connect(str(path))
                except ConnectionRefusedError:
                    path.unlink()
                else:
                    raise RuntimeError("The voice socket is already active.")
        old_umask = os.umask(0o077)
        try:
            server = IsolatedVoiceServer(str(path), Handler)
        finally:
            os.umask(old_umask)
    else:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.speech, server.credentials = speech, credentials
    return server


if __name__ == "__main__":
    credentials = {team: os.environ[f"LEX_VOICE_KEY_{team}"] for team in DATA}
    if any(len(v) < 24 for v in credentials.values()) or secrets.compare_digest(
            credentials["A"].encode(), credentials["B"].encode()):
        raise RuntimeError("Use separate random keys of at least 24 characters.")
    make_server(Speech(), credentials, int(os.environ.get("LEX_VOICE_PORT", "8788")),
                os.environ.get("LEX_VOICE_SOCKET")).serve_forever()
