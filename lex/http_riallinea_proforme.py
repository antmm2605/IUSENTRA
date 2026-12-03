"""Applica le impostazioni di fatturazione alle proforme dopo conferma."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:aggiorna|riallinea) (?:tutte )?(?:le )?proforme(?: esistenti)?"
    r"(?: (?:con|alle) (?:le )?impostazioni di fatturazione)?"
    r"|applica (?:le )?impostazioni di fatturazione alle proforme(?: esistenti)?", re.I,
)
_CONFERMA = re.compile(r"conferma riallineamento proforme ([a-f0-9]{24})", re.I)
_AMBITO = "riallinea_proforme"


def riallinea_proforme_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    conferma = _CONFERMA.fullmatch(testo)
    if not conferma and not _RICHIESTA.fullmatch(testo):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Fatturazione IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("admin.configura", "fatturazione.scrivi")):
        return risposta("Sono necessari i permessi di configurazione e di scrittura in fatturazione.")

    from web.services.react_impostazioni_bridge import apply_react_impostazioni_fatturazione_to_proformas

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito, _ = apply_react_impostazioni_fatturazione_to_proformas(
                {"confirm": True}, revisione_attesa=proposta["revisione"],
            )
            conteggi = esito.get("result")
            scheda = _scheda("Riallineamento proforme", [
                ("Aggiornate", conteggi["aggiornate"]), ("Escluse", conteggi["escluse"]), ("Errori", conteggi["errori"]),
            ]) if conteggi is not None else None
            return risposta(esito["message"], scheda)

        anteprima, _ = apply_react_impostazioni_fatturazione_to_proformas({}, anteprima=True)
        if not anteprima["ok"]:
            return risposta(anteprima["message"])
        scheda = _scheda("Proforme esistenti", [
            ("Aggiornabili", anteprima["aggiornabili"]), ("Escluse", anteprima["escluse"]),
        ])
        if not anteprima["aggiornabili"]:
            return risposta("Nessuna proforma da aggiornare.", scheda)

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "revisione": anteprima["revisione"],
        })
        scheda["actions"] = [
            {"label": "Conferma riallineamento proforme", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma riallineamento proforme {nonce}"},
        ]
        return risposta("Verifica il numero di proforme da riallineare prima di applicare le impostazioni dello studio.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Riallineamento proforme da Lex non riuscito")
        return risposta("Il gestionale non ha completato il riallineamento delle proforme.")
