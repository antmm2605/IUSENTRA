"""Chat e telefono: il documento ufficiale chiesto per estremi che non è nell'archivio locale.

Risponde solo quando la domanda chiede di leggere **un** documento per estremi (norma, pronuncia della Corte
costituzionale, circolare, risoluzione, messaggio, provvedimento del Garante) e quel documento non è negli archivi
locali, oppure c'è perché Lex lo ha già riportato dalla fonte ufficiale. In tutti gli altri casi restituisce None e
la domanda prosegue nel resto di Lex, come prima. Vedi ``lex/ricerca_ufficiale/servizio.py``.
"""
from __future__ import annotations

import logging
import re
from typing import Any

_LOG = logging.getLogger(__name__)
_LUNGHEZZA_MASSIMA = 320
# La domanda chiede di leggere il documento, non un parere né un atto da scrivere.
_LETTURA = re.compile(
    r"\b(?:cosa|che|che\s+cosa)\s+(?:dice|prevede|stabilisce|dispone|ha\s+(?:deciso|detto|stabilito))\b|"
    r"\b(?:testo|leggi(?:mi)?|trova(?:mi)?|cerca(?:mi)?|mostra(?:mi)?|dammi|riporta(?:mi)?|apri|dispositivo|contenuto)\b|"
    r"\bqual\s*(?:è|e')\s+il\s+testo\b", re.I)
_ALTRO_LAVORO = re.compile(r"\b(?:redig\w+|scriv\w+|prepara\w*|bozza|calcola\w*|quanto\s+(?:costa|devo)|parere)\b", re.I)


def _e_una_lettura(domanda: str) -> bool:
    testo = " ".join(str(domanda or "").split())
    if not testo or len(testo) > _LUNGHEZZA_MASSIMA or _ALTRO_LAVORO.search(testo):
        return False
    # Una domanda fatta solo degli estremi («Corte cost. n. 192/2024», «art. 5 reg. (UE) 2024/1689») è una lettura.
    return bool(_LETTURA.search(testo)) or len(testo.split()) <= 12


def fonte_ufficiale_http_payload(question: str) -> dict[str, Any] | None:
    if not _e_una_lettura(question):
        return None
    try:
        from lex.ricerca_ufficiale.servizio import cerca_e_riporta, fonti_della_risposta, testo_risposta

        esito = cerca_e_riporta(question)
        testo = testo_risposta(esito)
    except Exception as exc:  # noqa: BLE001 - nel dubbio la domanda prosegue nel resto di Lex
        _LOG.warning("Ricerca sulla fonte ufficiale non riuscita: %s", type(exc).__name__)
        return None
    if not testo:
        return None
    from lex.formatting.ui_payloads import direct_answer_payload

    fonti = fonti_della_risposta(esito) if esito.con_risposta else []
    payload = direct_answer_payload(question, testo, query_type="fonte_ufficiale", sources=fonti,
                                    citations=[f["title"] for f in fonti], legal_reference_guard_active=True)
    certa = esito.con_risposta
    payload.update({
        "confidence": 0.95 if certa else 0.0,
        "confidence_label": "alta" if certa else "nessuna",
        "confidence_reason": ("Testo letterale letto dalla fonte ufficiale e controllato dalle guardie sulle citazioni."
                              if certa else "Documento non letto: nessun testo riportato."),
        "engine": "Lex — ricerca sulla fonte ufficiale",
        "focus_topic": "fonte_ufficiale",
        "focus_label": "Fonte ufficiale",
        "web_fallback_used": esito.stato not in {"riportata_locale", "in_locale"},
        "official_source_search": {
            "status": esito.stato,
            "source": esito.documento.ente if esito.documento else (esito.richiesta.etichetta_fonte if esito.richiesta else ""),
            # Indirizzi interrogati: costruiti dai soli estremi pubblici, servono a controllare che cosa è uscito.
            "urls": [f"{u['metodo']} {u['url']}" for u in esito.uscite],
            "document": esito.richiesta.etichetta if esito.richiesta else "", "seconds": esito.secondi,
            "imported": esito.importazione.get("esito") == "riportato", "archive": esito.importazione.get("archivio", ""),
            "requests": len(esito.uscite), "removed_terms": esito.parole_tolte,
            "unofficial_pages": [p for p in esito.altre_pagine if not p["ufficiale"]],
        },
    })
    payload["execution_policy"]["summary_label"] = "fonte ufficiale letta direttamente: citazione letterale con URL e data"
    payload["execution_policy"]["allow_web_fallback"] = True
    return payload


__all__ = ["fonte_ufficiale_http_payload"]
