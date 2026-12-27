"""Local speech engines only. No HTTP service or case repositories."""
import io
import logging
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


# Valori predefiniti del parlato: «length_scale» maggiore di 1 rallenta la voce. 24/12/2026, richiesta dell'avvocato
# («parla un poco più veloce di una persona, tarala come una persona reale»): misurati su quattro risposte tipiche di
# Lex, 1,10 dava 7,7 sillabe al secondo mentre parla; 1,25 ne dà 7,0, il passo di una persona calma al telefono, e
# 0,6 s fra le frasi lasciano il tempo di seguire date e nomi.
LENGTH_SCALE = 1.25
SENTENCE_PAUSE_MS = 600


# Lessico del riconoscimento (faster-whisper, «hotwords»): le parole dello studio e quelle giuridiche che il
# modello piccolo confonde con parole comuni più frequenti. Prova con audio vero del 19/12/2026: «richiedere al
# cliente le buste paga» veniva capito «al clientele buste paga».
LESSICO = (
    "cliente, la cliente, il cliente, al cliente, clienti, controparte, pratica, fascicolo, nota, appunto, "
    "buste paga, busta paga, contratto, parcella, preventivo, fattura, procura, ricorso, atto di citazione, "
    "comparsa, memoria, note scritte, udienza, rinvio, termini, termine perentorio, scadenza, deposito, notifica, "
    "PEC, ricevuta di consegna, RG, registro generale, relata di notifica, attestazione di conformità, "
    "decreto ingiuntivo, ordinanza, sentenza, dispositivo, giudice, cancelleria, tribunale, Corte d'appello, "
    "Cassazione, Sezioni Unite, CTU, articolo, comma, codice civile, codice di procedura civile, "
    "decreto legislativo, fumus boni iuris, periculum in mora, inaudita altera parte, ne bis in idem, de cuius, "
    # Agenda al telefono (prova a voce del 25/12/2026: «E lunedì ho tempo?» sentito «E l'one dio tempo»).
    "agenda, impegni, appuntamento, oggi, domani, dopodomani, lunedì, martedì, mercoledì, giovedì, venerdì, sabato, "
    "domenica, prossima settimana"
)
# Contesto del dettato («initial_prompt»): poche frasi nel registro in cui l'avvocato parla a Lex, perché il
# modello scelga la divisione delle parole giusta («al cliente le», non «al clientele»). Non è una risposta:
# con «condition_on_previous_text=False» vale solo come avvio di ogni frase dettata.
CONTESTO_DETTATO = (
    "Dettato dell'avvocato a Lex, in studio legale. Prendi nota: chiedere al cliente i documenti e le buste paga. "
    "Ricordami di sentire la cliente prima dell'udienza. Controlla la PEC, il fascicolo e i termini del ricorso. "
    "Lunedì ho tempo? Ci sono PEC nuove oggi?"
)
# Contesto del modello capace, sulla scheda video (27/12/2026): le sigle dello studio e le risposte di due parole. Su 40
# frasi corte e sigle gli errori scendono da 15 a 4 e sulle 85 registrazioni di prova restano gli stessi; il modello
# piccolo del server invece peggiora (dall'8,6% al 12,2% di parole sbagliate) e tiene il contesto di prima.
CONTESTO_SCHEDA = (
    "Dettato dell'avvocato a Lex, in studio legale. Chiedere al cliente i documenti e le buste paga. Ci sono PEC nuove "
    "oggi? Lunedì ho tempo? La prima. No, la seconda. Nessuna di queste. Sì, leggimi il resto. Il ricorso al TAR, la CTU, "
    "il TFR, l'INPS, l'IMU, l'ISEE, la NASpI, il GIP, la CEDU, il DURC, il RUNTS. Con cassa forense e IVA?"
)
# Regolazione senza ricostruire l'immagine: variabile vuota = spento, assente = valore qui sopra.
LESSICO = os.environ.get("LEX_VOICE_STT_LESSICO", LESSICO).strip()
CONTESTO_DETTATO = os.environ.get("LEX_VOICE_STT_CONTESTO", CONTESTO_DETTATO).strip()
CONTESTO_SCHEDA = os.environ.get("LEX_VOICE_STT_CONTESTO_SCHEDA", CONTESTO_SCHEDA).strip()


# Riconoscimento sulla scheda video (19/12/2026). «small» in int8_float16 occupa meno di 1 GB di memoria video: con
# Lex 9B (circa 6 GB) e l'embedding (0,7 GB) restano liberi oltre 4 GB su una scheda da 12 GB.
CALCOLO_SCHEDA_VIDEO = os.environ.get("LEX_VOICE_STT_COMPUTE", "int8_float16").strip() or "int8_float16"
_PROVA_SCHEDA_VIDEO = (
    "import sys, numpy as np\n"
    "from faster_whisper import WhisperModel\n"
    "m = WhisperModel(sys.argv[1], device='cuda', compute_type=sys.argv[2], local_files_only=True)\n"
    "list(m.transcribe(np.zeros(16000, dtype=np.float32), language='it', beam_size=1, vad_filter=False)[0])\n"
)


def dispositivo_riconoscimento(model_dir, *, prova=None):
    """«cuda» solo se la scheda video riconosce davvero un secondo di audio; altrimenti «cpu».

    ``LEX_VOICE_STT_DEVICE``: ``auto`` (predefinito), ``cuda`` o ``cpu``. La prova gira in un processo separato:
    se mancano le librerie CUDA (cuDNN, cuBLAS) ctranslate2 chiude il processo invece di sollevare un errore, e il
    servizio della voce non deve cadere per questo. Senza scheda video (server di produzione) non si prova nulla.
    """
    scelta = os.environ.get("LEX_VOICE_STT_DEVICE", "auto").strip().lower() or "auto"
    if scelta == "cpu":
        return "cpu"
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() < 1:
            return "cpu"
    except Exception:
        return "cpu"
    if prova is None:
        import subprocess
        import sys

        def prova():
            return subprocess.run([sys.executable, "-c", _PROVA_SCHEDA_VIDEO, str(model_dir), CALCOLO_SCHEDA_VIDEO],
                                  capture_output=True, timeout=120).returncode == 0
    try:
        return "cuda" if prova() else "cpu"
    except Exception:
        return "cpu"


def _modello_per_scheda(cartella_piccola):
    """Cartella del modello usato sulla scheda video: ``LEX_VOICE_STT_DIR_SCHEDA`` se c'è, altrimenti quello piccolo.

    Misura del 26/12/2026 (80 registrazioni di frasi nuove, metà con rumore): «small» sbaglia l'8,7% delle parole,
    «large-v3-turbo» il 4,2%, con lo stesso tempo sulla scheda (0,3 s). Sul processore il modello grande sarebbe troppo
    lento: lì, e se la scheda si guasta a metà chiamata, resta il piccolo.
    """
    scelta = os.environ.get("LEX_VOICE_STT_DIR_SCHEDA", "").strip()
    return str(pathlib.Path(scelta).resolve()) if scelta and pathlib.Path(scelta).is_dir() else cartella_piccola


def _processori():
    """Quanti processori può usare davvero questo contenitore, non quanti ne ha la macchina."""
    try:
        quota, periodo = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().split()
        return max(1, int(int(quota) / int(periodo))) if quota != "max" else (os.cpu_count() or 2)
    except (OSError, ValueError):
        return os.cpu_count() or 2


# Oltre sei processori la sintesi non guadagna più nulla (misura del 27/12/2026).
THREAD_SINTESI = 6


def _sessione_della_voce(voce, modello):
    """La voce lavora sui processori del contenitore, senza attese attive.

    Piper apre un lavoro per ogni processore della macchina: 24 lavori in un contenitore da 8 processori venivano
    fermati di continuo dal sistema. La stessa frase richiedeva da 1,3 a 2,4 secondi; così ne richiede 0,35."""
    try:
        import onnxruntime

        opzioni = onnxruntime.SessionOptions()
        opzioni.intra_op_num_threads = min(THREAD_SINTESI, _processori())
        opzioni.add_session_config_entry("session.intra_op.allow_spinning", "0")
        voce.session = onnxruntime.InferenceSession(str(modello), sess_options=opzioni, providers=["CPUExecutionProvider"])
    except Exception:  # la voce resta quella di prima, solo più lenta
        logging.getLogger(__name__).warning("Sintesi con le impostazioni predefinite", exc_info=True)
    return voce


def _thread_sul_processore(richiesti):
    """Sul processore il riconoscimento lascia due processori alla sintesi (Piper), che ha la precedenza."""
    disponibili = _processori()
    return max(1, min(int(richiesti), disponibili - 2 if disponibili > 3 else disponibili))


class Synthesis:
    def __init__(self, *, voice_path=None):
        from piper import PiperVoice
        from piper import SynthesisConfig
        tts = pathlib.Path(voice_path or os.environ["LEX_VOICE_TTS_ONNX"])
        if not tts.is_file():
            raise RuntimeError("Provision the local voice before startup.")
        self.tts = _sessione_della_voce(PiperVoice.load(tts.resolve()), tts.resolve())
        self.fixed = SynthesisConfig(noise_scale=0, noise_w_scale=0)
        # Ritmo: 19/12/2026 voce un poco più lenta del modello (1,10, scelta all'ascolto); 24/12/2026 passo di una
        # persona calma al telefono (LENGTH_SCALE 1,25) e 0,6 s di pausa fra una frase e la successiva.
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
    stt_device = "cpu"
    _dir_scheda = _stt_dir = ""

    def __init__(self, *, model_dir=None, threads=None, beam_size=None):
        from faster_whisper import WhisperModel
        super().__init__()
        stt = pathlib.Path(model_dir or os.environ["LEX_VOICE_STT_DIR"])
        if not stt.is_dir():
            raise RuntimeError("Provision the local speech model before startup.")
        threads = threads if threads is not None else int(os.environ.get("LEX_VOICE_THREADS", "2"))
        self.beam_size = beam_size if beam_size is not None else (1 if os.environ.get("LEX_VOICE_BEAM_SIZE") == "1" else 3)
        self._stt_dir, self._threads, self._whisper = str(stt.resolve()), _thread_sul_processore(threads), WhisperModel
        # Scheda video se c'è e funziona (PC dello studio: RTX 3060), altrimenti processore: stesso codice ovunque.
        self._dir_scheda = _modello_per_scheda(self._stt_dir)
        self.stt_device = dispositivo_riconoscimento(self._dir_scheda)
        self.stt = self._carica(self.stt_device)

    def _carica(self, dispositivo):
        if dispositivo == "cuda":
            try:
                return self._whisper(self._dir_scheda, device="cuda", compute_type=CALCOLO_SCHEDA_VIDEO, local_files_only=True)
            except Exception:  # scheda occupata o librerie mancanti: il riconoscimento resta disponibile sul processore
                self.stt_device = "cpu"
        return self._whisper(self._stt_dir, device="cpu", compute_type="int8", cpu_threads=self._threads,
                             local_files_only=True)

    def transcribe(self, audio):
        return self.recognize(audio)[0]

    def _capace(self):
        """Il modello grande, che gira solo sulla scheda video."""
        return self.stt_device == "cuda" and self._dir_scheda != self._stt_dir

    def _lessico(self):
        """L'elenco di parole aiuta solo il modello piccolo: quello più capace ripeterebbe la stessa frase senza fine."""
        return None if self._capace() else LESSICO or None

    def _contesto(self):
        return (CONTESTO_SCHEDA if self._capace() else CONTESTO_DETTATO) or None

    def _parti(self, pcm):
        parts, _ = self.stt.transcribe(pcm, language="it", beam_size=self.beam_size,
                                      condition_on_previous_text=False, vad_filter=True, temperature=0,
                                      initial_prompt=self._contesto(), hotwords=self._lessico())
        return [p for p in parts if p.text.strip()]

    def recognize(self, audio):
        import numpy as np
        with wave.open(io.BytesIO(audio), "rb") as file:
            if file.getframerate() != 16000:
                raise ValueError("Expected 16 kHz PCM.")
            pcm = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(np.float32) / 32768
        try:
            parts = self._parti(pcm)
        except Exception:
            if self.stt_device != "cuda":
                raise
            # Errore della scheda video a metà lavoro (memoria presa da Lex, driver): si passa al processore e la
            # frase dell'avvocato viene comunque riconosciuta.
            self.stt_device = "cpu"
            self.stt = self._carica("cpu")
            parts = self._parti(pcm)
        return (
            " ".join(p.text.strip() for p in parts).strip(),
            min((p.avg_logprob for p in parts), default=float("-inf")),
            max((p.no_speech_prob for p in parts), default=1.0),
        )
