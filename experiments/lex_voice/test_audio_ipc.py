import io
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock
import wave

from audio_ipc import AudioClient, AudioServer, AudioWorkerError, _validate_wave


def wav(*, rate=16000, frames=8000):
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, rate, frames, "NONE", "not compressed"))
        file.writeframes(b"\0\0" * frames)
    return out.getvalue()


class AudioIPCTests(unittest.TestCase):
    def test_wav_validation(self):
        _validate_wave(wav())
        with self.assertRaises(AudioWorkerError):
            _validate_wave(wav(rate=22050))
        with self.assertRaises(AudioWorkerError):
            _validate_wave(wav()[:-20])

    def test_worker_validation_and_audio_roundtrip(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except PermissionError:
            self.skipTest("Runner blocks local Unix sockets")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.sock"
            speech = Mock()
            speech.transcribe.return_value = "No, aspetti… è stata consegnata la PEC?"
            speech.synth.return_value = wav()
            with AudioServer(path, speech) as server:
                thread = Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    client = AudioClient(path)
                    for data in (wav(rate=22050), wav()[:-10]):
                        with self.assertRaises(AudioWorkerError):
                            client.transcribe(data)
                    speech.transcribe.assert_not_called()
                    transcript = client.transcribe(wav())
                    self.assertIn("consegnata la PEC", transcript)
                    self.assertEqual(client.synthesize("Non posso confermare."), wav())
                    speech.synth.assert_called_once_with("Non posso confermare.")
                    with self.assertRaises(AudioWorkerError):
                        client.synthesize("A" * 1701)
                    self.assertEqual(speech.synth.call_count, 1)
                finally:
                    server.shutdown()
                    thread.join(3)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
