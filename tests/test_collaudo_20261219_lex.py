"""Difetti di Lex trovati dal collaudo del 19/12/2026 sull'8080 (risposta sulle PEC, cliente nel riepilogo, dettato)."""
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from web.services import lex_colloquio_studio as studio
from web.services.lex_voce_naturale import colloquio_parlato

OGGI = date(2026, 12, 19)


# ── 3. Risposta sulle PEC: mai «Non trovo riscontri…» seguito dal titolo di un elenco ────────────────────────────
def _pec(giorno, ora, mittente, oggetto, stato="NON_LETTA"):
    return (datetime(2026, 12, giorno, ora), {"id": f"p{giorno}{ora}", "stato": stato, "mittente": mittente,
                                              "mittente_nome": mittente, "oggetto": oggetto})


def test_nessuna_pec_non_letta_una_frase_chiara(monkeypatch):
    monkeypatch.setattr(studio.db, "inbox", lambda: ([_pec(18, 9, "Tribunale di Torino", "Biglietto", "LETTA")], True))
    domanda = "ci sono pec non lette?"
    testo, fonte, _ = studio.events("pec", domanda, domanda, {}, datetime(2026, 12, 19, 11), 0, None, None)
    assert fonte == "PEC ricevute"
    assert testo == ("Non ci sono PEC non lette. Verifica limitata alle ultime 100 PEC indicizzate con data disponibile.")
    assert "Non trovo riscontri" not in testo and "dalla più recente" not in testo
    assert colloquio_parlato(testo, OGGI) == ("Non ha messaggi di posta certificata da leggere. "
                                               "Ho controllato gli ultimi 100 messaggi arrivati.")


def test_pec_non_lette_presenti_si_elencano(monkeypatch):
    monkeypatch.setattr(studio.db, "inbox", lambda: ([_pec(18, 9, "Tribunale di Torino", "Biglietto di cancelleria"),
                                                      _pec(17, 15, "Mario Rossi", "Documenti", "LETTA")], False))
    domanda = "ci sono pec non lette?"
    testo, _, stato = studio.events("pec", domanda, domanda, {}, datetime(2026, 12, 19, 11), 0, None, None)
    assert testo.startswith("PEC non lette, dalla più recente: 1. 18/12/2026 alle 09:00, da Tribunale di Torino.")
    assert "Mario Rossi" not in testo and "Non ci sono" not in testo
    assert stato["pec_refs"] == [["p189", "Tribunale di Torino"]]


@pytest.mark.parametrize("titolo, scritto, parlato", [
    ("PEC non lette, dalla più recente", "Non ci sono PEC non lette.", "Non ha messaggi di posta certificata da leggere."),
    ("PEC non lette il 19/12/2026, dalla più recente", "Non ci sono PEC non lette il 19/12/2026.",
     "Oggi non ha messaggi di posta certificata da leggere."),
    ("PEC ricevute il 19/12/2026, dalla più recente", "Non risultano PEC ricevute il 19/12/2026.",
     "Oggi non sono arrivati messaggi di posta certificata."),
    ("PEC non lette, dalla più recente dal domicilio PEC registrato", "Non ci sono PEC non lette dal domicilio PEC registrato.",
     "Non ha messaggi di posta certificata da leggere dal domicilio registrato del cliente."),
    ("Depositi registrati, dal più recente", "Non risultano depositi registrati.",
     "Per questa pratica non risultano depositi registrati."),
    ("Udienze in agenda il 19/12/2026, escluse le trattazioni scritte",
     "Non risultano udienze in agenda il 19/12/2026, escluse le trattazioni scritte.",
     "Oggi non ha udienze in agenda, esclusi i procedimenti a trattazione scritta."),
    ("Trattazioni scritte in agenda il 20/12/2026", "Non risultano trattazioni scritte in agenda il 20/12/2026.",
     "Domani non ha trattazioni scritte in agenda."),
    ("Appuntamenti in agenda dal 21/12/2026 al 27/12/2026", "Non risultano appuntamenti in agenda dal 21/12/2026 al 27/12/2026.",
     "La prossima settimana non ha appuntamenti in agenda."),
    ("Scadenze aperte fino al 18/12/2026", "Non risultano scadenze aperte fino al 18/12/2026.",
     "Non ha scadenze scadute ancora aperte."),
])
def test_elenco_vuoto_scritto_e_parlato_per_ogni_tipo(titolo, scritto, parlato):
    assert studio.nessun_riscontro(titolo) == scritto
    assert colloquio_parlato(scritto, OGGI) == parlato


# ── 4. Riepilogo «Dal fascicolo»: il cliente è il nome dell'anagrafica, non la posizione processuale ─────────────
def _causa(posizione, cliente="Spagnolo Sara"):
    return SimpleNamespace(fascicolo_id="9B9DF2A1", rg="3950/2026", ufficio="TRIBUNALE DI TORINO", ruolo_cliente=posizione,
                           rito=SimpleNamespace(etichetta="Rito del lavoro"), atti=[], udienze=[], termini=[],
                           conclusioni=[], dubbi=[], parti={"cliente": cliente} if cliente else {})


@pytest.mark.parametrize("posizione, atteso", [
    ("ignota", "cliente Spagnolo Sara."),
    ("attiva", "cliente Spagnolo Sara (parte che agisce)."),
    ("passiva", "cliente Spagnolo Sara (parte convenuta)."),
])
def test_riepilogo_dal_fascicolo_nomina_il_cliente(posizione, atteso):
    from lex.harness.causa import da_causa

    testa = da_causa(_causa(posizione)).sezione().splitlines()[1]
    assert testa == "- TRIBUNALE DI TORINO, R.G. 3950/2026, Rito del lavoro, " + atteso
    assert "ignot" not in testa


def test_riepilogo_senza_nome_non_scrive_cliente_ignota():
    from lex.harness.causa import da_causa

    assert "cliente" not in da_causa(_causa("ignota", "")).sezione()
    assert "cliente: parte che agisce" in da_causa(_causa("attiva", "")).sezione()


def test_riepilogo_prende_il_cliente_dall_anagrafica_del_fascicolo(monkeypatch):
    """Via di produzione: il modello non porta il nome, lo porta l'anagrafica raccolta con le fonti."""
    import pct.ragionamento as ragionamento
    import web.services.ragionamento_raccolta as raccolta
    from lex.harness.causa import fatti_del_fascicolo

    fonti = SimpleNamespace(fascicolo={"nome_cliente": "  Spagnolo   Sara "})
    monkeypatch.setattr(raccolta, "raccogli_fonti", lambda fid: fonti)
    monkeypatch.setattr(ragionamento, "ragiona", lambda f: _causa("ignota", ""))
    testo = fatti_del_fascicolo("9B9DF2A1").sezione()
    assert "cliente Spagnolo Sara." in testo and "ignota" not in testo


# ── 6. Riconoscimento del dettato: lessico dello studio e contesto passati a faster-whisper ───────────────────────
def test_riconoscitore_riceve_lessico_dello_studio_e_contesto_del_dettato(monkeypatch):
    import io
    import wave

    np = pytest.importorskip("numpy")
    from experiments.lex_voice import speech_engine

    for parola in ("cliente", "buste paga", "ricorso", "udienza", "fascicolo", "PEC", "termini"):
        assert parola in speech_engine.LESSICO
    assert "al cliente" in speech_engine.CONTESTO_DETTATO and "buste paga" in speech_engine.CONTESTO_DETTATO
    # Il riconoscitore riceve davvero i due parametri (senza caricare il modello).
    ricevuti = {}

    class Modello:
        def transcribe(self, pcm, **opzioni):
            ricevuti.update(opzioni)
            return [SimpleNamespace(text=" Richiedere al cliente le buste paga.", avg_logprob=-0.1, no_speech_prob=0.0)], None

    voce = speech_engine.Speech.__new__(speech_engine.Speech)
    voce.stt, voce.beam_size = Modello(), 3
    audio = io.BytesIO()
    with wave.open(audio, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16000)
        file.writeframes(np.zeros(1600, dtype="<i2").tobytes())
    assert voce.recognize(audio.getvalue())[0] == "Richiedere al cliente le buste paga."
    assert ricevuti["hotwords"] == speech_engine.LESSICO and ricevuti["initial_prompt"] == speech_engine.CONTESTO_DETTATO
    assert ricevuti["language"] == "it" and ricevuti["condition_on_previous_text"] is False
    sorgente = Path(speech_engine.__file__).read_text(encoding="utf-8")
    assert "LEX_VOICE_STT_LESSICO" in sorgente and "LEX_VOICE_STT_CONTESTO" in sorgente
