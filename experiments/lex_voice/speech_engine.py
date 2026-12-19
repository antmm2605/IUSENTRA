"""Local speech engines only. No HTTP service or case repositories."""
import io
import os
import pathlib
import wave


def _env_float(name, low, high):
    """Optional voice setting: unset or invalid keeps the voice model default."""
    try:
        value = float(os.environ[name])
    except (KeyError, ValueError):
        return None
    return value if low <= value <= high else None


# Valori predefiniti del parlato: «length_scale» maggiore di 1 rallenta la voce.
LENGTH_SCALE = 1.10
SENTENCE_PAUSE_MS = 450


class Synthesis:
    def __init__(self, *, voice_path=None):
        from piper import PiperVoice
        from piper import SynthesisConfig
        tts = pathlib.Path(voice_path or os.environ["LEX_VOICE_TTS_ONNX"])
        if not tts.is_file():
            raise RuntimeError("Provision the local voice before startup.")
        self.tts = PiperVoice.load(tts.resolve())
        self.fixed = SynthesisConfig(noise_scale=0, noise_w_scale=0)
        # Ritmo scelto dall'avvocato all'ascolto il 19/12/2026 (campione «1-lenta-poco»): voce un poco più lenta del
        # modello (1,10) e 0,45 s di pausa fra una frase e la successiva, come in una telefonata.
        self.sentence_pause_ms = max(0, min(800, int(os.environ.get("LEX_VOICE_SENTENCE_PAUSE_MS", str(SENTENCE_PAUSE_MS)))))
        # Velocità regolabile da variabile; variabilità della voce: senza variabili restano i valori del modello.
        self.spoken = SynthesisConfig(length_scale=_env_float("LEX_VOICE_LENGTH_SCALE", 0.8, 1.4) or LENGTH_SCALE,
                                      noise_scale=_env_float("LEX_VOICE_NOISE_SCALE", 0.0, 1.0),
                                      noise_w_scale=_env_float("LEX_VOICE_NOISE_W", 0.0, 1.0))

    def synth(self, text, *, fixture=False):
        output = io.BytesIO()
        with wave.open(output, "wb") as file:
            if fixture or not self.sentence_pause_ms:
                self.tts.synthesize_wav(text, file, syn_config=self.fixed if fixture else None)
            else:
                first = True
                for chunk in self.tts.synthesize(text, syn_config=self.spoken):
                    if first:
                        file.setframerate(chunk.sample_rate)
                        file.setsampwidth(chunk.sample_width)
                        file.setnchannels(chunk.sample_channels)
                        first = False
                    else:
                        frames = chunk.sample_rate * self.sentence_pause_ms // 1000
                        file.writeframes(bytes(frames * chunk.sample_width * chunk.sample_channels))
                    file.writeframes(chunk.audio_int16_bytes)
                if first:
                    raise RuntimeError("No speech produced.")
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
                                                "ordinanza, dispositivo, termini perentori, note scritte, scadenze, "
                                                "articolo, comma, codice civile, codice di procedura civile, decreto "
                                                "legislativo, Cassazione, Sezioni Unite, CTU, fumus boni iuris, "
                                                "periculum in mora, inaudita altera parte, ne bis in idem, de cuius"))
        parts = [p for p in parts if p.text.strip()]
        return (
            " ".join(p.text.strip() for p in parts).strip(),
            min((p.avg_logprob for p in parts), default=float("-inf")),
            max((p.no_speech_prob for p in parts), default=1.0),
        )
