"""Domande di vita quotidiana nella chiamata con Lex (prova dell'avvocato del 25/12/2026, scelta «risposta onesta»).

«Domani vado al lavaggio a lavare la macchina: a piedi o in macchina?» finiva a Lex AI: con «domani» leggeva un
resoconto tecnico dell'agenda («Periodo: domani, domani. Scadenze consultabili: 0…»), senza «domani» dopo 60 secondi
diceva di non aver finito. Una persona risponde subito: su questo non saprei aiutarla; e se la domanda nomina un
giorno, dice cosa c'è in agenda quel giorno. Nessun testo inventato: le frasi sono fisse, i dati sono del colloquio.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from lex.ambito_domande import estranea_allo_studio, tocca_diritto_o_studio
from tests.test_lex_segretaria_capacita import chiamata  # noqa: F401
from web.services import lex_colloquio_naturale as naturale
from web.services import lex_colloquio_ponte as ponte
from web.services import lex_colloquio_studio as studio

LAVAGGIO = "Domani vado al lavaggio a lavare la macchina, come mi conviene andare, a piedi o in macchina?"
ONESTA = "Su questo non saprei aiutarla, Avvocato"


@pytest.fixture
def agenda_vuota(monkeypatch):
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])


@pytest.fixture
def senza_lex_ai(monkeypatch):
    monkeypatch.setattr(ponte, "risposta_di_lex", lambda *a, **k: pytest.fail("la vita di tutti i giorni non va a Lex AI"))


@pytest.fixture
def modello(monkeypatch):
    """Il modello locale acceso, con la risposta che il test gli fa dare; la riformulazione resta spenta."""
    detta = {"valore": "NESSUNA"}
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "parla", lambda *a, **k: None)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: detta["valore"])
    return detta


# ------------------------------------------------------------------ regole senza modello (chat e voce)
@pytest.mark.parametrize("domanda", [
    LAVAGGIO,
    "Come mi conviene andare al lavaggio, a piedi o in macchina?",
    "Devo portare il cane dal veterinario, ci vado a piedi o in macchina?",
    "Domani vado in palestra la mattina o la sera?",
    "Chi ha vinto la partita ieri sera?",
    "Qual è la capitale della Francia?",
    "Che regalo faccio a mia moglie per l'anniversario?",
])
def test_vita_di_tutti_i_giorni_riconosciuta_senza_modello(domanda):
    assert estranea_allo_studio(domanda)


@pytest.mark.parametrize("domanda", [
    "Durante le vacanze estive i termini processuali si sospendono?",
    "Come apro una partita IVA?",
    "Ho preso una multa andando al lavaggio, posso fare ricorso?",
    "Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?",
    "Il vicino ha costruito un muro sul mio terreno, cosa posso fare?",
    "Il condominio può vietarmi di tenere il cane?",
    "Qual è il capitale sociale della società Beta?",
    "Domani ho un appuntamento dal meccanico, a che ora?",
])
def test_diritto_o_studio_non_e_mai_vita_quotidiana(domanda):
    assert not estranea_allo_studio(domanda)
    assert tocca_diritto_o_studio(domanda)


def test_la_chat_usa_le_stesse_regole():
    from lex.http_guida_software import fuori_ambito_http_payload

    assert fuori_ambito_http_payload("Chi ha vinto la partita ieri sera?") is not None
    assert fuori_ambito_http_payload("Durante le vacanze estive i termini processuali si sospendono?") is None


# ------------------------------------------------------------------ il modello locale
def test_il_modello_dice_fuori_per_la_vita_quotidiana(modello):
    modello["valore"] = "FUORI"
    assert naturale.capisci("Dove posso comprare un caricabatterie per il telefono?", []) == naturale.FUORI_AMBITO


def test_fuori_del_modello_non_vale_su_una_domanda_di_diritto(modello):
    modello["valore"] = "FUORI"
    assert naturale.capisci("Il condominio può vietarmi di tenere il cane?", []) is None


def test_una_domanda_di_diritto_non_diventa_la_posta_del_giorno(modello):
    """Il modello rispondeva «pec non lette di oggi» a «incidente… danni» e «multa… ricorso» (prova del 25/12/2026)."""
    modello["valore"] = "pec non lette di oggi"
    assert naturale.capisci("Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?", []) is None
    assert naturale.capisci("Mi è arrivato qualcosa dalla cancelleria oggi?", []) == "pec non lette di oggi"
    modello["valore"] = "pec ricevute ieri"
    assert naturale.capisci("E di ieri cosa c'era?", [["Ci sono PEC nuove oggi?", "No."]]) == "pec ricevute ieri"


# ------------------------------------------------------------------ la chiamata
def test_lavaggio_domani_risposta_onesta_con_l_agenda_del_giorno(chiamata, monkeypatch, agenda_vuota, senza_lex_ai):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    risposta = chiamata.dico(LAVAGGIO)
    assert risposta["text"].startswith(f"{ONESTA}. Le posso dire però che domani è libero"), risposta["text"]
    assert risposta["voice"].startswith(f"{ONESTA}. Le posso dire però che domani"), risposta["voice"]
    assert chiamata.dico("me lo ripeti?")["text"] == risposta["text"]


def test_senza_giorno_dice_cosa_segue(chiamata, monkeypatch, agenda_vuota, senza_lex_ai):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    risposta = chiamata.dico("Come mi conviene andare al lavaggio a lavare la macchina, a piedi o in macchina?")
    assert risposta["text"] == f"{ONESTA}: io seguo l'agenda, le pratiche e la posta dello studio."
    assert risposta["voice"] == risposta["text"]


def test_vita_quotidiana_evidente_non_chiede_al_modello(chiamata, monkeypatch, agenda_vuota, senza_lex_ai):
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "parla", lambda *a, **k: None)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: pytest.fail("la regola basta, il modello non serve"))
    assert chiamata.dico("Chi ha vinto la partita ieri sera?")["text"].startswith(ONESTA)


def test_vita_quotidiana_riconosciuta_dal_modello(chiamata, modello, agenda_vuota, senza_lex_ai):
    modello["valore"] = "FUORI"
    risposta = chiamata.dico("Dove posso comprare un caricabatterie per il telefono?")
    assert risposta["text"] == f"{ONESTA}: io seguo l'agenda, le pratiche e la posta dello studio."


def test_ho_tempo_resta_una_domanda_di_agenda_anche_se_il_modello_dice_fuori(chiamata, modello, agenda_vuota, senza_lex_ai):
    modello["valore"] = "FUORI"
    assert chiamata.dico("Domani ho tempo per andare dal meccanico?")["text"].startswith("Sì, domani non ha impegni")


def test_domanda_di_diritto_va_ancora_a_lex_ai(chiamata, modello, agenda_vuota):
    modello["valore"] = "FUORI"
    risposta = chiamata.dico("Il condominio può vietarmi di tenere il cane?")
    assert ONESTA not in risposta["text"]


def test_agenda_del_giorno_con_una_scadenza(chiamata, monkeypatch, senza_lex_ai):
    oggi = datetime.now(studio.db.ROME).date()
    lunedi = oggi + timedelta(days=-oggi.weekday() % 7)  # di lunedì «lunedì» è oggi
    scadenza = SimpleNamespace(titolo="Appello (termine breve)", perentorio=True, id_fascicolo="")
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [(lunedi, scadenza)])
    testo = chiamata.dico("Lunedì vado in palestra la mattina o la sera?")["text"]
    assert testo.startswith(f"{ONESTA}. Le posso dire però che {studio._giorno_parlato(lunedi, oggi)} ha 1 scadenza."), testo


def test_senza_permesso_dell_agenda_resta_la_frase_onesta(chiamata, monkeypatch, senza_lex_ai):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    monkeypatch.setattr(studio.db, "allowed", lambda permesso: permesso not in {"agenda.leggi", "scadenziario.leggi"})
    risposta = chiamata.dico(LAVAGGIO)
    assert risposta["text"] == f"{ONESTA}: io seguo l'agenda, le pratiche e la posta dello studio."


# ------------------------------------------------------------------ saluto a chiamata avviata (giro h11 del 25/12/2026)
def test_dopo_il_saluto_d_apertura_il_cognome_non_si_ripete(chiamata, monkeypatch):
    """Prova a voce h11: all'apertura «Buonasera, Avvocato Rossi…», poi al «Buonasera» dell'avvocato di nuovo
    «Buonasera, Avvocato Rossi. Mi dica pure.»: il primo turno non sapeva che il saluto era già stato detto."""
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    apertura = chiamata.dico("Apertura della chiamata", apertura=True)
    assert "Avvocato Bianchi" in apertura["text"]
    risposta = chiamata.dico("Buonasera")
    assert "Bianchi" not in risposta["text"] and risposta["text"].endswith("Avvocato. Mi dica pure."), risposta["text"]


def test_senza_saluto_d_apertura_il_primo_saluto_dice_il_cognome(chiamata, monkeypatch):
    """Se il saluto d'apertura non è arrivato (rete), Lex saluta per esteso alla prima occasione, una volta."""
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    assert chiamata.dico("Buonasera")["text"].endswith("Avvocato Bianchi. Mi dica pure.")
    assert chiamata.dico("Buonasera")["text"].endswith("Avvocato. Mi dica pure.")


# ------------------------------------------------------------------ pausa lunga a chiamata aperta
@pytest.fixture
def richiesta(chiamata):
    from flask import g

    with chiamata.app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="avv", username="avv", nome_completo="Mario Bianchi", ruolo="AVVOCATO",
                                            ha_permesso=lambda permesso: True)
        g.tenant = SimpleNamespace(id="studio", slug="studio")
        yield


def _contesto_di_un_ora_fa(stato, monkeypatch):
    import itsdangerous.timed as timed

    adesso = timed.time.time()
    with monkeypatch.context() as m:
        m.setattr(timed.time, "time", lambda: adesso - 3600)
        return studio.context_signer().dumps(stato)


def test_dopo_una_pausa_lunga_la_chiamata_riprende(richiesta, monkeypatch):
    """Il browser smette di ascoltare dopo un minuto, ma la chiamata resta aperta: dopo un quarto d'ora la domanda
    riceveva «Il contesto è scaduto. Indica di nuovo il cliente o il fascicolo.», senza risposta e con il tu."""
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    vecchio = _contesto_di_un_ora_fa({"salutato": True, "storia": [["Che impegni ho oggi?", "Nessuno."]]}, monkeypatch)
    assert studio.dialogue("Buonasera", vecchio)["text"].endswith(", Avvocato. Mi dica pure.")


def test_dopo_una_pausa_lunga_una_conferma_in_sospeso_non_vale_piu(richiesta, monkeypatch):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    vecchio = _contesto_di_un_ora_fa({"salutato": True, "conferma_lex": {"prompt": "crea"}}, monkeypatch)
    risposta = studio.dialogue("sì, confermo", vecchio)
    assert risposta["text"] == "È passato troppo tempo e ho annullato quello che era in sospeso. Mi ripete la richiesta?"
    assert risposta["context"] == ""


def test_contesto_non_valido_riparte_da_capo(richiesta, monkeypatch):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    assert studio.dialogue("Buonasera", "non-firmato")["text"].endswith(", Avvocato. Mi dica pure.")


# ------------------------------------------------------------------ voce delle risposte di Lex AI (prova del 25/12/2026)
CHIARIMENTO = ("**Se il caso riguarda opposizione al verbale del codice della strada**\n\n"
               "Questi riferimenti sono pertinenti all'ipotesi. La scelta del rimedio richiede la conferma della "
               "fattispecie.\n- Normattiva — art. 201 d.lgs. 285/1992 (codice della strada): https://www.normattiva.it/x\n\n"
               "**Alternative da verificare**\n\n"
               "Intende opposizione al verbale del codice della strada o ricorso al Prefetto contro il verbale?")


def test_voce_del_chiarimento_senza_titoli_ne_riferimenti_scritti():
    """«Ho preso una multa, posso fare ricorso?»: a voce «…del codice della strada Questi riferimenti sono pertinenti
    all'ipotesi. … Normattiva — art. 201 d.lgs. 285/1992 (codice della strada): Intende…?»."""
    from web.services.lex_voce_naturale import lex_parlato

    voce = lex_parlato(CHIARIMENTO, domanda="Ho preso una multa per eccesso di velocità, posso fare ricorso?")
    assert voce == ("La scelta del rimedio richiede la conferma della fattispecie. Intende opposizione al verbale del "
                    "codice della strada o ricorso al Prefetto contro il verbale?"), voce


def test_righe_senza_punto_si_dicono_come_frasi_separate():
    from web.services.lex_voce_naturale import lex_parlato

    voce = lex_parlato("Termine per l'appello\nIl termine breve è di trenta giorni dalla notifica della sentenza.")
    assert voce.startswith("Termine per l'appello. Il termine breve"), voce


# ------------------------------------------------------------------ domanda di diritto con «il mio cliente» senza nome
def test_questione_giuridica_detta_con_parole_comuni():
    from lex.ambito_domande import questione_giuridica

    assert questione_giuridica("Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?")
    assert questione_giuridica("Ho preso una multa per eccesso di velocità, posso fare ricorso?")
    assert not questione_giuridica("Mi serve l'indirizzo del cliente")
    assert not questione_giuridica("Dove posso comprare un caricabatterie per il telefono?")


def test_il_mio_cliente_senza_nome_con_una_questione_di_diritto_va_a_lex_ai(chiamata, monkeypatch, agenda_vuota):
    """Prova del 25/12/2026: «Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?» riceveva
    «Non trovo un cliente con questo nominativo. Può precisare nome e cognome?»."""
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    risposta = chiamata.dico("Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?")
    assert risposta["text"] == "Risposta di Lex AI." and risposta["source"] == "Lex AI", risposta


def test_il_cliente_senza_nome_per_un_dato_dello_studio_resta_una_domanda_sul_cliente(chiamata, monkeypatch, agenda_vuota,
                                                                                        senza_lex_ai):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    assert "Lex AI" not in chiamata.dico("Mi serve l'indirizzo del cliente")["text"]


def test_questione_di_diritto_senza_nome_non_passa_dal_modello(chiamata, monkeypatch, agenda_vuota):
    """La riformulazione del modello potrebbe portarla altrove («impegni di domani»): va subito a Lex AI."""
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "parla", lambda *a, **k: None)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: pytest.fail("domanda di diritto: niente modello"))
    risposta = chiamata.dico("Il mio cliente ha avuto un incidente con la macchina, a chi chiede i danni?")
    assert risposta["source"] == "Lex AI", risposta


# ------------------------------------------------------------------ acquisti, anche con il modello sospeso
# Prova a voce del 26/12/2026: con il modello della voce fuori dalla scheda video (lo aveva spinto fuori Lex AI col
# modello grande) «Dove posso comprare un caricabatterie per il telefono?» cercava i recapiti di un cliente.
@pytest.mark.parametrize("frase", [
    "Dove posso comprare un caricabatterie per il telefono?",
    "Dove posso comprare un carico a batteria per il telefono?",
    "Dove si compra un ombrello?",
    "Dove posso trovare un negozio di scarpe aperto?",
])
def test_acquisti_quotidiani_sono_fuori_dallo_studio(frase):
    assert estranea_allo_studio(frase)


@pytest.mark.parametrize("frase", [
    "Ho comprato un telefono difettoso, posso restituirlo?",
    "Il negozio non mi vuole cambiare il caricabatterie in garanzia",
    "Dove posso comprare il contributo unificato per il ricorso?",
])
def test_acquisti_con_una_questione_di_diritto_restano_dello_studio(frase):
    assert not estranea_allo_studio(frase)


def test_caricabatterie_senza_modello_risposta_onesta(chiamata, agenda_vuota, senza_lex_ai, monkeypatch):
    monkeypatch.setattr(naturale, "capisci", lambda *a, **k: None)  # modello della voce non disponibile
    risposta = chiamata.dico("Dove posso comprare un caricabatterie per il telefono?")
    assert risposta["text"].startswith(ONESTA)


@pytest.mark.parametrize("detto", ("Sono caduta sulle scale bagnate del supermercato.", "Il vicino ha tagliato il mio albero.",
                                   "Il mio capo non mi paga da due mesi."))
def test_un_fatto_raccontato_non_diventa_gli_impegni_di_oggi(modello, detto):
    """Telefonata del 28/12/2026: con il servizio dei significati occupato il modello proponeva «impegni di oggi» e Lex
    leggeva scadenze e PEC a chi raccontava una caduta."""
    modello["valore"] = "impegni di oggi"
    assert naturale.capisci(detto, [("Che impegni ho domani?", "")]) is None


@pytest.mark.parametrize("detto", ("Che cosa ho in programma?", "Mi ricordi che cosa devo fare?", "E dopo?", "Come sono messo?",
                                   "Ho qualcosa giovedì mattina?", "Sono libero nel pomeriggio?", "Chi devo incontrare?"))
def test_la_giornata_detta_con_parole_libere_resta_agenda(modello, detto):
    modello["valore"] = "impegni di oggi"
    assert naturale.capisci(detto, []) == "impegni di oggi"


def test_la_caduta_di_chi_parla_e_un_fatto_con_la_sua_regola(monkeypatch):
    from lex import ambito_domande

    monkeypatch.setattr("lex.harness.decisione.decidi", lambda _: None)  # servizio dei significati muto
    assert ambito_domande.storia_con_una_regola("Sono caduta sulle scale bagnate del supermercato.")
