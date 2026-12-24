"""Conversazione naturale di Lex parla (24/12/2026, richiesta dell'avvocato: «come se parlassi con una persona»).

Il modello piccolo dello studio capisce la frase e la riformula a voce; i dati li legge sempre il software.
Le guardie impediscono che la voce dica numeri, date o nomi che i dati non contengono.
"""
from __future__ import annotations

import pytest

from web.services import lex_colloquio_naturale as naturale


@pytest.fixture
def modello(monkeypatch):
    risposte = []
    chiamate = []

    def finto(messaggi, *, massimo, attesa):
        chiamate.append(messaggi)
        return risposte.pop(0) if risposte else None

    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "_chiama", finto)
    return risposte, chiamate


DATI = ("La prossima settimana ha 1 udienza e 1 scadenza. Lunedì 28 alle 09:30, udienza RG 101/2026, Tribunale di "
        "Torino. Giovedì 31, scade deposito memoria nella pratica Rossi contro Bianchi, termine perentorio.")


def test_la_voce_riformulata_si_usa_se_dice_solo_i_dati(modello):
    risposte, chiamate = modello
    risposte.append("Allora, la prossima settimana ha un'udienza lunedì 28 alle 09:30 a Torino, RG 101/2026. "
                    "Poi giovedì 31 scade la memoria nella causa Rossi contro Bianchi: è un termine perentorio. "
                    "Vuole che gliela apra?")
    voce = naturale.parla("che impegni ho la prossima settimana", DATI, [])
    assert voce.startswith("Allora, la prossima settimana")
    assert "Rossi contro Bianchi" in voce
    sistema = chiamate[0][0]["content"]
    assert "non aggiungere" in sistema.lower() and "segretaria" in sistema.lower()


@pytest.mark.parametrize("inventata", [
    "La prossima settimana ha un'udienza lunedì 29 alle 09:30.",           # giorno diverso
    "Lunedì 28 alle 10:00 ha l'udienza a Torino.",                          # orario diverso
    "Giovedì 31 scade la memoria nella causa Verdi contro Bianchi.",        # nome che non c'è
    "Ha l'udienza RG 101/2025 lunedì 28.",                                  # anno di ruolo diverso
])
def test_la_voce_che_inventa_un_dato_si_scarta(modello, inventata):
    risposte, _ = modello
    risposte.append(inventata)
    assert naturale.parla("che impegni ho la prossima settimana", DATI, []) is None


def test_la_voce_che_perde_il_termine_perentorio_si_scarta(modello):
    risposte, _ = modello
    risposte.append("Lunedì 28 alle 09:30 udienza a Torino, RG 101/2026; giovedì 31 la memoria Rossi contro Bianchi.")
    assert naturale.parla("che impegni ho la prossima settimana", DATI, []) is None


def test_senza_modello_o_spento_non_si_cambia_nulla(monkeypatch):
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    assert naturale.parla("che impegni ho", DATI, []) is None
    assert naturale.capisci("mi dici cosa c'è lunedì", []) is None


def test_modello_che_non_risponde_lascia_la_risposta_dei_dati(modello):
    assert naturale.parla("che impegni ho la prossima settimana", DATI, []) is None


@pytest.mark.parametrize("detto, canonica", [
    ("ehi mi ricordi un po' cosa devo fare la settimana dopo", "impegni la prossima settimana"),
    ("tirami fuori i dati di Rossi Mario", "anagrafica del cliente Rossi Mario"),
    ("ci sono pec nuove?", "pec non lette di oggi"),
])
def test_la_frase_libera_diventa_una_richiesta_che_il_software_capisce(modello, detto, canonica):
    risposte, _ = modello
    risposte.append(canonica)
    assert naturale.capisci(detto, []) == canonica


@pytest.mark.parametrize("uscita", [
    "anagrafica del cliente Verdi Giuseppe",       # nome che l'avvocato non ha detto
    "elimina la scadenza di lunedì",               # un'operazione: mai dalla riformulazione
    "NESSUNA",                                     # il modello non ha capito
    "x" * 300,                                     # risposta non pertinente
])
def test_la_riformulazione_non_inventa_nomi_ne_ordini(modello, uscita):
    risposte, _ = modello
    risposte.append(uscita)
    assert naturale.capisci("tirami fuori i dati di Rossi Mario", []) is None


def test_la_riformulazione_usa_la_conversazione_per_i_seguiti(modello):
    risposte, chiamate = modello
    risposte.append("impegni di domani")
    storia = [["che impegni ho oggi", "Oggi ha 1 udienza alle 9."]]
    assert naturale.capisci("e domani?", storia) == "impegni di domani"
    testo = " ".join(m["content"] for m in chiamate[0])
    assert "che impegni ho oggi" in testo and "e domani?" in testo


# ------------------------------------------------------------------ nel colloquio completo
from types import SimpleNamespace  # noqa: E402

from flask import Flask, g  # noqa: E402

from web.services import lex_colloquio_studio as studio  # noqa: E402


@pytest.fixture
def chiamata(monkeypatch):
    app = Flask(__name__)
    app.testing = True
    app.secret_key = "x" * 48
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(id="u1")
        yield


def test_frase_libera_capita_dal_modello_e_letta_dal_colloquio(chiamata, modello):
    risposte, chiamate = modello
    risposte += ["impegni della prossima settimana", None]
    esito = studio.dialogue("ehi, come sono messo nei giorni a venire?", "")
    assert esito["text"] == "La prossima settimana è libero: nessuna udienza, nessun appuntamento e nessuna scadenza."
    assert len(chiamate) == 2  # una per capire, una per parlare


def test_la_voce_naturale_sostituisce_solo_il_parlato(chiamata, modello):
    risposte, _ = modello
    risposte.append("Ottime notizie: la prossima settimana è libero, nessuna udienza né scadenza. Le serve altro?")
    esito = studio.dialogue("che impegni ho la prossima settimana", "")
    assert esito["text"].startswith("La prossima settimana è libero")
    assert "Le serve altro?" in esito["voice"]


def test_riformulazione_che_non_porta_a_nulla_non_gira_in_tondo(chiamata, modello):
    risposte, chiamate = modello
    risposte += ["argomento sconosciuto"]
    studio.dialogue("raccontami una barzelletta", "")
    assert len([c for c in chiamate if "Trasforma" in c[0]["content"]]) == 1


def test_nome_e_cognome_inventati_a_inizio_frase_si_scartano(modello):
    risposte, _ = modello
    risposte.append("Verdi Giuseppe ha l'udienza lunedì 28 alle 09:30, RG 101/2026, termine perentorio giovedì 31.")
    assert naturale.parla("che impegni ho la prossima settimana", DATI, []) is None


def test_la_voce_che_salta_un_elemento_dei_dati_si_scarta(modello):
    """L'avvocato vuole sentire tutto il dettaglio (24/12/2026): un'udienza taciuta non è una sintesi accettabile."""
    risposte, _ = modello
    risposte.append("Giovedì 31 scade la memoria nella causa Rossi contro Bianchi: è un termine perentorio.")
    assert naturale.parla("che impegni ho la prossima settimana", DATI, []) is None


def test_il_seguito_senza_argomento_si_fa_capire_al_modello_anche_dopo_un_turno(chiamata, modello):
    risposte, chiamate = modello
    risposte += ["impegni di domani", None]
    esito = studio.dialogue("e domani cosa ho?", "")
    assert esito["text"].startswith("Domani è libero")


@pytest.mark.parametrize("sentito, detto", [
    ("Mi leggi la grafica di Mario Rossi?", "Mi leggi l'anagrafica di Mario Rossi?"),
    ("E domani cosa o?", "E domani cosa ho?"),
    ("La grafica è bella", "La grafica è bella"),          # «grafica» vera resta
    ("o domani o lunedì", "o domani o lunedì"),
])
def test_parole_sentite_male_nella_chiamata_si_correggono(sentito, detto):
    from lex.voce_giuridica.comandi_detti import comandi_da_parlato

    assert comandi_da_parlato(sentito) == detto


def test_per_ora_e_tutto_chiude_la_chiamata_con_un_saluto(chiamata, monkeypatch):
    monkeypatch.setattr(studio, "ponte_attivo", lambda: True)
    monkeypatch.setattr(naturale, "attivo", lambda: False)
    esito = studio.dialogue("Grazie, per ora è tutto.", "")
    assert esito["text"].startswith("A dopo") and esito.get("pause_voice") is True


def test_la_maiuscola_iniziale_della_richiesta_non_e_un_nome(modello):
    risposte, _ = modello
    risposte.append("Impegni della prossima settimana.")
    assert naturale.capisci("senti, mi ricordi cosa devo fare la settimana dopo?", []) == "impegni della prossima settimana"


@pytest.mark.parametrize("detto, correzione", [
    ("Aspetta, e domani invece?", False),
    ("mi leggi l'anagrafica di Mario Rossi", False),
    ("No, intendevo la prossima udienza", True),
    ("RG 73 del 2096", True),
    ("scusi, volevo sapere l'ora del deposito", True),
])
def test_chi_interrompe_lex_corregge_o_chiede_altro(detto, correzione):
    assert bool(studio._e_correzione(detto)) is correzione


def test_domanda_nuova_che_interrompe_lex_ha_risposta(chiamata, modello):
    risposte, _ = modello
    risposte += ["impegni di domani", None]
    esito = studio.dialogue("Aspetta, e domani invece?", "", interrupted="che impegni ho la prossima settimana")
    assert esito["text"].startswith("Domani è libero")
