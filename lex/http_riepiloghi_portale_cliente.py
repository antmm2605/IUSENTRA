"""Riepiloghi finali delle pratiche nel Portale Clienti."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_AMBITO = "riepilogo_finale_portale_cliente"
_LISTA = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:i )?(?:riepiloghi finali|pacchetti finali)"
    r" (?:del|nel) Portale Clienti del fascicolo\s+(.+?)(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_CREA = re.compile(
    r"(?:prepara|crea|genera) (?:il )?(?:riepilogo finale|pacchetto finale)"
    r" (?:del|nel) Portale Clienti del fascicolo\s+(.+)",
    re.I,
)
_CONFERMA = re.compile(r"conferma riepilogo finale portale cliente ([a-f0-9]{24})", re.I)
_PER_PAGINA = 12


def riepiloghi_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    elenco = _LISTA.fullmatch(testo)
    creazione = _CREA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (elenco or creazione or conferma):
        return None

    from flask import current_app, g, session
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_clienti, get_fascicoli
    from web.services.react_client_portal_bridge import (
        _current_tenant_id, _iso_to_rome_label, repository_for_current_request, studio_create_evidence_pack,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare i riepiloghi del portale.")
    if not elenco and not utente.ha_permesso("clienti.scrivi"):
        return risposta("Il profilo attivo non consente di preparare riepiloghi nel portale.")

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
        candidati = fascicoli_per_riferimento(gestore, (elenco or creazione)[1])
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

    def scheda(voce: dict) -> dict:
        sintesi = voce.get("summary")
        if not isinstance(sintesi, dict):
            sintesi = json.loads(voce.get("summary_json") or "{}")
        valori = (
            ("ID riepilogo", voce["id"]), ("Preparato il", _iso_to_rome_label(voce.get("created_at"))),
            ("Documenti", sintesi.get("documents")), ("Firme", sintesi.get("signatures")),
            ("Messaggi", sintesi.get("messages")), ("Consensi", sintesi.get("consents")),
            ("Appuntamenti", sintesi.get("appointments")),
        )
        return {
            "type": "client_card", "title": fascicolo.titolo, "subtitle": str(voce.get("status", "")).capitalize(), "url": url,
            "fields": [{"label": label, "value": str(valore)} for label, valore in valori
                       if valore is not None and valore != ""],
        }

    if elenco:
        riepiloghi = repo.riepiloghi_finali_della_pratica(tenant_id, pratica["id"])
        if not riepiloghi:
            return risposta("La pratica non contiene riepiloghi finali nel portale.")
        pagina = int(elenco[2] or 1)
        pagine = (len(riepiloghi) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
        inizio = (pagina - 1) * _PER_PAGINA
        blocchi = [scheda(item) for item in riepiloghi[inizio:inizio + _PER_PAGINA]]
        pulsanti = [{"label": label, "prompt": f"Elenca i riepiloghi finali del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}"}
                    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                    if 1 <= numero <= pagine]
        if pulsanti:
            blocchi.append({"type": "actions", "title": "Riepiloghi finali del portale", "items": pulsanti})
        return risposta(f"Riepiloghi finali per «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", blocchi)

    identita = [cliente.id, cliente.nome_completo, fascicolo.id, fascicolo.titolo,
                fascicolo.rg_completo, fascicolo.tribunale, pratica["id"]]
    if conferma:
        if identita != proposta["identita"]:
            return risposta("I dati del cliente o della pratica sono cambiati. Riapri la proposta.")
        esito = studio_create_evidence_pack({"matterId": pratica["id"]})
        if not esito.get("ok"):
            return risposta(str(esito.get("message") or "Riepilogo non salvato."))
        return risposta("Riepilogo finale preparato nel Portale Clienti.", [scheda(esito["item"])])

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "fascicolo": fascicolo.id, "identita": identita,
    })
    return risposta("Verifica il fascicolo prima di registrare il riepilogo finale nel portale.", [{
        "type": "client_card", "title": fascicolo.titolo, "subtitle": cliente.nome_completo, "url": url,
        "fields": [{"label": label, "value": valore} for label, valore in (
            ("ID fascicolo", fascicolo.id), ("Registro generale", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale),
        ) if valore],
        "actions": [{"label": "Conferma riepilogo finale Portale Clienti", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma riepilogo finale portale cliente {nonce}"}],
    }])
