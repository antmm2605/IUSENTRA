"""Local speech engines only. No HTTP service or case repositories."""
import io
import os
import pathlib
import wave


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
                                      hotwords=("fascicolo, udienza, PEC, ricevuta di consegna, RG, registro generale, "
                                                "relata di notifica, attestazione di conformità, decreto ingiuntivo, "
                                                "ordinanza, dispositivo, termini perentori, note scritte, scadenze"))
        parts = [p for p in parts if p.text.strip()]
        return (
            " ".join(p.text.strip() for p in parts).strip(),
            min((p.avg_logprob for p in parts), default=float("-inf")),
            max((p.no_speech_prob for p in parts), default=1.0),
        )
