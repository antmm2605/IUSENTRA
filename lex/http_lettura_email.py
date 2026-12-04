"""Lettura esplicita di un messaggio PEC o ordinario dalla casella dello studio."""
from __future__ import annotations

import re
from collections import Counter
from textwrap import wrap
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?:leggi|mostra(?:mi)?|apri) (?:(?:il|la) |l['’])?"
    r"(?:(?:messaggio )?(?P<canale>PEC da audit|PEC|email ordinaria) id |"
    r"(?:il )?(?:messaggio )?(?P<casella>/email(?:-ordinaria)?)/messaggio/)"
    r"(?P<id>[\w:-]{1,200})(?: pagina (?P<pagina>[1-9]\d{0,4}))?",
    re.I,
)
_CARATTERI_PER_PAGINA = 9000


def prompt_fonti_pec_audit(href: str) -> str:
    """Prepara la lettura solo per un riferimento locale a un messaggio di audit."""
    url = urlsplit(href)
    if url.scheme or url.netloc:
        return ""
    prefisso = "/api/v1/ui/email/source/"
    if url.path.startswith(prefisso):
        identita = unquote(url.path[len(prefisso):])
    elif url.path == "/email/":
        query = parse_qs(url.query)
        valori = query.get("audit_id", []) + query.get("pec_audit", [])
        identita = valori[0] if len(valori) == 1 else ""
    else:
        return ""
    if not re.fullmatch(r"[\w:-]{1,200}", identita):
        return ""
    return f"Leggi la PEC da audit ID {identita}"


def lettura_email_http_payload(question: str) -> dict | None:
    comando = " ".join(question.split())
    if comando.endswith((".", "!", "?")):
        comando = comando[:-1].rstrip()
    match = _RICHIESTA.fullmatch(comando)
    if not match:
        return None
    if ":" in match["id"] and (match["canale"] or "").casefold() != "pec da audit":
        return None

    from flask import g
    from pct.email_mailbox_repository import MailboxNotInitialized
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.react_email_bridge import build_react_email_detail_payload
    from web.services.tenant_paths import TenantDataPathError, tenant_data_path

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="lettura_email")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di leggere le comunicazioni.")

    canale, casella, id_email, pagina_raw = match.groups()
    canale_richiesto = (canale or casella).casefold()
    if canale_richiesto == "pec da audit":
        return _lettura_pec_audit(risposta, id_email, int(pagina_raw or 1))
    ordinaria = canale_richiesto in {"email ordinaria", "/email-ordinaria"}
    percorso = "/email-ordinaria" if ordinaria else "/email"
    chiave = "EMAIL_ORDINARIA_DB" if ordinaria else "EMAIL_CASELLA_DB"
    try:
        db_path = tenant_data_path(chiave, require_tenant=True)
    except TenantDataPathError:
        return risposta("La casella dello studio attivo non è disponibile.")
    if not db_path:
        return risposta("La casella dello studio attivo non è disponibile.")

    try:
        dati = build_react_email_detail_payload(
            db_path=db_path, id_email=id_email, base_path=percorso, compose_path=f"{percorso}/scrivi",
            include_telematic=not ordinaria, tenant_id=_tenant_runtime_label(), allow_initialize=False,
        )
    except MailboxNotInitialized:
        return risposta("L’archivio della casella dello studio attivo non è disponibile.")
    if dati is None:
        return risposta("Non ho trovato questo messaggio nella casella indicata dello studio attivo.")

    voce = dati["item"]
    campi = [{"label": label, "value": voce[chiave]} for chiave, label in (
        ("sender", "Mittente"), ("recipients", "Destinatari"), ("timeLabel", "Data"),
        ("folder", "Cartella"), ("pctStatus", "Stato PCT/PST"),
    ) if voce.get(chiave)]
    etichetta = "Email ordinaria" if ordinaria else "PEC"
    blocchi = [{"type": "client_card", "title": voce["subject"], "subtitle": etichetta, "fields": campi}]
    collegamenti = [{"label": "Apri il messaggio in casella", "href": voce["detailHref"]}]
    for allegato in dati["attachments"]:
        if href := allegato["viewHref"]:
            collegamenti.append({"label": f"Apri allegato · {allegato['name']}", "href": href})
        else:
            campi.append({"label": "Allegato da recuperare", "value": allegato["name"]})

    return _risposta_con_testo(risposta, dati, etichetta, id_email, int(pagina_raw or 1), blocchi, collegamenti)


def _risposta_con_testo(risposta, dati, etichetta, id_email, pagina, blocchi, collegamenti):
    pagine = wrap(dati["bodyText"], width=_CARATTERI_PER_PAGINA, expand_tabs=False, replace_whitespace=False, drop_whitespace=False)
    fonte = "nel registro di audit PEC" if etichetta == "PEC da audit" else f"nella casella {etichetta}"
    testo = f"Messaggio trovato {fonte}."
    if not pagine:
        testo += " Il corpo del messaggio non è disponibile."
    elif pagina > len(pagine):
        testo += f" Il testo è disponibile in {len(pagine)} pagine."
    else:
        blocchi.append({
            "type": "document_text", "title": "Testo del messaggio",
            "subtitle": dati["bodyCompletenessLabel"], "text": pagine[pagina - 1],
        })
        if len(pagine) > 1:
            testo += f" Pagina {pagina} di {len(pagine)}."
        if pagina < len(pagine):
            testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= len(pagine):
            collegamenti.append({"label": label, "prompt": f"Leggi il messaggio {etichetta} ID {id_email} pagina {numero}"})
    blocchi.append({"type": "actions", "title": "Messaggio e allegati", "items": collegamenti})
    return risposta(testo, blocchi)


def _lettura_pec_audit(risposta, id_email: str, pagina: int):
    from sqlite3 import OperationalError

    from web.blueprints.pec_pipeline_api import _repo
    from web.services.tenant_paths import TenantDataPathError

    try:
        archivio = _repo(read_only=True)
        dati = archivio.get_message_source_detail(id_email)
    except KeyError:
        return risposta("PEC non trovata nel registro di audit dello studio attivo.")
    except (TenantDataPathError, OperationalError):
        return risposta("Il registro di audit PEC dello studio attivo non è disponibile.")

    messaggio = dati["message"]
    intestazioni = messaggio.get("metadata", {}).get("headers", {})
    campi = [{"label": label, "value": valore} for label, valore in (
        ("Mittente", intestazioni.get("from")), ("Destinatari", intestazioni.get("to")),
        ("Ricezione", messaggio.get("received_at")),
        ("Qualità", messaggio.get("quality_status")),
    ) if valore]
    blocchi = [{
        "type": "client_card", "title": intestazioni.get("subject") or "PEC del registro di audit",
        "subtitle": "PEC da audit", "fields": campi,
    }]
    codice = quote(id_email, safe="")
    collegamenti = [
        {"label": "Apri PEC nella casella", "href": f"/email/?pec_audit={codice}"},
        {"label": "Apri il MIME originale", "href": f"/api/pec/messages/{codice}/mime"},
    ]
    nomi = [allegato["filename"] for allegato in dati["attachments"] if allegato.get("filename")]
    occorrenze_per_nome = Counter(nomi)
    omonimi = {nome for nome, occorrenze in occorrenze_per_nome.items() if occorrenze > 1}
    if omonimi:
        azioni_omonimi, senza_collegamento = _allegati_audit_omonimi(archivio, id_email, codice, omonimi)
        collegamenti.extend(azioni_omonimi)
        for nome in sorted(senza_collegamento):
            campi.append({"label": "Allegati omonimi nel MIME", "value": nome})
    for nome, occorrenze in occorrenze_per_nome.items():
        if occorrenze > 1:
            continue
        collegamenti.append({
            "label": f"Apri allegato · {nome}",
            "href": f"/api/v1/ui/email/source/{codice}?" + urlencode({"name": nome}),
        })
    letto = {
        "bodyText": dati["parsed"].get("body_text", ""),
        "bodyCompletenessLabel": "Testo ricostruito dal registro di audit PEC.",
    }
    return _risposta_con_testo(risposta, letto, "PEC da audit", id_email, pagina, blocchi, collegamenti)


def _allegati_audit_omonimi(archivio, id_email, codice, nomi):
    from hashlib import sha256
    from sqlite3 import OperationalError

    from pct.email_client import GestioneEmailRicevute

    try:
        with archivio.connect() as conn:
            messaggio = archivio.get_message_row(conn, id_email)
            raw = bytes(messaggio["original_mime"])
            impronta = messaggio["mime_sha256"]
    except (KeyError, OperationalError):
        return [], nomi
    if not raw or sha256(raw).hexdigest() != impronta:
        return [], nomi

    allegati = GestioneEmailRicevute._iter_allegati_da_eml(raw)
    corrispondenze = Counter(voce["nome"] for voce in allegati if voce["nome"] in nomi)
    risolti = {nome for nome, occorrenze in corrispondenze.items() if occorrenze > 1}
    azioni = []
    for indice, voce in enumerate(allegati):
        nome = voce["nome"]
        if nome not in risolti:
            continue
        endpoint = f"/api/pec/messages/{codice}/attachments/{indice}"
        azioni.append({
            "label": f"Scarica allegato {indice + 1} · {nome}",
            "href": f"{endpoint}?impronta={impronta}",
        })
    return azioni, nomi - risolti
