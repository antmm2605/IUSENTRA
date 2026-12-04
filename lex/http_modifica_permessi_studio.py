"""Aggiornamento confermato di un permesso dello studio tramite il servizio Profili."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "aggiornamento_permesso_studio"
_RICHIESTA = re.compile(
    r"(concedi|nega|ripristina) (?:il )?permesso ([a-z0-9_]+(?:\.[a-z0-9_]+)+) all['’]utente ([^\s]{1,160})[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma modifica permesso ([a-f0-9]{24})[.!?]?", re.I)


def _configurazione(voce):
    return [voce.ruolo.value, sorted(voce.permessi_extra), sorted(voce.permessi_negati), bool(voce.attivo)]


def modifica_permessi_studio_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (richiesta or conferma):
        return None

    from flask import current_app, g, request, session
    from pct.auth import PERMESSI, TUTTI_PERMESSI, RuoloUtente
    from web.helpers import get_utenti
    from web.services.react_profili_bridge import update_react_profili_payload

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="modifica_permesso_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Profili IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("utenti.leggi", "utenti.scrivi")):
        return risposta("Il profilo attivo non consente di modificare i permessi degli utenti.")
    contesto = [str(utente.id), session.get("tenant_slug")]

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
                if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                    return risposta("La conferma non è più valida.")
                percorso.unlink()
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            dati = proposta["dati"]

            def verifica_target(voce):
                if _configurazione(voce) != proposta["prima"]:
                    return "I permessi dell’utente sono cambiati. Riapri la proposta per vedere la configurazione corrente."
                if proposta["concede"] and not utente.ha_permesso(proposta["permesso"]):
                    return "Il profilo attivo non possiede più il permesso da concedere."
                return None

            risultato = update_react_profili_payload(
                get_utenti=get_utenti, current_user=utente, payload=dati,
                ip=request.remote_addr or "", verifica_target=verifica_target,
            )
            if not risultato["ok"]:
                return risposta(risultato["message"] + " " + " ".join(risultato["errors"].values()))
            return risposta("Permesso aggiornato.", [{
                "type": "actions", "items": [{
                    "label": "Verifica i permessi dell’utente", "prompt": f"Mostra i permessi personalizzati dell’utente {dati['targetUserId']}",
                }],
            }])

        azione, permesso, riferimento = (value.casefold() for value in richiesta.groups())
        riferimento = riferimento.rstrip(".!?")
        if permesso not in {chiave for _, chiave, _ in TUTTI_PERMESSI}:
            return risposta("Il codice del permesso non è riconosciuto.")
        candidati = [voce for voce in get_utenti().tutti()
                     if voce.ruolo != RuoloUtente.SUPERADMIN and riferimento in {str(voce.id).casefold(), voce.username.casefold()}]
        if len(candidati) != 1:
            return risposta("Indica lo username o l’ID di un solo utente dello studio.")
        voce = candidati[0]
        prima = _configurazione(voce)
        base = permesso in PERMESSI.get(voce.ruolo, [])
        extra, negati = set(prima[1]), set(prima[2])
        extra.discard(permesso)
        negati.discard(permesso)
        if azione == "concedi" and not base:
            extra.add(permesso)
        if azione == "nega" and base:
            negati.add(permesso)
        concesso = azione == "concedi" or (azione == "ripristina" and base)
        concede = concesso and not voce.ha_permesso(permesso)
        if concede and not utente.ha_permesso(permesso):
            return risposta("Puoi concedere soltanto permessi che possiedi.")
        if sorted(extra) == prima[1] and sorted(negati) == prima[2]:
            return risposta("Per questo permesso l’utente ha già la configurazione richiesta.")
        dati = {"targetUserId": voce.id, "extraPermissions": sorted(extra), "deniedPermissions": sorted(negati)}
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "contesto": contesto, "dati": dati,
            "prima": prima, "permesso": permesso, "concede": concede,
        })
        return risposta("Verifica l’effetto prima di confermare la modifica.", [{
            "type": "client_card", "title": voce.username,
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("ID utente", voce.id), ("Permesso", permesso), ("Operazione", azione.capitalize()),
                ("Effetto", "Concesso" if concesso else "Non concesso"),
            )],
        }, {
            "type": "actions", "items": [{
                "label": "Conferma modifica permesso", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma modifica permesso {nonce}",
            }],
        }])
    except Exception:
        current_app.logger.exception("Modifica dei permessi tramite Lex non riuscita")
        return risposta("Verifica l’esito nella scheda Profili e Permessi.")
