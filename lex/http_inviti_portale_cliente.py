"""Consultazione, creazione e revoca confermata degli inviti del Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_AMBITO = "inviti_portale_cliente"
_LEGGI = re.compile(r"(?:mostra(?:mi)?|elenca(?:mi)?|leggi(?:mi)?) (?:gli )?inviti (?:del|al) portale del cliente\s+(.+)", re.I)
_CREA = re.compile(
    r"(?:crea|predisponi|genera) (?:un |l['’])?invito al portale (?:del|per il) cliente\s+([^;\n]+)"
    r"\s*[;\n]\s*fascicolo\s+([^;\n]+?)(?:\s*[;\n]\s*(?:validita|validità|durata)\s+(\d{1,3})\s+giorni)?",
    re.I,
)
_REVOCA = re.compile(r"revoca (?:l['’])?invito (?:del|al) portale (?:id )?([a-z0-9_-]+)", re.I)
_CONFERMA = re.compile(r"conferma (creazione|revoca) invito portale ([a-f0-9]{24})", re.I)


def inviti_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    lettura = _LEGGI.fullmatch(testo)
    creazione = _CREA.fullmatch(testo)
    revoca = _REVOCA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (lettura or creazione or revoca or conferma):
        return None

    from flask import current_app, g, session
    from pct.client_portal import ClientPortalError
    from pct.condivisione import RuoloCondivisione
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _invite_valid, _iso_to_rome_label,
        create_invite_from_payload, repository_for_current_request, revoke_invite,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(perm) for perm in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare gli inviti del portale.")
    if not lettura and not utente.ha_permesso("clienti.scrivi"):
        return risposta("Il profilo attivo non consente di gestire gli inviti del portale.")

    gestore = get_clienti()
    fascicoli = get_fascicoli()
    studio = session.get("tenant_slug")
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    runtime = current_app.extensions.get("core_runtime") or {}
    scrivibile = runtime.get("cliente_accessibile")
    invito = None
    azione = "revoca" if revoca else "creazione"
    if conferma:
        azione = conferma[1].casefold()
        percorso = percorso_conferma(_AMBITO, conferma[2].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or proposta["azione"] != azione or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        cliente = gestore.get(proposta["cliente"])
    elif revoca:
        candidati = repo.inviti_studio(tenant_id, invito_id=revoca[1])
        invito = candidati[0] if candidati else None
        cliente = gestore.get(invito["client_id"]) if invito else None
    else:
        visibili = loader_clienti_visibili(lambda: gestore)().tutti(stato=None)
        candidati = clienti_per_riferimento(visibili, normalize_text((lettura or creazione)[1]))
        if len(candidati) != 1:
            return risposta("Indica una sola scheda cliente per ID, codice fiscale o denominazione e partita IVA.")
        cliente = candidati[0]

    permesso = RuoloCondivisione.LETTURA if lettura else RuoloCondivisione.SCRITTURA
    if not cliente or not callable(scrivibile) or not scrivibile(cliente.id, permesso):
        return risposta("Il cliente o l’invito non è accessibile con il profilo attivo.")

    if lettura:
        blocchi = []
        for voce in repo.inviti_studio(tenant_id, cliente_id=cliente.id):
            fascicolo = fascicoli.get(voce["fascicolo_id"])
            if not fascicolo or fascicolo.id_cliente != cliente.id:
                continue
            valido, _ = _invite_valid(voce)
            stato = voce["status"] if valido or voce["status"] == "revocato" else "scaduto"
            blocchi.append({
                "type": "client_card", "title": fascicolo.titolo, "subtitle": stato.capitalize(),
                "url": url_portale_cliente(cliente.id, voce["matter_id"]),
                "fields": [{"label": label, "value": valore} for label, valore in (
                    ("ID invito", voce["id"]), ("Registro generale", fascicolo.rg_completo),
                    ("Ufficio giudiziario", fascicolo.tribunale), ("Scadenza", _iso_to_rome_label(voce["expires_at"])),
                ) if valore],
            })
        return risposta(f"Inviti del portale per «{cliente.nome_completo}»." if blocchi else "Nessun invito visibile per questo cliente.",
                        blocchi)

    if azione == "revoca":
        if conferma:
            candidati = repo.inviti_studio(tenant_id, invito_id=proposta["invito"]["id"])
            invito = candidati[0] if candidati else None
            if invito != proposta["invito"]:
                return risposta("L’invito è cambiato. Riapri la proposta.")
        if not invito or invito["status"] == "revocato":
            return risposta("L’invito è già revocato.")
        scelti = fascicoli_per_riferimento(fascicoli, "", invito["fascicolo_id"])
    elif conferma:
        scelti = fascicoli_per_riferimento(fascicoli, "", proposta["fascicolo"])
    else:
        scelti = fascicoli_per_riferimento(fascicoli, creazione[2])
    if len(scelti) != 1 or scelti[0].id_cliente != cliente.id:
        return risposta("Indica un solo fascicolo visibile collegato al cliente, con l’ufficio giudiziario se il RG è condiviso.")
    fascicolo = scelti[0]
    identita = [cliente.id, cliente.nome_completo, cliente.identificativo_fiscale,
                fascicolo.id, fascicolo.titolo, fascicolo.rg_completo, fascicolo.tribunale]
    if conferma and identita != proposta["identita"]:
        return risposta("I dati del cliente o del fascicolo sono cambiati. Riapri la proposta.")

    durata = None
    if azione == "creazione":
        if conferma:
            durata = proposta["durata"]
        else:
            durata = int(creazione[3] or repo.get_settings(tenant_id).get("inviteExpiresDays") or 14)
        if not 1 <= durata <= 90:
            return risposta("Indica una durata da 1 a 90 giorni.")

    if conferma:
        try:
            risultato = (revoke_invite(invito["id"], stato_atteso=invito["status"]) if azione == "revoca" else create_invite_from_payload({
                "clientId": cliente.id, "matterId": fascicolo.id, "expiresDays": durata,
            }))
        except ClientPortalError as exc:
            return risposta(str(exc))
        if not risultato.get("ok"):
            return risposta(str(risultato.get("message") or "Operazione sul portale non riuscita."))
        esito = "Invito revocato." if azione == "revoca" else "Invito creato. Apri il pannello del portale per gestire il link riservato."
        invito_salvato = risultato.get("invite") or {}
        nuovo_id = invito_salvato.get("id")
        url = url_portale_cliente(cliente.id, invito_salvato.get("matter_id") or "")
        return risposta(esito, [{
            "type": "client_card", "title": fascicolo.titolo, "subtitle": cliente.nome_completo, "url": url,
            "fields": [{"label": "ID invito", "value": nuovo_id}] if nuovo_id else [],
        }])

    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    url = url_portale_cliente(cliente.id, pratica["id"] if pratica else "")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "cliente": cliente.id, "fascicolo": fascicolo.id, "identita": identita,
        "azione": azione, "durata": durata, "invito": invito,
    })
    return risposta("Verifica il cliente e il fascicolo prima di confermare l’operazione sul portale.", [{
        "type": "client_card", "title": fascicolo.titolo, "subtitle": cliente.nome_completo, "url": url,
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("ID cliente", cliente.id), ("ID fascicolo", fascicolo.id), ("Registro generale", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale), ("Durata", f"{durata} giorni" if durata else ""),
            ("ID invito", invito["id"] if invito else ""),
        ) if valore],
        "actions": [{"label": f"Conferma {azione} invito portale", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma {azione} invito portale {nonce}"}],
    }])
