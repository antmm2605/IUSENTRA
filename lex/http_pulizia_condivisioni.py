"""Anteprima e conferma della pulizia nativa delle condivisioni scadute."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "pulizia_condivisioni"
_RICHIESTA = re.compile(r"(?:pulisci|rimuovi) (?:le )?condivisioni scadute(?: dello studio)?[.!?]?", re.I)
_CONFERMA = re.compile(r"conferma pulizia condivisioni ([a-f0-9]{24})[.!?]?", re.I)


def pulizia_condivisioni_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Cartelle condivise IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("utenti.scrivi"):
        return risposta("Il profilo attivo non consente di pulire le condivisioni scadute.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            with FileLock(str(percorso.with_name("registro"))):
                try:
                    dati = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                    return risposta("La conferma non è valida per la sessione attiva.")
                esito = current_app.make_response(
                    current_app.view_functions["api_pulizia_scaduti"](piano_atteso=dati["piano"]),
                ).get_json() or {}
                if esito.get("errore"):
                    return risposta(esito["errore"])
                if "accessi_rimossi" not in esito or "link_rimossi" not in esito:
                    return risposta("Il gestionale non ha confermato l’esito della pulizia.")
                percorso.unlink(missing_ok=True)
            return risposta(
                f"Pulizia completata. Accessi rimossi: {esito['accessi_rimossi']}. Link rimossi: {esito['link_rimossi']}.",
                azioni=[{"label": "Apri Cartelle condivise", "href": "/cartelle-condivise"}],
            )

        registro = current_app.extensions["core_runtime"]["get_condivisioni"]()
        piano = registro.piano_pulizia_scaduti()
        if not any(piano.values()):
            return risposta("Il registro non contiene condivisioni scadute da rimuovere.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"contesto": contesto, "creato": time.time(), "piano": piano})
        return risposta("Verifica i conteggi prima di confermare la pulizia in tutto lo studio.", [
            _scheda("Condivisioni da rimuovere", [
                ("Accessi a cartelle scaduti", str(len(piano["cartelle"]))),
                ("Accessi a fascicoli scaduti", str(len(piano["fascicoli"]))),
                ("Link scaduti o monouso già usati", str(len(piano["link"]))),
            ]),
        ], [{"label": "Conferma pulizia condivisioni", "prompt": f"Conferma pulizia condivisioni {nonce}"}])
    except Exception:
        current_app.logger.exception("Pulizia Lex delle condivisioni scadute non riuscita")
        return risposta("Operazione interrotta. Verifica le condivisioni scadute prima di riprovare.")
