"""Private, bounded audio-only Unix socket protocol; no Flask data or identity."""
from __future__ import annotations

import io
import os
from pathlib import Path
import signal
import socket
import socketserver
import struct
import threading
from threading import BoundedSemaphore, Event, Lock
import wave

STT, TTS = b"R", b"S"
_LIMITS = {STT: (1_800_000, 2048), TTS: (1700, 3_000_000)}
# Due code separate (19/12/2026): con il PC a carico 19 una sintesi ha risposto «Busy» dopo 6 s e la chiamata è
# passata alla voce di riserva del dispositivo, che l'avvocato sente diversa. La sintesi (Piper) ha la precedenza e
# una coda sua: aspetta solo altre sintesi, mai un riconoscimento, e più a lungo, perché una frase in ritardo è
# meglio di una voce che cambia. Il riconoscimento (whisper) ha la propria coda e, se gira sul processore, lascia
# passare le sintesi in attesa.
_ATTESA_TURNO = {STT: 6.0, TTS: 20.0}
_POSTI_IN_CODA = {STT: 3, TTS: 6}
_ATTESA_CLIENTE = {STT: 14.0, TTS: 32.0}
_PRECEDENZA_SINTESI_SECONDI = 3.0
_FRAME = struct.Struct("!cI")


class AudioWorkerError(RuntimeError):
    pass


def _read(stream, n):
    body = stream.read(n)
    if len(body) != n:
        raise AudioWorkerError("Incomplete audio worker frame")
    return body


class AudioClient:
    def __init__(self, path):
        self.path = os.fspath(path)

    def _invoke(self, op, data):
        max_input, max_output = _LIMITS[op]
        if not 0 < len(data) <= max_input:
            raise AudioWorkerError("Audio worker input outside the allowed size")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(_ATTESA_CLIENTE[op])
                conn.connect(self.path)
                conn.sendall(_FRAME.pack(op, len(data)) + data)
                with conn.makefile("rb") as stream:
                    status, size = _FRAME.unpack(_read(stream, _FRAME.size))
                    if status != b"O" or size > max_output:
                        raise AudioWorkerError("Audio processing unavailable")
                    return _read(stream, size)
        except OSError as exc:
            raise AudioWorkerError("Audio processing unavailable") from exc

    def transcribe(self, audio):
        return self._invoke(STT, audio).decode("utf-8")

    def synthesize(self, text):
        return self._invoke(TTS, text.encode("utf-8"))


def _validate_wave(raw):
    with wave.open(io.BytesIO(raw)) as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000):
            raise AudioWorkerError("Unsupported audio")
        count = audio.getnframes()
        if not 0 < count <= 400_000 or len(audio.readframes(count)) != 2 * count:
            raise AudioWorkerError("Unsupported audio length")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(8)  # solo per ricevere la richiesta: il lavoro ha i tempi delle code
        try:
            op, size = _FRAME.unpack(_read(self.rfile, _FRAME.size))
            if op not in _LIMITS or not 0 < size <= _LIMITS[op][0]:
                raise AudioWorkerError("Invalid request")
            data = _read(self.rfile, size)
            result = self.server.lavora(op, data)
            if len(result) > _LIMITS[op][1]:
                raise AudioWorkerError("Invalid response size")
        except Exception:
            # No exception, audio, transcript or utterance in logs or in response.
            status, result = b"E", b""
        else:
            status = b"O"
        try:
            self.wfile.write(_FRAME.pack(status, len(result)) + result)
        except OSError:
            pass


class AudioServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, path, speech):
        p = Path(path)
        # No unlink on start: never replace an active instance or arbitrary path.
        if not p.is_absolute() or p.parent.stat().st_uid != os.getuid() or p.parent.stat().st_mode & 0o077:
            raise AudioWorkerError("An owner-only private socket directory is required")
        self.speech = speech
        self.engines = {STT: Lock(), TTS: Lock()}
        self.code = {op: BoundedSemaphore(posti) for op, posti in _POSTI_IN_CODA.items()}
        self.sintesi_in_attesa = 0
        self._conteggio = Lock()
        self.sintesi_libera = Event()
        self.sintesi_libera.set()
        # Tetto dei collegamenti aperti: la somma delle due code più chi sta ancora mandando la richiesta.
        self.connections = BoundedSemaphore(sum(_POSTI_IN_CODA.values()) + 3)
        super().__init__(str(p), Handler)
        self.socket_path = p
        p.chmod(0o600)
        self.socket_inode = p.lstat().st_ino

    def _sintesi(self, variazione):
        with self._conteggio:
            self.sintesi_in_attesa += variazione
            if self.sintesi_in_attesa:
                self.sintesi_libera.clear()
            else:
                self.sintesi_libera.set()

    def lavora(self, op, data):
        """Un lavoro alla volta per motore, ciascuno con la propria coda: la sintesi non aspetta il riconoscimento."""
        if not self.code[op].acquire(blocking=False):
            raise AudioWorkerError("Busy")  # coda di questo motore piena: l'altra coda non c'entra
        try:
            if op == TTS:
                self._sintesi(+1)
            elif getattr(self.speech, "stt_device", "cpu") == "cpu":
                # Riconoscimento sul processore: prima passano le sintesi in attesa (per pochi secondi al massimo).
                self.sintesi_libera.wait(_PRECEDENZA_SINTESI_SECONDI)
            try:
                lock = self.engines[op]
                if not lock.acquire(timeout=_ATTESA_TURNO[op]):
                    raise AudioWorkerError("Busy")
                try:
                    if op == STT:
                        _validate_wave(data)
                        return self.speech.transcribe(data).strip().encode("utf-8")
                    return self.speech.synth(data.decode("utf-8"))
                finally:
                    lock.release()
            finally:
                if op == TTS:
                    self._sintesi(-1)
        finally:
            self.code[op].release()

    def process_request(self, request, address):
        if not self.connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.connections.release()

    def handle_error(self, request, address):
        pass

    def server_close(self):
        super().server_close()
        path = getattr(self, "socket_path", None)
        if path is not None:
            try:
                if path.lstat().st_ino == self.socket_inode:
                    path.unlink()
            except FileNotFoundError:
                pass


def arresto_ordinato(daemon) -> None:
    """SIGTERM («docker stop»): il servizio smette di accettare richieste ed esce dal ``with``, che toglie il proprio
    collegamento. Prima il processo moriva lasciandolo e il servizio nuovo non partiva («Address already in use»)."""
    def ferma(*_):
        threading.Thread(target=daemon.shutdown, daemon=True).start()  # shutdown non può girare nel thread che serve

    signal.signal(signal.SIGTERM, ferma)


if __name__ == "__main__":
    from speech_engine import Speech

    with AudioServer(os.environ["LEX_VOICE_AUDIO_SOCKET"], Speech()) as daemon:
        arresto_ordinato(daemon)
        daemon.serve_forever()
