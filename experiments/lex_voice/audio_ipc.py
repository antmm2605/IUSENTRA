"""Private, bounded audio-only Unix socket protocol; no Flask data or identity."""
from __future__ import annotations

import io
import os
from pathlib import Path
import socket
import socketserver
import struct
from threading import BoundedSemaphore, Lock
import wave

STT, TTS = b"R", b"S"
_LIMITS = {STT: (1_800_000, 2048), TTS: (1700, 3_000_000)}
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
                conn.settimeout(12)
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
        self.connection.settimeout(8)
        try:
            op, size = _FRAME.unpack(_read(self.rfile, _FRAME.size))
            if op not in _LIMITS or not 0 < size <= _LIMITS[op][0]:
                raise AudioWorkerError("Invalid request")
            data = _read(self.rfile, size)
            lock = self.server.engines[op]
            if not lock.acquire(timeout=6):
                raise AudioWorkerError("Busy")
            try:
                if op == STT:
                    _validate_wave(data)
                    result = self.server.speech.transcribe(data).strip().encode("utf-8")
                else:
                    result = self.server.speech.synth(data.decode("utf-8"))
            finally:
                lock.release()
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
        self.connections = BoundedSemaphore(6)
        super().__init__(str(p), Handler)
        self.socket_path = p
        p.chmod(0o600)
        self.socket_inode = p.lstat().st_ino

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


if __name__ == "__main__":
    from speech_engine import Speech

    with AudioServer(os.environ["LEX_VOICE_AUDIO_SOCKET"], Speech()) as daemon:
        daemon.serve_forever()
