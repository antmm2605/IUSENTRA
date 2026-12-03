"""Consultazione e proposta confermata degli appuntamenti del Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_AMBITO = "appuntamento_portale_cliente"
_LISTA = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:gli )?appuntamenti (?:del|nel) Portale Clienti del fascicolo"
    r"\s+(.+?)(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_CREA = re.compile(
    r'(?:proponi|crea|fissa) (?:un |l['"'"'’])?appuntamento [«“"](.+?)[»”"] (?:nel|sul) Portale Clienti del fascicolo'
    r'\s+([^;\n]+)\s*;\s*(?:il |data )?(\d{4}-\d{2}-\d{2})\s+(?:alle |ore )?(\d{2}:\d{2})'
    r'(?:\s*;\s*durata\s+(\d{1,4})\s+minuti)?(?:\s*;\s*luogo\s+([^;\n]+))?'
    r'(?:\s*;\s*videocall\s+(\S+))?',
    re.I,
)
_CONFERMA = re.compile(r"conferma appuntamento portale cliente ([a-f0-9]{24})", re.I)
_PER_PAGINA = 12


def _istante_roma(giorno: str, orario: str) -> datetime:
    from pct.ora_italiana import ROME_TZ

    locale = datetime.fromisoformat(f"{giorno}T{orario}")
    validi = set()
    for fold in (0, 1):
        ora = locale.replace(tzinfo=ROME_TZ, fold=fold).astimezone(timezone.utc)
        if ora.astimezone(ROME_TZ).replace(tzinfo=None) == locale:
            validi.add(ora)
    if len(validi) != 1:
        raise ValueError("L’orario è ambiguo o inesistente a Roma per il cambio dell’ora. Indica un altro orario.")
    return validi.pop()


def appuntamenti_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    elenco = _LISTA.fullmatch(testo)
    creazione = _CREA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (elenco or creazione or conferma):
        return None

    from flask import current_app, g, session
    from pct.client_portal import ClientPortalError
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_clienti, get_fascicoli
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _is_public_http_url, _iso_to_rome_label, repository_for_current_request, studio_add_appointment,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare gli appuntamenti del portale.")
    if not elenco and not any(utente.ha_permesso(p) for p in ("agenda.scrivi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di proporre appuntamenti nel portale.")

    gestore = get_fascicoli()
    studio = session.get("tenant_slug")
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
        candidati = fascicoli_per_riferimento(gestore, elenco[1] if elenco else creazione[2].strip())
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    cliente = get_clienti().get(fascicolo.id_cliente)
    accessibile = (current_app.extensions.get("core_runtime") or {}).get("cliente_accessibile")
    permesso = RuoloCondivisione.LETTURA if elenco else RuoloCondivisione.SCRITTURA
    if not cliente or not callable(accessibile) or not accessibile(cliente.id, permesso):
        return risposta("La cartella del cliente collegato non è accessibile.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != cliente.id:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    url = url_portale_cliente(cliente.id, pratica["id"])
    if elenco:
        appuntamenti = repo.appuntamenti_della_pratica(tenant_id, pratica["id"])
        if not appuntamenti:
            return risposta("La pratica non contiene appuntamenti nel portale.")
        pagina = int(elenco[2] or 1)
        pagine = (len(appuntamenti) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
        inizio = (pagina - 1) * _PER_PAGINA
        blocchi = [{
            "type": "client_card", "title": voce["title"], "subtitle": voce["status"].capitalize(), "url": url,
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("ID appuntamento", voce["id"]), ("Inizio", _iso_to_rome_label(voce["starts_at"])),
                ("Fine", _iso_to_rome_label(voce["ends_at"])), ("Luogo", voce["location"]),
            ) if valore],
        } for voce in appuntamenti[inizio:inizio + _PER_PAGINA]]
        pulsanti = [{"label": label, "prompt": f"Elenca gli appuntamenti del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}"}
                    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                    if 1 <= numero <= pagine]
        if pulsanti:
            blocchi.append({"type": "actions", "title": "Appuntamenti del portale", "items": pulsanti})
        return risposta(f"Appuntamenti nel portale per «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", blocchi)

    identita = [cliente.id, cliente.nome_completo, fascicolo.id, fascicolo.titolo,
                fascicolo.rg_completo, fascicolo.tribunale, pratica["id"]]
    if conferma:
        if identita != proposta["identita"]:
            return risposta("I dati del cliente o della pratica sono cambiati. Riapri la proposta.")
        dati = proposta["dati"]
    else:
        titolo, _, giorno, ora, durata_raw, luogo, video = creazione.groups()
        if not titolo.strip():
            return risposta("Indica il titolo dell’appuntamento.")
        try:
            inizio = _istante_roma(giorno, ora)
            durata = int(durata_raw) if durata_raw else None
            if durata == 0:
                return risposta("Indica una durata superiore a zero minuti.")
            fine = inizio + timedelta(minutes=durata) if durata else None
        except ValueError as exc:
            messaggio = str(exc)
            return risposta(messaggio if messaggio.startswith("L’orario") else "Indica una data e un’ora valide.")
        dati = {
            "matterId": pratica["id"], "title": titolo.strip(), "startsAt": inizio.isoformat(),
            "endsAt": fine.isoformat() if fine else "", "location": (luogo or "").strip(), "videoUrl": video or "",
        }

    if dati["videoUrl"]:
        if not is_feature_enabled("routes.appV2.clientPortal.videoCalls", current_app.config):
            return risposta("Le videochiamate non sono attive per questo studio.")
        if not _is_public_http_url(dati["videoUrl"]):
            return risposta("Indica un link HTTP o HTTPS per la videochiamata.")
    if conferma:
        try:
            esito = studio_add_appointment(dati)
        except ClientPortalError as exc:
            return risposta(str(exc))
        if not esito.get("ok"):
            return risposta(str(esito.get("message") or "Appuntamento non salvato."))
        return risposta("Appuntamento proposto nel Portale Clienti.", [{
            "type": "client_card", "title": dati["title"], "subtitle": fascicolo.titolo, "url": url,
            "fields": [{"label": "Inizio", "value": _iso_to_rome_label(dati["startsAt"])}],
        }])

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "fascicolo": fascicolo.id, "identita": identita, "dati": dati,
    })
    return risposta("Verifica il fascicolo, la data e l’ora prima di proporre l’appuntamento.", [{
        "type": "client_card", "title": dati["title"], "subtitle": fascicolo.titolo, "url": url,
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("Cliente", cliente.nome_completo), ("Ufficio giudiziario", fascicolo.tribunale),
            ("Inizio", _iso_to_rome_label(dati["startsAt"])), ("Fine", _iso_to_rome_label(dati["endsAt"])),
            ("Luogo", dati["location"]), ("Videocall", dati["videoUrl"]),
        ) if valore],
        "actions": [{"label": "Conferma appuntamento Portale Clienti", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma appuntamento portale cliente {nonce}"}],
    }])
