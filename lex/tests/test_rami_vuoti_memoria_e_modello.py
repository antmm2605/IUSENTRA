"""Rami di confine della memoria di conversazione, dell'intento sociale e degli errori del modello locale.

Una richiesta senza testo né messaggi non deve rompere la catena; un circuito aperto verso Ollama si dichiara
«non raggiungibile», come la connessione caduta, e non come errore generico.
"""
from __future__ import annotations

from lex.memory.conversation_state import resolve_current_and_previous_user_messages
from lex.memory.social_intent import resolve_social_and_operational_intent
from lex.providers.ollama_provider import _model_error_kind


def test_richiesta_senza_domanda_ne_messaggi_resta_vuota():
    corrente, precedente, storico = resolve_current_and_previous_user_messages(explicit_question="  ", messages=None)
    assert (corrente, precedente, storico) == ("", "", [])


def test_solo_messaggi_dell_assistente_non_inventano_una_domanda():
    messaggi: list[dict[str, object]] = [{"role": "assistant", "content": "Buongiorno avvocato."}]
    corrente, precedente, storico = resolve_current_and_previous_user_messages(explicit_question="", messages=messaggi)
    assert corrente == "" and precedente == ""
    assert storico == messaggi


def test_testo_vuoto_non_ha_intento():
    esito = resolve_social_and_operational_intent("   ", previous_user_text="ciao")
    assert esito.raw_text == ""
    assert esito.normalized_text == ""


class CircuitOpenError(Exception):
    pass


def test_circuito_aperto_e_modello_non_raggiungibile():
    assert _model_error_kind(CircuitOpenError("aperto")) == "non_raggiungibile"
    assert _model_error_kind(ValueError("altro")) == "errore"
    assert _model_error_kind(None) == "errore"
