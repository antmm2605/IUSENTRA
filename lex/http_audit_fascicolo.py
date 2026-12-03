"""Consultazione dell'audit operativo e probatorio del fascicolo."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|leggi|quali sono)\s+(?:(?:il|lo|gli)\s+|l['’])?"
    r"(audit(?: probatorio)?|registro operativo|storico delle operazioni|eventi di audit)"
    r"\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_DOCUMENTO = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|leggi|consulta) (?:l['’]audit|lo storico) "
    r"del documento id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+)"
    r"(?: pagina ([1-9]\d{0,4}))?[.!?]?\s*$", re.I,
)

_PER_PAGINA = 8


def audit_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    documento = _DOCUMENTO.fullmatch(question)
    if not (match or documento):
        return None

    from flask import g
    from web.helpers import get_fascicoli, get_practice_engine
    from web.services.react_fascicoli_bridge import audit_del_fascicolo

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="audit_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Audit IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(scope) for scope in ("fascicoli.leggi", "audit.leggi")):
        return risposta("Il profilo attivo non consente di consultare l’audit del fascicolo.")
    if documento:
        documento_id, fid, pagina_raw = documento.groups()
        richiesta, riferimento = "registro operativo", f"id {fid}"
    else:
        richiesta, riferimento, pagina_raw = match.groups()
        documento_id = ""
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    if documento_id and not any(doc.id == documento_id and not doc.eliminato_il for doc in fascicolo.documenti):
        return risposta("Documento non disponibile nel fascicolo indicato.")
    audit = audit_del_fascicolo(fascicolo.id, get_practice_engine=get_practice_engine)
    link = [{"label": "Apri Audit nel fascicolo", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#audit"}]
    if bundle := audit["actions"].get("bundle"):
        link.append({"label": "Scarica il fascicolo probatorio", "href": bundle})
    fonte = {"type": "actions", "title": "Fonti", "items": link}
    avvisi = [audit["message"]] if audit.get("message") else []
    if not audit["operationalAuditAvailable"]:
        avvisi.append("Il registro operativo non è disponibile in questa richiesta.")
    avviso = " " + " ".join(avvisi) if avvisi else ""
    eventi = audit["events"]
    if richiesta.casefold() == "audit probatorio":
        eventi = [evento for evento in eventi if not evento.get("operational")]
    elif richiesta.casefold() == "registro operativo":
        eventi = [evento for evento in eventi if evento.get("operational")]
    if documento_id:
        eventi = [evento for evento in eventi if evento.get("sourceDocumentId") == documento_id]
    if not eventi:
        return risposta("Nessun evento restituito dalle fonti consultabili." + avviso, [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(eventi) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Gli eventi sono disponibili in {totale} pagine." + avviso, [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for evento in eventi[primo:primo + _PER_PAGINA]:
        operativo = evento.get("operational", False)
        campi = [{"label": label, "value": evento[key]} for key, label in (
            ("eventTsUtc", "Data registrata"), ("actor", "Operatore"), ("message", "Dettagli"), ("reason", "Motivo"),
            ("eventHashShort", "Impronta"), ("sourceDocumentLabel", "Documento"),
        ) if evento.get(key)]
        if not operativo:
            campi.extend({"label": label, "value": "Presente" if evento.get(key) else "Non presente"}
                         for key, label in (("signed", "Firma"), ("worm", "Conservazione immutabile"), ("inSnapshot", "Snapshot")))
        azioni = [{"label": label, "href": evento[key]} for key, label in (
            ("proofHref", "Apri prova dell’evento"), ("sourceDocumentHref", "Apri documento collegato"),
        ) if evento.get(key)]
        blocchi.append({
            "type": "client_card", "title": evento["kindLabel"],
            "subtitle": "Registro operativo" if operativo else "Registro probatorio",
            "fields": campi, "actions": azioni,
        })
    testo = f"Eventi restituiti {len(eventi)} per «{fascicolo.titolo}». Pagina {pagina} di {totale}."
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo + avviso, [*blocchi, fonte])
