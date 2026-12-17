"""Ponte tra il colloquio vocale e il motore completo di Lex AI.

Il colloquio (``lex_colloquio_studio``) risponde da sé, in sola lettura, su agenda, udienze, PEC,
scadenze, depositi, fascicoli, clienti e atti. Tutto il resto del gestionale lo conosce Lex AI
(``/api/assistente/chat``): quando il colloquio non riconosce l'argomento, la domanda passa a Lex AI
con lo stesso utente, lo stesso studio, gli stessi permessi, le stesse guardie anti-invenzione e gli
stessi limiti di tempo della chat (``lex.limite_tempo.con_limite``). Le operazioni che modificano
dati restano soggette alle conferme esplicite del motore di Lex AI: il ponte non ne aggiunge né
ne toglie.

Base normativa: nessuna funzione nuova; il ponte espone a voce le funzioni già governate di Lex
(principio delle fonti certe, ``lex/guards``).
"""
from __future__ import annotations

import json
from typing import Any

from flask import current_app, g, has_request_context

from web.services.lex_voce_naturale import lex_parlato, testo_pulito

STORIA_TURNI = 3
STORIA_CARATTERI = 220
RISPOSTA_SCRITTA_MASSIMA = 1400
_servizio = None


def attivo() -> bool:
    """Il ponte è spento nei test unitari del colloquio, che verificano le sue risposte da sole."""
    if not has_request_context():
        return False
    valore = current_app.config.get("LEX_COLLOQUIO_PONTE_LEX_AI")
    return bool(valore) if valore is not None else not current_app.testing


def _lex():
    global _servizio
    if _servizio is None:
        from lex.runtime_dependencies import build_runtime_lex_dependencies
        from lex.service import LexService

        _servizio = LexService(dependency_factory=build_runtime_lex_dependencies)
    return _servizio


def aggiorna_storia(stato: dict[str, Any], domanda: str, risposta: str) -> None:
    """Ultimi turni del colloquio, brevi, nel contesto firmato: servono a Lex AI per i seguiti («e domani?»)."""
    storia = list(stato.get("storia") or [])[-(STORIA_TURNI - 1):]
    storia.append([domanda[:STORIA_CARATTERI], risposta[:STORIA_CARATTERI]])
    stato["storia"] = storia


def _messaggi(storia: list, domanda: str) -> list[dict[str, str]]:
    messaggi: list[dict[str, str]] = []
    for turno in storia[-STORIA_TURNI:]:
        if isinstance(turno, (list, tuple)) and len(turno) == 2:
            messaggi += [{"role": "user", "content": str(turno[0])}, {"role": "assistant", "content": str(turno[1])}]
    return messaggi + [{"role": "user", "content": domanda}]


def leggi_risposta(corpo: str) -> str:
    """Testo finale di una risposta della chat di Lex (flusso SSE o JSON)."""
    corpo = corpo or ""
    if "data:" not in corpo:
        try:
            dati = json.loads(corpo)
        except ValueError:
            return ""
        return str(dati.get("answer") or dati.get("risposta") or "") if isinstance(dati, dict) else ""
    testo, finale = "", ""
    for riga in corpo.splitlines():
        if not riga.startswith("data: "):
            continue
        grezzo = riga[6:].strip()
        if grezzo == "[DONE]":
            continue
        try:
            dato = json.loads(grezzo)
        except ValueError:
            continue
        if not isinstance(dato, dict):
            continue
        if dato.get("token"):
            testo += str(dato["token"])
        elif isinstance(dato.get("payload"), dict) and dato["payload"].get("answer"):
            finale = str(dato["payload"]["answer"])
        elif dato.get("errore"):
            finale = finale or "Non sono riuscito a completare la richiesta: " + str(dato["errore"])
    return finale or testo


def chiedi_a_lex(domanda: str, stato: dict[str, Any], aperto: str = "") -> tuple[str, str, str]:
    """Pone la domanda a Lex AI. Restituisce (testo scritto, testo parlato, fonte)."""
    from lex.limite_tempo import con_limite, limita_cronologia_chat

    utente, studio = g.get("utente_corrente"), g.get("studio_corrente")
    dati = limita_cronologia_chat({
        "question": domanda,
        "messages": _messaggi(stato.get("storia") or [], domanda),
        "session_id": "colloquio-" + str(getattr(utente, "id", "") or ""),
        "fascicolo_id": aperto or str(stato.get("case") or ""),
        "context_label": "Colloquio vocale",
        "page_context": "colloquio vocale",
        "mode": "general",
        "page_section": "colloquio vocale",
    })
    chiave = str(getattr(utente, "id", "") or "colloquio")
    risposta = con_limite(lambda: _lex().chat(user=utente, studio=studio, data=dati), chiave=chiave, dati=dati)
    corpo = risposta.get_data(as_text=True) if hasattr(risposta, "get_data") else str(risposta or "")
    grezzo = leggi_risposta(corpo).strip()
    if not grezzo:
        return ("Non sono riuscito a ottenere una risposta. Può riformulare la domanda?",
                "Non sono riuscito a ottenere una risposta. Può riformulare la domanda?", "")
    scritto = testo_pulito(grezzo)
    if len(scritto) > RISPOSTA_SCRITTA_MASSIMA:
        scritto = scritto[:RISPOSTA_SCRITTA_MASSIMA].rsplit(" ", 1)[0] + "… (risposta completa in Lex AI)"
    return scritto, lex_parlato(grezzo), "Lex AI"
