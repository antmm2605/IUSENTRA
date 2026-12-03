"""Impostazioni operative e preferenze del Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "impostazioni_portale_cliente"
_LEGGI = re.compile(r"(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?) (?:le )?impostazioni del Portale Clienti", re.I)
_MODIFICA = re.compile(r"(?:modifica|aggiorna|imposta) (?:le )?impostazioni del Portale Clienti\s+(.+)", re.I | re.S)
_CONFERMA = re.compile(r"conferma impostazioni portale clienti ([a-f0-9]{24})", re.I)
_NUMERI = {
    "durata inviti": ("inviteExpiresDays", "Durata inviti", "giorni"),
    "limite upload": ("maxUploadMb", "Limite per file", "MB"),
}
_FLAG = {
    "notifiche nel portale": ("notifications", "inApp", "Notifiche nel portale"),
    "notifiche email": ("notifications", "email", "Preferenza notifiche email"),
    "notifiche push": ("notifications", "webPush", "Preferenza notifiche push"),
    "videochiamate": ("videoCalls", "enabled", "Preferenza videochiamate"),
    "firma semplice": ("signatures", "simpleEvidence", "Preferenza firma semplice"),
}
_FORNITORI = {
    "fornitore videochiamate": ("videoCalls", "provider", "Fornitore videochiamate"),
    "fornitore firma qualificata": ("signatures", "qualifiedProvider", "Fornitore firma qualificata"),
}


def _modifiche(testo: str) -> tuple[dict, list[dict]]:
    dati = {}
    campi = []
    for valore in re.split(r"[;\n]+", testo):
        valore = valore.strip()
        if not valore:
            continue
        riconosciuto = False
        for comando, (chiave, label, unita) in _NUMERI.items():
            match = re.fullmatch(rf"{comando}\s+(\d+)(?:\s*{unita})?", valore, re.I)
            if not match:
                continue
            numero = int(match[1])
            if numero < 1 or (chiave == "inviteExpiresDays" and numero > 90):
                raise ValueError("Indica una durata inviti da 1 a 90 giorni e un limite di caricamento positivo.")
            if chiave in dati:
                raise ValueError("Indica ogni impostazione una sola volta.")
            dati[chiave] = numero
            campi.append({"label": label, "value": f"{numero} {unita}"})
            riconosciuto = True
            break
        if riconosciuto:
            continue
        for comando, (gruppo, chiave, label) in {**_FLAG, **_FORNITORI}.items():
            match = re.fullmatch(rf"{comando}\s+(.+)", valore, re.I)
            if not match:
                continue
            impostazione = match[1].strip().strip('«»“”"')
            if comando in _FLAG:
                chiave_valore = impostazione.casefold()
                if chiave_valore not in {"attive", "attiva", "disattive", "disattiva", "si", "sì", "no"}:
                    raise ValueError("Per i valori a scelta indica attiva o disattiva.")
                impostazione = chiave_valore in {"attive", "attiva", "si", "sì"}
            if chiave in dati.setdefault(gruppo, {}):
                raise ValueError("Indica ogni impostazione una sola volta.")
            dati[gruppo][chiave] = impostazione
            valore_scheda = ("Attiva" if impostazione else "Disattiva") if isinstance(impostazione, bool) else impostazione
            campi.append({"label": label, "value": valore_scheda})
            riconosciuto = True
            break
        if not riconosciuto:
            raise ValueError("Indica i campi separati da un punto e virgola, ad esempio “Durata inviti 21 giorni” e “Limite upload 40 MB”.")
    return dati, campi


def impostazioni_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    lettura = _LEGGI.fullmatch(testo)
    modifica = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (lettura or modifica or conferma):
        return None

    from flask import g, session
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _features_payload, repository_for_current_request, update_settings_from_payload,
    )

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare le impostazioni del portale.")
    if not lettura and not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare le impostazioni del portale.")

    repo = repository_for_current_request()
    studio = session.get("tenant_slug")
    tenant_id = _current_tenant_id()
    correnti = repo.get_settings(tenant_id)
    url = "/app/portale-clienti/impostazioni"
    if lettura:
        flags = _features_payload()
        valori = (
            ("Durata inviti", f"{correnti['inviteExpiresDays']} giorni"),
            ("Limite per file", f"{correnti['maxUploadMb']} MB"),
            ("Formati consentiti", ", ".join(correnti.get("allowedUploadTypes") or [])),
            ("Videochiamate disponibili", "Sì" if flags.get("routes.appV2.clientPortal.videoCalls") else "No"),
            ("Firma disponibile", "Sì" if flags.get("routes.appV2.clientPortal.signingWorkflow") else "No"),
        )
        campi = [{"label": label, "value": valore} for label, valore in valori if valore]
        for gruppo, chiave, label in _FLAG.values():
            campi.append({"label": label, "value": "Attiva" if correnti[gruppo].get(chiave) else "Disattiva"})
        campi.extend({"label": label, "value": correnti[gruppo].get(chiave) or "Assente"}
                     for gruppo, chiave, label in _FORNITORI.values())
        return risposta("Impostazioni del Portale Clienti.", {
            "type": "client_card", "title": "Impostazioni Portale Clienti", "url": url, "fields": campi,
        })

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio or proposta["tenant"] != tenant_id
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        esito = update_settings_from_payload(proposta["dati"], attese=proposta["attese"])
        if not esito.get("ok"):
            return risposta(str(esito.get("message") or "Impostazioni non salvate."))
        return risposta("Impostazioni del Portale Clienti aggiornate.", {
            "type": "client_card", "title": "Impostazioni Portale Clienti", "url": url,
            "fields": proposta["campi"],
        })

    try:
        dati, campi = _modifiche(modifica[1])
    except ValueError as exc:
        return risposta(str(exc))
    if not dati:
        return risposta("Indica almeno un’impostazione da modificare.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "tenant": tenant_id, "creato": time.time(),
        "dati": dati, "attese": correnti, "campi": campi,
    })
    return risposta("Verifica i valori prima di aggiornare le impostazioni del portale.", {
        "type": "client_card", "title": "Impostazioni Portale Clienti", "url": url,
        "fields": campi,
        "actions": [{"label": "Conferma impostazioni Portale Clienti", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma impostazioni portale clienti {nonce}"}],
    })
