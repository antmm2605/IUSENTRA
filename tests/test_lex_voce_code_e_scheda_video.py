"""Processo della voce di Lex: code separate fra sintesi e riconoscimento, scheda video con ripiego sul processore.

Prova della chiamata del 19/12/2026: con il PC a carico 19 la sintesi ha risposto «Busy» dopo 6 s e la chiamata è
passata alla voce di riserva del dispositivo. La sintesi (Piper) ha la precedenza e non aspetta mai il riconoscimento.
"""

from __future__ import annotations

import io
import sys
import threading
import time
import types
import wave
from pathlib import Path

import pytest

from experiments.lex_voice import audio_ipc
from experiments.lex_voice.audio_ipc import STT, TTS, AudioClient, AudioServer, AudioWorkerError

RADICE = Path(__file__).resolve().parents[1]


def _wav(secondi: float = 0.5) -> bytes:
    uscita = io.BytesIO()
    with wave.open(uscita, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16000)
        file.writeframes(bytes(int(16000 * secondi) * 2))
    return uscita.getvalue()


class VoceFinta:
    """Motori finti: il riconoscimento è lento (processore occupato), la sintesi dura quanto una frase breve."""

    def __init__(self, *, riconoscimento: float = 0.0, sintesi: float = 0.0, stt_device: str = "cuda") -> None:
        self.riconoscimento, self.sintesi, self.stt_device = riconoscimento, sintesi, stt_device
        self.sintesi_insieme = self.massimo_insieme = 0
        self.ordine: list[str] = []
        self._lock = threading.Lock()

    def transcribe(self, _audio: bytes) -> str:
        time.sleep(self.riconoscimento)
        self.ordine.append("riconoscimento")
        return "buongiorno avvocato"

    def synth(self, testo: str) -> bytes:
        with self._lock:
            self.sintesi_insieme += 1
            self.massimo_insieme = max(self.massimo_insieme, self.sintesi_insieme)
        time.sleep(self.sintesi)
        with self._lock:
            self.sintesi_insieme -= 1
        self.ordine.append("sintesi")
        return b"RIFF" + testo.encode("utf-8")


@pytest.fixture
def servizio(tmp_path):
    cartella = tmp_path / "s"
    cartella.mkdir(mode=0o700)
    avviati: list[AudioServer] = []

    def avvia(voce: VoceFinta) -> tuple[AudioServer, AudioClient]:
        server = AudioServer(str(cartella / f"v{len(avviati)}.sock"), voce)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        avviati.append(server)
        return server, AudioClient(server.socket_path)

    yield avvia
    for server in avviati:
        server.shutdown()
        server.server_close()


def test_venti_sintesi_di_seguito_mentre_il_riconoscimento_e_occupato_nessun_rifiuto(servizio):
    voce = VoceFinta(riconoscimento=1.5, sintesi=0.02)
    _server, cliente = servizio(voce)
    esiti_riconoscimento: list[str] = []
    occupato = [threading.Thread(target=lambda: esiti_riconoscimento.append(cliente.transcribe(_wav()))) for _ in range(2)]
    for filo in occupato:
        filo.start()
    time.sleep(0.2)  # il riconoscimento è in corso e un altro aspetta nella sua coda
    inizio = time.monotonic()
    for numero in range(20):
        assert cliente.synthesize(f"Frase numero {numero}.").startswith(b"RIFF")
    durata = time.monotonic() - inizio
    # Venti sintesi finite prima del primo riconoscimento: la sintesi non ha aspettato il riconoscimento.
    assert durata < 1.2, durata
    assert voce.ordine[:20] == ["sintesi"] * 20
    for filo in occupato:
        filo.join(10)
    assert esiti_riconoscimento == ["buongiorno avvocato"] * 2


def test_sintesi_lente_una_alla_volta_in_coda_senza_busy(servizio, monkeypatch):
    # Con il PC carico una frase può durare più dei vecchi 6 secondi di attesa: qui 0,5 s con l'attesa vecchia a 0,3 s.
    monkeypatch.setitem(audio_ipc._ATTESA_TURNO, STT, 0.3)
    voce = VoceFinta(sintesi=0.5)
    _server, cliente = servizio(voce)
    esiti: list[object] = []

    def frase(numero: int) -> None:
        try:
            esiti.append(cliente.synthesize(f"Frase {numero}."))
        except AudioWorkerError as errore:
            esiti.append(errore)

    fili = [threading.Thread(target=frase, args=(n,)) for n in range(5)]
    for filo in fili:
        filo.start()
    for filo in fili:
        filo.join(15)
    assert len(esiti) == 5 and all(isinstance(esito, bytes) for esito in esiti), esiti
    assert voce.massimo_insieme == 1, "Piper lavora una frase alla volta."
    assert audio_ipc._ATTESA_TURNO[TTS] >= 20 and audio_ipc._ATTESA_CLIENTE[TTS] > audio_ipc._ATTESA_TURNO[TTS] + 10


def test_la_coda_del_riconoscimento_piena_non_toglie_posti_alla_sintesi(servizio, monkeypatch):
    voce = VoceFinta(riconoscimento=1.0, sintesi=0.01)
    server, cliente = servizio(voce)
    esiti: list[object] = []

    def detta() -> None:
        try:
            esiti.append(cliente.transcribe(_wav()))
        except AudioWorkerError as errore:
            esiti.append(errore)

    fili = [threading.Thread(target=detta) for _ in range(audio_ipc._POSTI_IN_CODA[STT] + 2)]
    for filo in fili:
        filo.start()
    time.sleep(0.25)
    # Tutti i posti del riconoscimento sono presi e due richieste sono state rifiutate: la sintesi passa lo stesso.
    assert cliente.synthesize("Resto in linea.").startswith(b"RIFF")
    for filo in fili:
        filo.join(10)
    rifiutate = [esito for esito in esiti if isinstance(esito, AudioWorkerError)]
    assert len(rifiutate) == 2 and len(esiti) == audio_ipc._POSTI_IN_CODA[STT] + 2
    assert server.sintesi_in_attesa == 0 and server.sintesi_libera.is_set()


def test_sul_processore_il_riconoscimento_lascia_passare_la_sintesi_in_attesa(servizio):
    voce = VoceFinta(riconoscimento=0.05, sintesi=0.4, stt_device="cpu")
    _server, cliente = servizio(voce)
    sintesi = threading.Thread(target=lambda: cliente.synthesize("Controllo il fascicolo."))
    sintesi.start()
    time.sleep(0.1)
    cliente.transcribe(_wav())
    sintesi.join(5)
    assert voce.ordine == ["sintesi", "riconoscimento"]
    # Sulla scheda video il riconoscimento non usa il processore della sintesi: parte subito.
    veloce = VoceFinta(riconoscimento=0.05, sintesi=0.4, stt_device="cuda")
    _server, cliente = servizio(veloce)
    sintesi = threading.Thread(target=lambda: cliente.synthesize("Controllo il fascicolo."))
    sintesi.start()
    time.sleep(0.1)
    cliente.transcribe(_wav())
    sintesi.join(5)
    assert veloce.ordine == ["riconoscimento", "sintesi"]


def test_il_servizio_web_ha_posti_separati_e_la_sintesi_aspetta_il_turno():
    from web.services import lex_colloquio_audio as audio

    assert audio._SLOTS_SINTESI is not audio._SLOTS_RICONOSCIMENTO
    sorgente = (RADICE / "web" / "services" / "lex_colloquio_audio.py").read_text(encoding="utf-8")
    assert "slots.acquire(timeout=_ATTESA_SINTESI_SECONDI) if sintesi else slots.acquire(blocking=False)" in sorgente
    assert not hasattr(audio, "_SLOTS")


# ---------------------------------------------------------------- scheda video e ripiego sul processore


class WhisperFinto:
    creati: list[dict] = []
    guasto_cuda_al_caricamento = False
    guasto_cuda_al_riconoscimento = False

    def __init__(self, cartella, *, device, compute_type, local_files_only, cpu_threads=None):
        if device == "cuda" and WhisperFinto.guasto_cuda_al_caricamento:
            raise RuntimeError("CUDA failed with error out of memory")
        self.device, self.cartella, self.opzioni = device, cartella, {}
        WhisperFinto.creati.append({"device": device, "compute_type": compute_type, "cpu_threads": cpu_threads})

    def transcribe(self, pcm, **opzioni):
        self.opzioni = opzioni
        if self.device == "cuda" and WhisperFinto.guasto_cuda_al_riconoscimento:
            raise RuntimeError("cuDNN failed with status CUDNN_STATUS_EXECUTION_FAILED")
        parte = types.SimpleNamespace(text=f" riconosciuto su {self.device} ", avg_logprob=-0.2, no_speech_prob=0.01)
        return iter([parte]), None


@pytest.fixture
def motore(monkeypatch, tmp_path):
    """``speech_engine`` con faster-whisper, ctranslate2 e Piper finti (sul PC dei test non sono installati)."""
    WhisperFinto.creati = []
    WhisperFinto.guasto_cuda_al_caricamento = WhisperFinto.guasto_cuda_al_riconoscimento = False
    schede = {"numero": 1}
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperFinto))
    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(get_cuda_device_count=lambda: schede["numero"]))
    voce = types.SimpleNamespace(load=lambda _percorso: object())
    monkeypatch.setitem(sys.modules, "piper", types.SimpleNamespace(PiperVoice=voce, SynthesisConfig=lambda **_k: object()))
    (tmp_path / "stt").mkdir()
    (tmp_path / "paola.onnx").write_bytes(b"x")
    monkeypatch.setenv("LEX_VOICE_STT_DIR", str(tmp_path / "stt"))
    monkeypatch.setenv("LEX_VOICE_TTS_ONNX", str(tmp_path / "paola.onnx"))
    monkeypatch.setenv("LEX_VOICE_THREADS", "8")
    monkeypatch.delenv("LEX_VOICE_STT_DEVICE", raising=False)
    from experiments.lex_voice import speech_engine

    return speech_engine, schede


def test_scheda_video_presente_e_funzionante_il_riconoscimento_va_su_cuda(motore, monkeypatch):
    speech_engine, _schede = motore
    monkeypatch.setattr(speech_engine, "dispositivo_riconoscimento", lambda cartella: "cuda")
    voce = speech_engine.Speech()
    assert voce.stt_device == "cuda"
    assert WhisperFinto.creati == [{"device": "cuda", "compute_type": "int8_float16", "cpu_threads": None}]
    assert voce.transcribe(_wav()) == "riconosciuto su cuda"


def test_senza_scheda_video_o_con_prova_fallita_si_usa_il_processore(motore, monkeypatch):
    speech_engine, schede = motore
    prove: list[int] = []

    def prova_riuscita():
        prove.append(1)
        return True

    assert speech_engine.dispositivo_riconoscimento("/models/stt", prova=prova_riuscita) == "cuda"
    # Librerie CUDA mancanti: il processo di prova si chiude con errore e il servizio resta in piedi sul processore.
    assert speech_engine.dispositivo_riconoscimento("/models/stt", prova=lambda: False) == "cpu"

    def prova_bloccata():
        raise TimeoutError("scheda video occupata")

    assert speech_engine.dispositivo_riconoscimento("/models/stt", prova=prova_bloccata) == "cpu"
    # Server di produzione, nessuna scheda video: nessuna prova, subito processore.
    schede["numero"] = 0
    assert speech_engine.dispositivo_riconoscimento("/models/stt", prova=prova_riuscita) == "cpu"
    schede["numero"] = 1
    monkeypatch.setenv("LEX_VOICE_STT_DEVICE", "cpu")
    assert speech_engine.dispositivo_riconoscimento("/models/stt", prova=prova_riuscita) == "cpu"
    assert len(prove) == 1


def test_scheda_video_piena_al_caricamento_ripiego_sul_processore(motore, monkeypatch):
    speech_engine, _schede = motore
    monkeypatch.setattr(speech_engine, "dispositivo_riconoscimento", lambda cartella: "cuda")
    WhisperFinto.guasto_cuda_al_caricamento = True
    voce = speech_engine.Speech()
    assert voce.stt_device == "cpu"
    assert [c["device"] for c in WhisperFinto.creati] == ["cpu"] and WhisperFinto.creati[0]["compute_type"] == "int8"
    assert voce.transcribe(_wav()) == "riconosciuto su cpu"


def test_errore_della_scheda_video_a_meta_chiamata_la_frase_si_riconosce_sul_processore(motore, monkeypatch):
    speech_engine, _schede = motore
    monkeypatch.setattr(speech_engine, "dispositivo_riconoscimento", lambda cartella: "cuda")
    voce = speech_engine.Speech()
    assert voce.transcribe(_wav()) == "riconosciuto su cuda"
    WhisperFinto.guasto_cuda_al_riconoscimento = True
    assert voce.transcribe(_wav()) == "riconosciuto su cpu"
    assert voce.stt_device == "cpu"
    # Da qui resta sul processore: nessun nuovo tentativo sulla scheda a ogni frase.
    assert voce.transcribe(_wav()) == "riconosciuto su cpu"
    assert [c["device"] for c in WhisperFinto.creati] == ["cuda", "cpu"]
    # Un errore sul processore non viene nascosto.
    monkeypatch.setattr(voce.stt, "transcribe", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("audio non valido")))
    with pytest.raises(RuntimeError):
        voce.transcribe(_wav())


def test_sulla_scheda_video_il_modello_piu_capace_e_senza_elenco_di_parole(motore, monkeypatch, tmp_path):
    """Misura del 26/12/2026 su 80 frasi nuove: «large-v3-turbo» sbaglia il 4,2% delle parole contro l'8,7% di «small»;
    con l'elenco di parole («hotwords») ripete all'infinito la stessa frase, quindi l'elenco resta al modello piccolo."""
    speech_engine, _schede = motore
    (tmp_path / "grande").mkdir()
    monkeypatch.setenv("LEX_VOICE_STT_DIR_SCHEDA", str(tmp_path / "grande"))
    provati = []
    monkeypatch.setattr(speech_engine, "dispositivo_riconoscimento", lambda cartella: provati.append(cartella) or "cuda")
    voce = speech_engine.Speech()
    assert provati == [str(tmp_path / "grande")] and voce.stt.cartella == str(tmp_path / "grande")
    voce.transcribe(_wav())
    assert voce.stt.opzioni["hotwords"] is None and voce.stt.opzioni["initial_prompt"]
    # Scheda occupata a metà chiamata: si passa al modello piccolo sul processore, con il suo elenco di parole.
    WhisperFinto.guasto_cuda_al_riconoscimento = True
    assert voce.transcribe(_wav()) == "riconosciuto su cpu"
    assert voce.stt.cartella == str(tmp_path / "stt") and "udienza" in voce.stt.opzioni["hotwords"]


def test_senza_scheda_video_o_senza_modello_capace_resta_quello_piccolo(motore, monkeypatch, tmp_path):
    speech_engine, _schede = motore
    (tmp_path / "grande").mkdir()
    monkeypatch.setenv("LEX_VOICE_STT_DIR_SCHEDA", str(tmp_path / "grande"))
    monkeypatch.setattr(speech_engine, "dispositivo_riconoscimento", lambda cartella: "cpu")
    assert speech_engine.Speech().stt.cartella == str(tmp_path / "stt")
    monkeypatch.setenv("LEX_VOICE_STT_DIR_SCHEDA", str(tmp_path / "manca"))
    monkeypatch.setattr(speech_engine, "dispositivo_riconoscimento", lambda cartella: "cuda")
    voce = speech_engine.Speech()
    voce.transcribe(_wav())
    assert voce.stt.cartella == str(tmp_path / "stt") and voce.stt.opzioni["hotwords"]


def test_sul_processore_restano_due_processori_alla_sintesi(motore, monkeypatch):
    speech_engine, _schede = motore
    monkeypatch.setattr(speech_engine.pathlib.Path, "read_text", lambda self, *a, **k: "800000 100000")
    assert speech_engine._thread_sul_processore(8) == 6
    assert speech_engine._thread_sul_processore(2) == 2
    monkeypatch.setattr(speech_engine.pathlib.Path, "read_text", lambda self, *a, **k: "200000 100000")
    assert speech_engine._thread_sul_processore(8) == 2


def test_immagine_della_voce_con_scheda_video_solo_su_richiesta():
    dockerfile = (RADICE / "experiments" / "lex_voice" / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG LEX_VOICE_CUDA=0" in dockerfile and "nvidia-cudnn-cu12==9.*" in dockerfile
    assert "site-packages/nvidia/cudnn/lib" in dockerfile


def test_fermato_dal_sistema_toglie_il_proprio_collegamento(tmp_path):
    """«docker stop» manda SIGTERM: prima il processo moriva lasciando il file del collegamento e la voce nuova non
    partiva più («Address already in use», aggiornamento locale del 25/12/2026)."""
    import signal

    cartella = tmp_path / "s"
    cartella.mkdir(mode=0o700)
    server = AudioServer(str(cartella / "v.sock"), VoceFinta(riconoscimento=0, sintesi=0))
    def servi():
        with server:
            server.serve_forever(poll_interval=0.02)

    servito = threading.Thread(target=servi, daemon=True)
    precedente = signal.getsignal(signal.SIGTERM)
    try:
        audio_ipc.arresto_ordinato(server)
        servito.start()
        time.sleep(0.2)
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)       # quello che fa «docker stop»
        servito.join(5)
        assert not servito.is_alive()
        assert not (cartella / "v.sock").exists()
    finally:
        signal.signal(signal.SIGTERM, precedente)


# ---------------------------------------------------------------- 503 della voce con la causa nel registro


@pytest.mark.parametrize("sintesi", [True, False])
def test_voce_non_disponibile_lascia_la_causa_nel_registro_senza_il_testo(sintesi, monkeypatch, caplog):
    """Prova a voce del 25/12/2026: la voce del PC, finita nello swap, rispondeva oltre il tempo massimo e il servizio
    web dava 503 senza lasciare traccia; la causa si è trovata solo misurando a mano. Ora il registro dice operazione,
    tipo d'errore, causa e durata, mai il testo detto o sentito (contiene dati dei clienti)."""
    from flask import Flask, session

    from web.services import lex_colloquio_audio as audio

    class Guasto:
        def synthesize(self, _testo):
            raise AudioWorkerError("Audio processing unavailable") from TimeoutError("timed out")

        transcribe = synthesize

    monkeypatch.setattr(audio, "_client", lambda: Guasto())
    app = Flask(__name__)
    app.secret_key = "prova"
    app.config["LEX_GENERAL_SERVER_AUDIO_ENABLED"] = True
    riservato = "Il cliente Mario Rossi deve pagare entro venerdì"
    corpo, tipo = (riservato.encode("utf-8"), "text/plain") if sintesi else (_wav(1.0), "audio/wav")
    with app.test_request_context("/api/dashboard/lex-audio", method="POST", data=corpo, content_type=tipo,
                                  headers={"X-CSRF-Token": "t"}):
        session["_csrf_token"] = "t"
        with caplog.at_level("WARNING", logger=audio.__name__):
            risposta = audio.audio_response()

    assert risposta.status_code == 503
    righe = [r.getMessage() for r in caplog.records if r.name == audio.__name__]
    assert len(righe) == 1
    assert ("sintesi" if sintesi else "riconoscimento") in righe[0]
    assert "AudioWorkerError" in righe[0] and "TimeoutError" in righe[0]
    assert "Rossi" not in righe[0] and "venerdì" not in righe[0]


def test_la_sintesi_usa_i_processori_del_contenitore(motore, monkeypatch):
    """Con un lavoro per ogni processore della macchina il contenitore veniva fermato di continuo: 2,4 s invece di 0,35."""
    speech_engine, _ = motore
    create = []

    class Opzioni:
        intra_op_num_threads = 0

        def __init__(self):
            self.voci = {}

        def add_session_config_entry(self, chiave, valore):
            self.voci[chiave] = valore

    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(
        SessionOptions=Opzioni, InferenceSession=lambda modello, sess_options, providers: create.append(sess_options) or "sessione"))
    for processori, attesi in ((2, 2), (8, speech_engine.THREAD_SINTESI)):
        monkeypatch.setattr(speech_engine, "_processori", lambda n=processori: n)
        voce = speech_engine._sessione_della_voce(types.SimpleNamespace(session="di Piper"), "voce.onnx")
        assert voce.session == "sessione" and create[-1].intra_op_num_threads == attesi
        assert create[-1].voci == {"session.intra_op.allow_spinning": "0"}


def test_senza_impostazioni_la_voce_resta_quella_di_piper(motore, monkeypatch):
    speech_engine, _ = motore
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    voce = types.SimpleNamespace(session="di Piper")
    assert speech_engine._sessione_della_voce(voce, "voce.onnx").session == "di Piper"
