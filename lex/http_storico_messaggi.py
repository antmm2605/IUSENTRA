"""Consultazione Lex dello storico delle comunicazioni in uscita."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|consulta|leggi)\s+(?:(?:lo|i|le)\s+)?"
    r"(?:storico (?:dei messaggi|degli invii|delle comunicazioni)|(?:messaggi|comunicazioni) inviat[ei])"
    r"(?:\s+(?:del|della)\s+(cliente|fascicolo|pratica)\s+(?!pagina\s+)(.+?))?"
    r"(?:\s+canale (sms|whatsapp|email))?"
    r"(?:\s+stato (in coda|inviato|consegnato|letto|fallito|annullato))?"
    r'(?:\s+cerca ["“«]([^"”»\r\n]{1,250})["”»])?'
    r"(?:\s+dal ([0-9]{4}-[0-9]{2}-[0-9]{2}) al ([0-9]{4}-[0-9]{2}-[0-9]{2}))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_DETTAGLIO = re.compile(
    r"\s*(?:leggi|mostra(?:mi)?|apri)\s+(?:il\s+)?"
    r"(?:messaggio (?:inviato|dello storico) id\s+|/messaggi/)([\w-]{1,200})\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def storico_messaggi_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    dettaglio = _DETTAGLIO.fullmatch(question)
    lista = _LISTA.fullmatch(question)
    if not (lista or dettaglio):
        return None

    from flask import current_app, g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_messaggi_bridge import _message_item
    from web.services.storico_messaggi import leggi_storico_messaggi, messaggi_visibili
    from web.services.tenant_paths import TenantDataPathError

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="storico_messaggi")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Storico messaggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di leggere le comunicazioni.")

    ambito, riferimento, canale, stato, ricerca, dal, al, pagina_raw = lista.groups() if lista else (None,) * 8
    if dal:
        try:
            if date.fromisoformat(dal) > date.fromisoformat(al):
                return risposta("La data iniziale deve precedere o coincidere con quella finale.")
        except ValueError:
            return risposta("Indica date valide nel formato AAAA-MM-GG.")
    riferimento = (riferimento or "").strip(' “„”«»"')
    cliente_id = pratica_id = ""
    if ambito and ambito.casefold() == "cliente":
        visibili = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        candidati = clienti_per_riferimento(list(visibili), normalize_text(riferimento))
        if len(candidati) != 1:
            return risposta("Indica il nome completo o il codice fiscale di un solo cliente visibile.")
        cliente_id = candidati[0].id
    elif ambito or (lista and fascicolo_id):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica_id = candidati[0].id

    try:
        messaggi = leggi_storico_messaggi()
    except TenantDataPathError:
        return risposta("Lo storico delle comunicazioni dello studio attivo non è disponibile.")

    canale = (canale or "").upper()
    stato = (stato or "").upper().replace(" ", "_")
    id_dettaglio = dettaglio[1] if dettaglio else ""
    candidati = [
        m for m in messaggi
        if (not id_dettaglio or m.id == id_dettaglio)
        and (not cliente_id or m.id_cliente == cliente_id)
        and (not pratica_id or m.id_fascicolo == pratica_id)
        and (not canale or m.canale == canale)
        and (not stato or m.stato == stato)
        and (not dal or dal <= (m.creato_il or "")[:10] <= al)
    ]
    messaggi = messaggi_visibili(candidati)
    clienti = {}
    if ids_clienti := {msg.id_cliente for msg in messaggi if msg.id_cliente}:
        try:
            archivio = loader_clienti_visibili(get_clienti)()
            clienti = {ident: archivio.get(ident) for ident in ids_clienti}
        except Exception:
            current_app.logger.exception("Lettura delle anagrafiche dello storico messaggi non riuscita")
    voci = [(messaggio, _message_item(messaggio, clienti)) for messaggio in messaggi]
    if ricerca:
        chiave = normalize_text(ricerca)
        voci = [
            (messaggio, voce) for messaggio, voce in voci
            if chiave and any(chiave in normalize_text(voce[campo]) for campo in (
                "recipient", "destination", "subject", "body", "clientLabel", "statusLabel",
            ))
        ]
    if not voci:
        return risposta("Non risultano comunicazioni visibili nello storico per questa richiesta.")

    pagina = int(pagina_raw or 1)
    pagine = (len(voci) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Lo storico richiesto è disponibile in {pagine} pagine.")
    offset = (pagina - 1) * _PER_PAGINA
    blocchi = []
    filtri_nativi = {nome: valore for nome, valore in (("q", ricerca), ("canale", canale), ("stato", stato)) if valore}
    href = "/messaggi" + ("?" + urlencode(filtri_nativi) if filtri_nativi else "")
    azioni = [{"label": "Apri lo storico dei messaggi", "href": href}]
    for messaggio, voce in voci[offset:offset + _PER_PAGINA]:
        titolo = voce["subject"] or voce["channelLabel"]
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("channelLabel", "Canale"), ("recipient", "Destinatario"),
            ("statusLabel", "Stato"), ("createdLabel", "Registrato"), ("sentLabel", "Inviato"),
        ) if voce.get(key)]
        if dettaglio:
            campi.extend({"label": label, "value": voce[key]} for key, label in (
                ("destination", "Recapito"), ("clientLabel", "Cliente"),
                ("automationLabel", "Automazione"), ("error", "Esito dell’invio"), ("note", "Note"),
            ) if voce.get(key))
            if voce["manualWhatsapp"] and voce["status"] == "IN_CODA" and utente.ha_permesso("messaggi.scrivi"):
                azioni.append({"label": "Apri WhatsApp Web per completare l’invio", "href": voce["whatsappLink"]})
        scheda = {"type": "client_card", "title": titolo, "fields": campi}
        if lista:
            scheda["actions"] = [{"label": "Leggi il messaggio", "prompt": f"Leggi il messaggio dello storico ID {messaggio.id}"}]
        blocchi.append(scheda)
        if dettaglio and voce["body"]:
            blocchi.append({"type": "document_text", "title": "Testo del messaggio", "text": voce["body"]})
        azioni.append({"label": f"Apri · {titolo}", "href": f"/messaggi/{quote(messaggio.id, safe='')}"})
    if lista:
        base = re.sub(r"\s+pagina [1-9]\d{0,4}$", "", question.strip(" .!?"), flags=re.I)
        for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
            if 1 <= numero <= pagine:
                azioni.append({"label": label, "prompt": f"{base} pagina {numero}"})
    blocchi.append({"type": "actions", "title": "Messaggi e fonti", "items": azioni})
    testo = "Messaggio trovato nello storico." if dettaglio else (
        f"Comunicazioni registrate {len(voci)}. Pagina {pagina} di {pagine}."
    )
    return risposta(testo, blocchi)
