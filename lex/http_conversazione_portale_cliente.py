"""Consultazione, esportazione e invio confermato nel Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_LEGGI = re.compile(
    r'(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?) (?:la conversazione|i messaggi) (?:del|nel) '
    r'Portale Clienti del fascicolo\s+(.+?)(?: pagina ([1-9]\d{0,5}))?',
    re.I,
)
_EXPORT = re.compile(
    r'(?:esporta|scarica) (?:la conversazione|lo storico dei messaggi) (?:del|nel) '
    r'Portale Clienti del fascicolo\s+(.+)',
    re.I,
)
_INVIA = re.compile(
    r'(?:invia|pubblica) (?:un |il )?messaggio [«“"](.+)[»”"] (?:nel|sul) '
    r'Portale Clienti del fascicolo\s+(.+)',
    re.I | re.S,
)
_CONFERMA = re.compile(r"conferma invio messaggio portale ([a-f0-9]{24})", re.I)
_AMBITO = "invio_messaggio_portale"
_PER_PAGINA = 8


def conversazione_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    lettura = _LEGGI.fullmatch(testo)
    export = _EXPORT.fullmatch(testo)
    invio = _INVIA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (lettura or export or invio or conferma):
        return None

    from flask import current_app, g, session, url_for
    from pct.client_portal import ClientPortalError
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_clienti, get_fascicoli
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _iso_to_rome_label, repository_for_current_request, studio_add_message,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="conversazione_portale_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare le conversazioni del portale.")
    inviante = bool(invio or conferma)
    if inviante and not any(utente.ha_permesso(p) for p in ("messaggi.scrivi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di inviare messaggi nel portale.")
    studio = session.get("tenant_slug")
    gestore = get_fascicoli()
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        candidati = fascicoli_per_riferimento(gestore, "", proposta["fascicolo"])
    else:
        candidati = fascicoli_per_riferimento(gestore, invio[2] if invio else (lettura or export)[1])
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    runtime = current_app.extensions.get("core_runtime") or {}
    accessibile = runtime.get("cliente_accessibile")
    ruolo = RuoloCondivisione.SCRITTURA if inviante else RuoloCondivisione.LETTURA
    if not fascicolo.id_cliente or not callable(accessibile) or not accessibile(fascicolo.id_cliente, ruolo):
        return risposta("La cartella del cliente collegato non è accessibile.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != fascicolo.id_cliente:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    matter_id = pratica["id"]
    href = url_for("api_v1_client_portal.studio_conversation_export", matterId=matter_id, scarica="1")
    url = url_portale_cliente(fascicolo.id_cliente, matter_id)
    if inviante:
        cliente = get_clienti().get(fascicolo.id_cliente)
        if not cliente:
            return risposta("La scheda cliente non è più disponibile.")
        identita = [cliente.id, cliente.nome_completo, matter_id, fascicolo.id, fascicolo.titolo,
                    fascicolo.rg_completo, fascicolo.tribunale]
        if conferma:
            if identita != proposta["identita"]:
                return risposta("I dati del destinatario o del fascicolo sono cambiati. Riapri la proposta.")
            try:
                esito = studio_add_message({"matterId": matter_id, "body": proposta["messaggio"]})
            except ClientPortalError as exc:
                return risposta(str(exc))
            if not esito.get("ok"):
                return risposta(str(esito.get("message") or "Messaggio non inviato."))
            return risposta(f"Messaggio pubblicato nella conversazione di «{fascicolo.titolo}».", [{
                "type": "actions", "title": "Portale Clienti", "items": [{"label": "Apri Portale Clienti", "href": url}],
            }])
        messaggio = " ".join(invio[1].split())
        if not messaggio or len(messaggio) > 4000:
            return risposta("Indica un messaggio da 1 a 4000 caratteri.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": time.time(),
            "fascicolo": fascicolo.id, "identita": identita, "messaggio": messaggio,
        })
        return risposta("Verifica il destinatario e il testo prima di pubblicare il messaggio nel portale.", [{
            "type": "client_card", "title": cliente.nome_completo, "subtitle": fascicolo.titolo, "url": url,
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("ID cliente", cliente.id), ("Registro generale", fascicolo.rg_completo),
                ("Ufficio giudiziario", fascicolo.tribunale),
            ) if valore],
        }, {
            "type": "document_text", "title": "Messaggio da pubblicare", "text": messaggio,
        }, {
            "type": "actions", "title": "Invio nel portale", "items": [{
                "label": "Conferma invio messaggio portale", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma invio messaggio portale {nonce}",
            }],
        }])
    azioni = [{"label": "Scarica la conversazione JSON", "href": href}, {"label": "Apri Portale Clienti", "href": url}]
    totale = repo.numero_messaggi_conversazione(tenant_id, matter_id)
    if export:
        return risposta(f"Esportazione della conversazione di «{fascicolo.titolo}».", [{
            "type": "client_card", "title": fascicolo.titolo,
            "fields": [{"label": "Messaggi", "value": str(totale)}], "actions": azioni,
        }])
    if not totale:
        return risposta("La pratica non contiene messaggi.")
    pagina = int(lettura[2] or 1)
    pagine = (totale + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
    messaggi = repo.messaggi_conversazione(tenant_id, matter_id, limite=_PER_PAGINA, offset=(pagina - 1) * _PER_PAGINA)
    blocchi = [{
        "type": "document_text", "title": {"studio": "Studio", "cliente": "Cliente", "sistema": "Sistema"}.get(
            voce["sender_type"], str(voce["sender_type"]).capitalize(),
        ),
        "subtitle": _iso_to_rome_label(voce["created_at"]), "text": voce["body"],
    } for voce in messaggi]
    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            azioni.append({
                "label": label,
                "prompt": f"Mostra i messaggi del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}",
            })
    blocchi.append({"type": "actions", "title": "Conversazione", "items": azioni})
    return risposta(f"Conversazione di «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", blocchi)
