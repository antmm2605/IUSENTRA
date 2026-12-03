"""Consultazione delle registrazioni privacy del Portale Clienti."""
from __future__ import annotations

import re

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente

_LEGGI = r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?)"
_LISTA = re.compile(
    rf"{_LEGGI} (?:i )?consensi (?:privacy )?(?:del|nel) Portale Clienti del fascicolo"
    r"\s+(.+?)(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_INFORMATIVA = re.compile(
    rf"{_LEGGI} (?:l['’])?informativa (?:privacy )?(?:corrente (?:del|nel)|registrata del consenso ID ([a-z0-9_-]+) nel)"
    r" Portale Clienti del fascicolo\s+(.+)",
    re.I,
)
_PER_PAGINA = 12


def privacy_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    elenco = _LISTA.fullmatch(testo)
    informativa = _INFORMATIVA.fullmatch(testo)
    if not (elenco or informativa):
        return None

    from flask import current_app, g
    from pct.client_portal import json_loads
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_fascicoli
    from web.services.client_portal_privacy_testi import CHIAVE_INFORMATIVA, informativa_payload
    from web.services.react_client_portal_bridge import _current_tenant_id, _iso_to_rome_label, repository_for_current_request

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="privacy_portale_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare le registrazioni privacy del portale.")
    riferimento = elenco[1] if elenco else informativa[2]
    candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento)
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    accessibile = (current_app.extensions.get("core_runtime") or {}).get("cliente_accessibile")
    if not fascicolo.id_cliente or not callable(accessibile) or not accessibile(fascicolo.id_cliente, RuoloCondivisione.LETTURA):
        return risposta("La cartella del cliente collegato non è accessibile.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != fascicolo.id_cliente:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    url = url_portale_cliente(fascicolo.id_cliente, pratica["id"])
    apertura = {"type": "actions", "title": "Portale Clienti", "items": [{"label": "Apri Portale Clienti", "href": url}]}

    if informativa and not informativa[1]:
        corrente = informativa_payload()
        return risposta(f"Informativa privacy corrente del portale, versione {corrente['version']}.", [
            {"type": "document_text", "title": corrente["title"], "subtitle": f"Versione {corrente['version']}",
             "text": corrente["text"]},
            apertura,
        ])

    consensi = repo.consensi_della_pratica(tenant_id, pratica["id"], fascicolo.id_cliente)
    if informativa:
        consenso = next((riga for riga in consensi if riga["id"] == informativa[1]), None)
        if not consenso:
            return risposta("La registrazione indicata non appartiene alla pratica.")
        prova = json_loads(consenso["payload_json"], {})
        contenuto = prova.get("testo_informativa") if isinstance(prova, dict) else ""
        if not contenuto:
            return risposta("Questa registrazione non contiene una copia dell’informativa.", [apertura])
        dichiarazione = prova.get("dichiarazione", "")
        blocchi = [{"type": "document_text", "title": "Informativa registrata",
                    "subtitle": f"Versione {consenso['version']}", "text": contenuto}]
        if dichiarazione:
            blocchi.append({"type": "document_text", "title": "Dichiarazione registrata", "text": dichiarazione})
        return risposta(f"Testo associato al consenso ID {consenso['id']}.", [*blocchi, apertura])

    if not consensi:
        return risposta("La pratica non contiene registrazioni privacy.")
    pagina = int(elenco[2] or 1)
    pagine = (len(consensi) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
    inizio = (pagina - 1) * _PER_PAGINA
    blocchi = []
    riferimento_esatto = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"
    for consenso in consensi[inizio:inizio + _PER_PAGINA]:
        prova = json_loads(consenso["payload_json"], {})
        titolo = ("Informativa privacy" if consenso["consent_key"] == CHIAVE_INFORMATIVA
                  else consenso["consent_key"].replace("_", " ").capitalize())
        campi = [("ID consenso", consenso["id"]), ("Versione", consenso["version"]),
                 ("Registrato il", _iso_to_rome_label(consenso["accepted_at"]))]
        scheda = {
            "type": "client_card", "title": titolo, "url": url,
            "subtitle": "Presa visione registrata" if consenso["accepted"] else "Presa visione non registrata",
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
        }
        if isinstance(prova, dict) and prova.get("testo_informativa"):
            scheda["actions"] = [{
                "label": "Leggi l’informativa registrata",
                "prompt": f"Leggi l’informativa registrata del consenso ID {consenso['id']} {riferimento_esatto}",
            }]
        blocchi.append(scheda)
    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            apertura["items"].append({
                "label": label,
                "prompt": f"Mostra i consensi del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}",
            })
    return risposta(f"Registrazioni privacy di «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", [*blocchi, apertura])
