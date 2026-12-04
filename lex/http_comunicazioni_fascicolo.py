"""Lettura delle PEC collegate a un fascicolo e dei messaggi EML archiviati."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_lettura_email import prompt_fonti_pec_audit

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|leggi|quali sono)\s+(?:(?:le|i)\s+)?"
    r"(PEC(?: collegate)?|comunicazioni(?: collegate)?|messaggi archiviati)"
    r"\s+(?:del fascicolo|della pratica)"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def comunicazioni_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.email_mailbox_repository import MailboxNotInitialized
    from web.blueprints.api_v1_react import _tenant_cfg_value, _tenant_runtime_label
    from web.helpers import get_fascicoli
    from web.services.react_email_bridge import build_react_email_payload, fascicolo_email_archiviate
    from web.services.tenant_paths import TenantDataPathError

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="comunicazioni_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    if not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di leggere le comunicazioni.")

    richiesta, riferimento, pagina_raw = match.groups()
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o il RG e l’ufficio giudiziario del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica l’ufficio giudiziario, il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    fid = quote(str(fascicolo.id), safe="")
    pagina = int(pagina_raw or 1)
    offset = (pagina - 1) * _PER_PAGINA
    canale = richiesta.casefold().split()[0]
    pec = {"items": [], "summary": {"filtered": 0}}
    pec_disponibile = True
    if canale != "messaggi":
        try:
            pec = build_react_email_payload(
                db_path=_tenant_cfg_value("EMAIL_CASELLA_DB", "./email/casella.json"),
                messaggi_db=_tenant_cfg_value("MESSAGGI_DB", "./messaggi/storico.json"),
                tenant_id=_tenant_runtime_label(), folder="TUTTE",
                limit=_PER_PAGINA, offset=offset, fascicolo_id=str(fascicolo.id), sola_lettura=True,
            )
        except (MailboxNotInitialized, TenantDataPathError):
            pec_disponibile = False

    totale_pec = pec["summary"]["filtered"]
    archiviate = fascicolo_email_archiviate(fascicolo) if canale != "pec" else []
    blocchi = []
    collegamenti = [{"label": "Apri le PEC del fascicolo", "href": f"/email?id_fascicolo={fid}&cartella=TUTTE"}]
    for voce in pec["items"]:
        campi = [{"label": "Canale", "value": "PEC"}]
        for chiave, label in (("sender", "Mittente"), ("timeLabel", "Data"), ("folder", "Cartella")):
            if valore := voce.get(chiave):
                campi.append({"label": label, "value": valore})
        campi.append({"label": "Allegati", "value": str(voce.get("attachmentCount", 0))})
        blocchi.append({"type": "client_card", "title": voce["subject"], "fields": campi})
        if href := voce.get("detailHref"):
            collegamenti.append({"label": f"Apri PEC · {voce['subject']}", "href": href})
            comando = prompt_fonti_pec_audit(voce.get("operationalHref") or href)
            if not comando and re.fullmatch(r"/email/messaggio/[\w-]{1,200}", href):
                comando = f"Leggi {href}"
            if comando:
                collegamenti.append({"label": f"Leggi in chat · {voce['subject']}", "prompt": comando})
    inizio_archiviate = max(0, offset - totale_pec)
    for voce in archiviate[inizio_archiviate:inizio_archiviate + _PER_PAGINA - len(blocchi)]:
        collegamenti.append({"label": f"Apri EML archiviato · {voce['name']}", "href": voce["href"]})
        collegamenti.append({
            "label": f"Leggi in chat · {voce['name']}",
            "prompt": f"Leggi il documento ID {voce['id']} nel fascicolo ID {fascicolo.id}",
        })
    blocchi.append({"type": "actions", "title": "Messaggi e fonti", "items": collegamenti})
    totale = totale_pec + len(archiviate)
    pagine = (totale + _PER_PAGINA - 1) // _PER_PAGINA
    if pec_disponibile:
        testo = f"Per «{fascicolo.titolo}» ho trovato {totale_pec} PEC in casella e {len(archiviate)} messaggi EML per questa richiesta."
    else:
        testo = f"La casella PEC dello studio non è disponibile. Nel fascicolo «{fascicolo.titolo}» restano consultabili {len(archiviate)} EML."
    if pagine:
        testo += f" Pagina {pagina} di {pagine}." if pagina <= pagine else f" Sono disponibili {pagine} pagine."
    if pagina < pagine:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, blocchi)
