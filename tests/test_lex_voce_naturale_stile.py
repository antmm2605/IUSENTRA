"""Conversazione naturale a voce: sostanza prima, sintesi e resto, pause, e gli agganci della voce giuridica.

Verifica i punti dove la pronuncia (``lex.voce_giuridica``) entra nel percorso reale: la sintesi e la trascrizione
del processo audio (``web/services/lex_colloquio_audio.py``) e lo stile parlato (``web/services/lex_voce_naturale.py``).
"""
from __future__ import annotations

import io
import struct
import wave
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask

from web.services import lex_colloquio_audio as audio
from web.services.lex_voce_naturale import (
    OFFERTA_DEL_RESTO,
    chiede_il_resto,
    lex_parlato,
    resto_parlato,
    senza_ripetizioni,
)

OGGI = date(2026, 12, 18)
CSRF = "token-di-prova"
RISPOSTA_APPELLO = """**Cosa ho capito**
- Impugnazione con appello di una sentenza civile di primo grado.

**Conclusione**
- L'appello si propone alla corte d'appello nella cui circoscrizione ha sede il giudice che ha pronunciato la sentenza. (art. 341 c.p.c.)

**Termini**
- Termine breve: trenta giorni dalla notificazione della sentenza; senza notificazione, sei mesi dalla pubblicazione. (art. 325 c.p.c.; art. 326 c.p.c.; art. 327 c.p.c.)
- Termine a comparire in appello: fra il giorno della citazione e la prima udienza di trattazione devono intercorrere termini liberi non minori di novanta giorni. (art. 342 c.p.c.; art. 163-bis c.p.c.)
- L'appellato si costituisce almeno venti giorni prima dell'udienza indicata nella citazione; nella stessa comparsa propone, a pena di decadenza, l'appello incidentale. (art. 347 c.p.c.; art. 343 c.p.c.)
- I termini sono sospesi dal 1° al 31 agosto. (art. 1 l. 742/1969)
- Dal lunedì 12/10/2026: appello (termine lungo) entro lunedì 12/04/2027 (6 mesi, calcolo del motore dei termini di IUSENTRA). (art. 327 c.p.c.)

**Norme applicate** (testo vigente letto dall'archivio normativo di IUSENTRA)
- art. 325 c.p.c. — Termini per le impugnazioni: https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1940-10-28;1443~art325
"""


class _Voce:
    def __init__(self):
        self.detti, self.ascoltati = [], []

    def synthesize(self, testo):
        self.detti.append(testo)
        return b"RIFF-voce"

    def transcribe(self, wav):
        self.ascoltati.append(wav)
        return " articolo duemila cinquantuno codice civile "


def _wav() -> bytes:
    dati = bytes(3200)
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", len(dati) + 36, b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16,
                       b"data", len(dati)) + dati


@pytest.fixture()
def cliente():
    app = Flask(__name__)
    app.secret_key = "chiave-di-prova"
    app.config.update(TESTING=True, LEX_GENERAL_SERVER_AUDIO_ENABLED=True)
    app.add_url_rule("/audio", view_func=audio.audio_response, methods=["POST"])
    voce = _Voce()
    with patch.object(audio, "_client", return_value=voce):
        client = app.test_client()
        with client.session_transaction() as sessione:
            sessione["_csrf_token"] = CSRF
        yield client, voce


def test_la_sintesi_riceve_il_testo_letto_come_un_avvocato(cliente):
    client, voce = cliente
    risposta = client.post("/audio", data="Ai sensi dell'art. 2051 c.c. risponde il custode. Cfr. Cass. civ., sez. III, n. 1234/2024.",
                           content_type="text/plain", headers={"X-CSRF-Token": CSRF})
    assert risposta.status_code == 200 and risposta.mimetype == "audio/wav"
    atteso = ("Ai sensi dell'articolo duemilacinquantuno del codice civile risponde il custode. Confronta "
              "Cassazione civile, sezione terza, numero milleduecentotrentaquattro del duemilaventiquattro.")
    assert voce.detti == [atteso]


def test_la_trascrizione_torna_in_grafia_giuridica(cliente):
    client, voce = cliente
    risposta = client.post("/audio", data=_wav(), content_type="audio/wav", headers={"X-CSRF-Token": CSRF})
    assert risposta.status_code == 200
    assert risposta.get_json() == {"text": "art. 2051 c.c."}
    assert len(voce.ascoltati) == 1


def test_senza_csrf_la_voce_non_parte(cliente):
    client, voce = cliente
    assert client.post("/audio", data="art. 1 c.c.", content_type="text/plain").status_code == 403
    assert voce.detti == []


def test_la_voce_non_manca_se_la_pronuncia_fallisce_o_diventa_troppo_lunga():
    app = Flask(__name__)
    with app.app_context():
        with patch("lex.voce_giuridica.pronuncia", side_effect=RuntimeError("regola rotta")):
            assert audio.testo_per_la_voce("art. 1 c.c.") == "art. 1 c.c."
        lungo = "art. 2051 c.c.; " * 25
        assert len(lungo) <= 400 and audio.testo_per_la_voce(lungo) == lungo
        assert audio.domanda_riconosciuta("") == ""


def test_la_sostanza_prima_alla_domanda_sul_termine_risponde_la_data_calcolata():
    parlato = lex_parlato(RISPOSTA_APPELLO, OGGI, domanda="Entro quando devo proporre appello?")
    assert parlato.startswith("Dal lunedì 12 ottobre: appello (termine lungo) entro lunedì 12 aprile 2027")
    assert "http" not in parlato and "**" not in parlato and "Norme applicate" not in parlato


def test_risposta_lunga_sintesi_e_offerta_di_leggere_il_resto():
    resto: list[str] = []
    parlato = lex_parlato(RISPOSTA_APPELLO, OGGI, domanda="Entro quando devo proporre appello?", resto=resto)
    assert parlato.endswith(OFFERTA_DEL_RESTO)
    assert len(parlato) < 700 and resto, "a voce la sintesi, il seguito resta da leggere"
    seguito, avanzo = resto_parlato(" ".join(resto), OGGI, massimo=250)
    assert seguito and seguito not in parlato
    assert (seguito.endswith(OFFERTA_DEL_RESTO)) == bool(avanzo)
    tutto, niente = resto_parlato(" ".join(resto), OGGI, massimo=5000)
    assert niente == "" and not tutto.endswith(OFFERTA_DEL_RESTO)
    # Senza ``resto`` il comportamento resta quello di prima: il dettaglio è scritto, nessuna offerta.
    assert lex_parlato(RISPOSTA_APPELLO, OGGI, domanda="Entro quando devo proporre appello?").endswith(
        "Il dettaglio completo glielo lascio scritto qui sotto.")


RISPOSTA_ANIMALI = """**Cosa ho capito**
- Condòmino a cui il regolamento vieta di tenere animali domestici.

**Conclusione**
- No: il regolamento di condominio non può vietare di possedere o detenere animali domestici. (art. 1138 c.c.)

**Come e perché**
*Condizioni di procedibilità*
- Prima della causa in materia di condominio serve il tentativo di mediazione. (art. 5 d.lgs. 28/2010)

**Giurisprudenza**
- Le pronunce dell'indice non hanno il passo che la cita.

**Dubbi e dati da completare**
- Se il divieto sta in un regolamento contrattuale, verificare la giurisprudenza sulla sua efficacia.
- Dato da acquisire: testo della clausola o della delibera
- Dato da acquisire: regolamento assembleare o contrattuale (richiamato negli atti di acquisto)
- Dato da acquisire: data della delibera

**Norme applicate** (testo vigente letto dall'archivio normativo di IUSENTRA)
- art. 1138 c.c.: https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art1138
"""


def test_risposta_di_diritto_breve_si_offre_di_leggere_anche_il_perche():
    """Richiesta dell'avvocato: il dettaglio si legge, oltre a lasciarlo scritto. Prova a voce del 26/12/2026: detta la
    conclusione, la mediazione obbligatoria restava solo scritta e Lex non offriva di leggerla."""
    resto: list[str] = []
    parlato = lex_parlato(RISPOSTA_ANIMALI, OGGI, domanda="Il condominio può vietarmi di tenere il cane?", resto=resto)
    assert parlato.startswith("No: il regolamento di condominio non può vietare") and parlato.endswith(OFFERTA_DEL_RESTO)
    seguito, avanzo = resto_parlato(" ".join(resto), OGGI)
    assert "serve il tentativo di mediazione" in seguito and "regolamento contrattuale" in seguito and not avanzo
    assert "non può vietare" not in seguito, "la conclusione è già stata detta"
    assert "tentativo di mediazione (art. 5 d.lgs. 28/2010)." in seguito
    # Come lo direbbe una persona: un solo elenco, non «Dato da acquisire» ripetuto a ogni voce.
    assert "Dato da acquisire" not in seguito
    assert seguito.endswith("Per completare il quadro mi servono: testo della clausola o della delibera; regolamento "
                            "assembleare o contrattuale (richiamato negli atti di acquisto); data della delibera.")
    for scritto in ("http", "Le pronunce dell'indice", "Condòmino a cui", "Norme applicate", "*"):
        assert scritto not in seguito


def test_il_riferimento_di_legge_resta_con_la_sua_frase():
    """Prova del 26/12/2026: il seguito cominciava con «(art. 145 d.lgs. 209/2005…)», staccato dalla frase già detta."""
    lunga = "L'azione verso l'assicurazione è proponibile solo dopo la richiesta di risarcimento e il decorso dei termini"
    risposta = (f"**Conclusione**\n- Il conducente risponde dei danni. (art. 2054 c.c.)\n- {lunga}. (art. 145 d.lgs. "
                "209/2005)\n- Prima della causa serve l'invito alla negoziazione assistita. (art. 3 d.l. 132/2014)")
    for massimo in range(60, 420, 20):
        resto: list[str] = []
        parlato = lex_parlato(risposta, OGGI, massimo=massimo, domanda="A chi chiede i danni?", resto=resto)
        seguito, _ = resto_parlato(" ".join(resto), OGGI)
        assert not seguito.startswith("(art") and ". (art" not in parlato and ". (art" not in seguito, (massimo, seguito)


RISPOSTA_TERMINI = """**Conclusione**
- Le retribuzioni si prescrivono in cinque anni, e in cinque anni anche il TFR. (art. 2948 c.c.)
- Il verbale si contesta entro trenta giorni. (art. 7 d.lgs. 150/2011; art. 203 d.lgs. 285/1992 (codice della strada))

**Termini**
- I crediti che non si pagano a periodi si prescrivono in dieci anni. (art. 2946 c.c.)
- Dal sabato 31/10/2026: impugnazione entro giovedì 29/04/2027 (180 giorni). (art. 28 d.lgs. 81/2015)

**Avvertenze**
- Giurisprudenza letta — Cass. S.U. n. 36197/2023 (dep. 28/12/2023): nel pubblico impiego matura in costanza di rapporto.
"""


def test_alla_domanda_sul_termine_la_regola_viene_prima_delle_eccezioni():
    """Prova del 26/12/2026: «in quanto tempo si prescrive un credito di lavoro?» cominciava dall'eccezione dei dieci
    anni, perché si leggeva la sezione «Termini» anche quando il termine era già nella conclusione."""
    resto: list[str] = []
    parlato = lex_parlato(RISPOSTA_TERMINI, OGGI, domanda="In quanto tempo si prescrive un credito di lavoro?", resto=resto)
    assert parlato.startswith("Dal sabato 31 ottobre: impugnazione entro giovedì 29 aprile 2027"), parlato
    assert "Le retribuzioni si prescrivono in cinque anni" in parlato, parlato
    assert "(codice della strada))." in parlato and ". (art" not in parlato, parlato
    seguito, _ = resto_parlato(" ".join(resto), OGGI)
    assert "dieci anni" in seguito and "dieci anni" not in parlato
    # Le abbreviazioni non chiudono la frase: «S.U. n.» e «dep. giovedì» restano com'è giusto pronunciarli.
    assert "S.U. n. 36197/2023 (dep. giovedì 28 dicembre 2023)" in seguito and "Giurisprudenza letta" not in seguito, seguito


def test_risposta_di_diritto_senza_altro_da_leggere_non_offre_nulla():
    resto: list[str] = []
    risposta = RISPOSTA_ANIMALI.split("**Come e perché**")[0]
    parlato = lex_parlato(risposta, OGGI, domanda="Il condominio può vietarmi di tenere il cane?", resto=resto)
    assert not resto and OFFERTA_DEL_RESTO not in parlato


@pytest.mark.parametrize("frase,atteso", [
    ("sì", True), ("Sì, grazie", True), ("continua", True), ("leggimi il resto", True), ("vai avanti", True),
    ("sì leggi pure tutto", True), ("il resto", True), ("no", False), ("no grazie", False),
    ("quando scade il termine?", False), ("leggimi la PEC del tribunale", False), ("", False),
])
def test_l_avvocato_accetta_o_no_di_ascoltare_il_resto(frase, atteso):
    assert chiede_il_resto(frase) is atteso


def test_il_punto_di_una_sigla_non_spezza_la_frase():
    testo = ("Alle domande precedenti si applica la disciplina previgente (art. 17, comma 4, d.l. 100/2026); "
             "alle successive il testo vigente (art. 17 d.l. 100/2026).")
    assert senza_ripetizioni(testo) == testo
    assert senza_ripetizioni("L'udienza è domani alle 10. RG 1234/2025.") == "L'udienza è domani alle 10. RG 1234/2025."
    assert senza_ripetizioni("Udienza RG 1234/2025 domani alle 10. RG 1234/2025.") == "Udienza RG 1234/2025 domani alle 10."


def test_codici_a_voce_solo_se_la_domanda_li_chiede():
    risposta = "Il codice fiscale di Mario Rossi è RSSMRA80A01H501Z."
    assert "RSSMRA80A01H501Z" in lex_parlato(risposta, OGGI, domanda="Chi è il cliente?")
    detto = lex_parlato(risposta, OGGI, domanda="Qual è il codice fiscale di Mario Rossi?")
    assert "erre esse esse emme" in detto and "RSSMRA" not in detto


def test_pausa_naturale_fra_le_frasi_nel_processo_audio():
    from experiments.lex_voice.speech_engine import Synthesis

    pezzo = SimpleNamespace(sample_rate=22050, sample_width=2, sample_channels=1, audio_int16_bytes=bytes(22050 * 2))

    class _Motore:
        def synthesize(self, testo, syn_config=None):
            self.detto = testo
            return [pezzo] * (testo.count(".") or 1)

        def synthesize_wav(self, testo, file, syn_config=None):
            file.setframerate(22050)
            file.setsampwidth(2)
            file.setnchannels(1)
            file.writeframes(pezzo.audio_int16_bytes * (testo.count(".") or 1))

    voce = Synthesis.__new__(Synthesis)
    voce.tts, voce.fixed, voce.sentence_pause_ms = _Motore(), None, 200
    voce.spoken = None

    def durata(wav: bytes) -> float:
        with wave.open(io.BytesIO(wav)) as file:
            return file.getnframes() / file.getframerate()

    assert durata(voce.synth("Prima frase. Seconda frase. Terza frase.")) == pytest.approx(3.4, abs=0.01)
    assert durata(voce.synth("Una sola frase.")) == pytest.approx(1.0, abs=0.01)
    assert durata(voce.synth("Prima frase. Seconda frase.", fixture=True)) == pytest.approx(2.0, abs=0.01)


def test_una_sola_fonte_di_verita_il_dizionario_del_browser_e_generato_da_quello_del_server():
    from pathlib import Path

    from lex.voce_giuridica import dizionario, esporta

    assert esporta.allineato(), "rigenerare con: python -m lex.voce_giuridica.esporta"
    dati = esporta.dati_per_il_browser()
    assert len(dati["sigle"]) == sum(len(v.scritto) for v in dizionario.voci())
    assert len(dati["latino"]) == len(dizionario.carica()["latino"])
    radice = Path(__file__).resolve().parents[1]
    colloquio = (radice / "web/static/js/lex-colloquio.js").read_text(encoding="utf-8")
    lettore = (radice / "web/static/js/lex-tts/legal-speech-normalizer.js").read_text(encoding="utf-8")
    # Nel browser non restano elenchi di sigle scritti a mano.
    assert "codice di procedura civile" not in colloquio and "codice di procedura civile" not in lettore
    assert "IusentraDizionarioGiuridico" in lettore and "expandLegalAbbreviations" in colloquio
    for pagina in ("base.html", "react_shell.html", "piattaforma_shell.html", "portale_token_shell.html"):
        testo = (radice / "web/templates" / pagina).read_text(encoding="utf-8")
        assert testo.index("lex-tts/dizionario-giuridico.js") < testo.index("lex-tts/legal-speech-normalizer.js"), pagina


def test_quadro_della_pratica_al_telefono_senza_istruzioni_da_schermo():
    from web.services.lex_voce_naturale import quadro_parlato

    scritto = ("Ho consultato il fascicolo Rossi Mario contro Alfa, RG 10/2026, TRIBUNALE DI ROMA. Lo stato registrato è in corso. "
               "L’oggetto è: 222050, Retribuzione. Il giudice è BIANCHI ANNA. Ultima attività registrata al mercoledì 3 giugno: "
               "Deposito da portale — Biglietto della Cancelleria. Annotazione futura del mercoledì 13 gennaio 2027, da verificare "
               "in agenda: Udienza (importata da PolisWeb). Nel fascicolo risultano 46 documenti. Ultimo file caricato, 20200029s. "
               "Per esaminare il contenuto dica «analizza documento uno» oppure «leggi il documento chiamato» seguito dal nome "
               "visualizzato. La controparte indicata è il Ministero. L’ultimo deposito registrato è del mercoledì 3 giugno, "
               "Biglietto della Cancelleria. Lo stato indicato è IMPORTATO DA PORTALE. La prima scadenza aperta che vedo è "
               "mercoledì 13 gennaio 2027, Udienza da portale. Vuole che controlli anche le prossime udienze?")
    detto = quadro_parlato(scritto)
    for assente in ("Ultimo file caricato", "Per esaminare il contenuto", "IMPORTATO DA PORTALE", "222050",
                    "Annotazione futura", "L’ultimo deposito registrato", "registrata al mercoledì"):
        assert assente not in detto
    for presente in ("Ho consultato il fascicolo Rossi Mario contro Alfa", "L’oggetto è Retribuzione.", "Il giudice è BIANCHI ANNA.",
                     "Ultima attività registrata mercoledì 3 giugno", "Nel fascicolo risultano 46 documenti.",
                     "La controparte indicata è il Ministero.", "La prima scadenza aperta che vedo è mercoledì 13 gennaio 2027",
                     "Vuole che controlli anche le prossime udienze?"):
        assert presente in detto
    assert len(detto) < 0.65 * len(scritto)
    # Le altre risposte restano come sono; date diverse non si considerano ripetizioni.
    assert quadro_parlato("Domani ha due udienze.") == "Domani ha due udienze."
    altro = scritto.replace("del mercoledì 13 gennaio 2027, da verificare", "del giovedì 14 gennaio 2027, da verificare")
    assert "Annotazione futura di giovedì 14 gennaio 2027" in quadro_parlato(altro)


def test_ritmo_della_voce_scelto_dall_avvocato_e_predefinito_nel_codice():
    """19/12/2026: voce un poco più lenta (1,10); 24/12/2026: passo di una persona calma al telefono (1,25) e 0,6 s
    fra le frasi; nel browser un ritmo equivalente."""
    from pathlib import Path

    from experiments.lex_voice import speech_engine

    assert speech_engine.LENGTH_SCALE == pytest.approx(1.25) and speech_engine.SENTENCE_PAUSE_MS == 600
    sorgente = Path(speech_engine.__file__).read_text(encoding="utf-8")
    assert '_env_float("LEX_VOICE_LENGTH_SCALE", 0.8, 1.4) or LENGTH_SCALE' in sorgente
    assert 'os.environ.get("LEX_VOICE_SENTENCE_PAUSE_MS", str(SENTENCE_PAUSE_MS))' in sorgente
    radice = Path(__file__).resolve().parents[1]
    colloquio = (radice / "web/static/js/lex-colloquio.js").read_text(encoding="utf-8")
    assert colloquio.count("speech.rate = 0.94") == 2
    assert "u.rate = 0.94" in (radice / "frontend/src/features/lex/colloquioVocale.ts").read_text(encoding="utf-8")


def test_il_riconoscimento_conosce_i_giorni_e_la_pec():
    """«E lunedì ho tempo?» era sentito «E l'one dio tempo», «PEC» era sentito «peggi» (prova a voce del 25/12/2026)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("motore_voce", "experiments/lex_voice/speech_engine.py")
    motore = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(motore)
    for parola in ("lunedì", "martedì", "domani", "agenda", "PEC"):
        assert parola in motore.LESSICO
    assert "Lunedì ho tempo?" in motore.CONTESTO_DETTATO and "PEC nuove oggi" in motore.CONTESTO_DETTATO


def test_l_articolo_del_giorno_resta_se_non_c_e_la_data():
    from web.services.lex_voce_naturale import date_parlate

    assert "per il sabato" in date_parlate("Lo stesso vale per il sabato.", OGGI)
    assert "il mercoledì 23" not in date_parlate("L'udienza è il 23/12/2026.", OGGI)


def test_le_abbreviazioni_non_prendono_la_maiuscola():
    from web.services.lex_voce_naturale import _maiuscole

    assert _maiuscole("Lo dice l'art. 64 disp. att. c.c. sul reclamo.") == "Lo dice l'art. 64 disp. att. c.c. sul reclamo."


def test_l_etichetta_parte_soggetto_non_si_legge():
    from web.services.lex_voce_naturale import colloquio_parlato

    detto = colloquio_parlato("Deposito note scritte per la causa di prova Parte/soggetto: Mario Rossi, RG 10/2026.", OGGI)
    assert "soggetto:" not in detto and "/" not in detto.replace("10/2026", "")


def test_il_resoconto_dell_agenda_di_lex_ai_si_dice_in_parole():
    """Telefonata del 27/12/2026: «Periodo: domani, domani. Scadenze consultabili: 3 (termini aperti nel periodo)…»."""
    from datetime import date, timedelta

    from web.services.lex_voce_naturale import lex_parlato

    def scritto(periodo, scadenze, impegni, titolo="termini aperti nel periodo"):
        return (f"Periodo: {periodo}.\nScadenze consultabili: {scadenze} ({titolo}).\nImpegni agenda consultabili: {impegni}.\n"
                "Fonti interne: agenda e scadenziario del tenant corrente.")

    domani = f"domani, {OGGI + timedelta(days=1):%d/%m/%Y}"
    assert lex_parlato(scritto(domani, 3, 0), OGGI).startswith("Domani ha tre scadenze aperte e non ha appuntamenti in agenda.")
    assert lex_parlato(scritto(domani, 0, 1), OGGI).startswith("Domani non ha scadenze aperte e ha un appuntamento in agenda.")
    assert lex_parlato(scritto(domani, 0, 0), OGGI).startswith("Domani non ha scadenze aperte né appuntamenti in agenda.")
    assert "ancora aperte" in lex_parlato(scritto("fino al 23/12/2026", 2, 0, "termini aperti già scaduti"), date(2026, 12, 24))
