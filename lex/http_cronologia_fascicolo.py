"""Consultazione di attività, avanzamento ed eventi tecnici del fascicolo."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import agenda_visibile_del_fascicolo, fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|leggi|quali sono)\s+(?:(?:la|le|gli|i|lo)\s+|l['’])?"
    r"(cronologia|attivit[àa](?: processuali)?|cambi di stato|storico(?: dei cambi di stato)?|eventi tecnici)"
    r"\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def cronologia_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_bridge import _activities, _history, _technical_activity_records

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="cronologia_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare la cronologia del fascicolo.")
    richiesta, riferimento, pagina_raw = match.groups()
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    richiesta = richiesta.casefold()
    storico = richiesta == "cronologia" or richiesta.startswith(("storico", "cambi di stato"))
    attivita = richiesta == "cronologia" or richiesta.startswith("attivit")
    tecnici = richiesta == "eventi tecnici"
    voci = []
    controllo_agenda = False
    if attivita:
        appuntamenti = agenda_visibile_del_fascicolo(fascicolo, utente)
        controllo_agenda = appuntamenti is not None
        voci.extend(("Attività processuale", voce) for voce in _activities(fascicolo, appointments=appuntamenti))
    if storico:
        voci.extend(("Cambio di stato", voce) for voce in _history(fascicolo))
    if tecnici:
        records = _technical_activity_records(fascicolo)
        voci.extend(("Evento tecnico", voce) for voce in _activities(fascicolo, records=records, technical=True))

    fid = quote(str(fascicolo.id), safe="")
    ancora = "eventi-tecnici" if tecnici else "attivita"
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri la sezione del fascicolo", "href": f"/fascicoli/{fid}#{ancora}",
    }]}
    if not voci:
        return risposta("La cronologia non contiene voci per questa richiesta.", [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(voci) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"La cronologia è disponibile in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    documenti = {}
    for categoria, voce in voci[primo:primo + _PER_PAGINA]:
        campi = [{"label": label, "value": voce[chiave]} for chiave, label in (
            ("date", "Data"), ("type", "Tipo"), ("result", "Esito"), ("place", "Luogo"),
            ("hearingTime", "Ora dell’udienza"), ("lawyer", "Avvocato"), ("from", "Stato precedente"),
            ("to", "Nuovo stato"), ("description", "Descrizione"), ("notes", "Note"),
        ) if voce.get(chiave)]
        if voce.get("sourceConfirmedInAgenda"):
            campi.append({"label": "Udienza", "value": "Confermata in Agenda"})
        elif voce.get("sourceIsDerived"):
            campi.append({"label": "Fonte", "value": "Rilevata da documento"})
        titolo = voce.get("title") or voce.get("to") or categoria
        blocchi.append({"type": "client_card", "title": titolo, "subtitle": categoria, "fields": campi})
        if href := voce.get("sourceDocumentHref"):
            documenti.setdefault(href, {"label": voce["sourceDocumentLabel"] or titolo, "href": href})
    if documenti:
        blocchi.append({"type": "actions", "title": "Documenti collegati", "items": list(documenti.values())})
    testo = f"Voci trovate {len(voci)} per «{fascicolo.titolo}». Pagina {pagina} di {totale}."
    if attivita and not controllo_agenda:
        testo += " La conferma delle udienze in Agenda non è disponibile."
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, [*blocchi, fonte])
