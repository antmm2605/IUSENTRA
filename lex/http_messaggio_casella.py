"""Consultazione di PEC e posta ordinaria tramite i lettori della casella nativa."""
from __future__ import annotations

import logging
import re
from hashlib import sha256
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_CARATTERI_PER_PARTE = 4500
_CORRISPONDENZE_PER_PAGINA = 8


def riferimento_messaggio_casella(question: str) -> tuple[str, str, str, int] | None:
    match = re.fullmatch(
        r"\s*(?:leggi(?:mi)?|mostra(?:mi)?|trascrivi(?:mi)?|apri)\s+(?:(?:il )?corpo\s+(?:della |del |di |dell['’])?)?"
        r"(?:(?:la |una |l['’])\s*)?(PEC|e-?mail\s+ordinaria|posta\s+ordinaria)\s+"
        r"(?:(con (?:oggetto|id)|oggetto|id)\s+)?(.+?)(?:\s+parte\s+([1-9]\d{0,4}))?\s*[?!]?\s*",
        question,
        re.I,
    )
    if not match:
        return None
    canale, identificazione, valore, parte = match.groups()
    if not identificazione and not valore.startswith(('“', '«', '"')):
        return None
    tipo = "id" if (identificazione or "").lower() in {"id", "con id"} else "oggetto"
    rettificato = valore.strip(" “„”«»\"")
    if not rettificato or len(rettificato) > (200 if tipo == "id" else 600):
        return None
    return "pec" if canale.lower() == "pec" else "ordinaria", tipo, rettificato, int(parte or 1)


def riferimento_risposta_casella(question: str) -> tuple[tuple[str, str, str, int], str] | None:
    match = re.fullmatch(
        r"(?:rispondi|prepara (?:una )?risposta) (?:alla |all[’']|a )(.+?)"
        r'(?:\s+(?:con )?(?:testo|messaggio)\s+(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»))?'
        r"[.!?]?", question.strip(), re.I,
    )
    if not match:
        return None
    selezione, *testi = match.groups()
    riferimento = riferimento_messaggio_casella(f"Leggi {selezione}")
    if not riferimento:
        return None
    return riferimento, next((testo.strip() for testo in testi if testo is not None), "")


def riferimento_allegato_casella(
    question: str,
) -> tuple[str, str, str, int, str | int, int] | tuple[str, str, str, int, str | int, int, bool, int | None] | None:
    match = re.fullmatch(
        r"\s*(leggi(?:mi)?|mostra(?:mi)?|trascrivi(?:mi)?|apri|sintetizza|riassumi(?:mi)?)\s+(?:l['’]allegato|allegato)\s+"
        r'(?:"([^"]+)"|“([^”]+)”|«([^»]+)»|indice\s+(\d{1,5}))\s+'
        r"(?:della\s+|del(?:la)?\s+|dell['’])(.+?)"
        r"(?:\s+da pagina ([1-9]\d{0,4}) a pagina ([1-9]\d{0,4})"
        r"|\s+pagina\s+([1-9]\d{0,4})(?:\s+parte\s+([1-9]\d{0,4}))?|\s+parte\s+([1-9]\d{0,4}))?"
        r"\s*[?!]?\s*",
        question,
        re.I,
    )
    if not match:
        return None
    azione, dritto, curvo, caporale, indice, selettore, prima, ultima, pagina, parte, sola_parte = match.groups()
    riferimento = riferimento_messaggio_casella(f"Leggi {selettore}")
    if not riferimento:
        return None
    sintesi = azione.casefold().startswith(("sintetizza", "riassumi"))
    if (prima and not sintesi) or (sintesi and (parte or sola_parte)):
        return None
    canale, tipo, valore, _ = riferimento
    nome = (dritto or curvo or caporale or "").strip()
    lettura = canale, tipo, valore, int(parte or sola_parte or 1), int(indice) if indice else nome, int(prima or pagina or 1)
    if sintesi:
        return *lettura, True, int(ultima or pagina) if ultima or pagina else None
    return lettura


def _riferimento_allegato_id(canale: str, id_email: str, indice: int) -> str:
    casella = "della PEC" if canale == "pec" else "dell’email ordinaria"
    return f"l’allegato indice {indice} {casella} con id {id_email}"


def _leggi_allegato_casella(
    path: str, base: str, id_email: str, selettore: str | int, pagina: int, parte: int,
    sintesi: bool = False, ultima: int | None = None,
) -> tuple[str, list[dict]]:
    from pct.email_sql_client import GestioneEmailSQL
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.document_tools import DocumentToolError
    from web.services.email_storage_runtime import create_email_mailbox
    from web.services.react_email_bridge import _attachment_rows

    from .http_documento_cliente import _sintesi_documento, _testo_documento, formatta_testo_documento

    gestore = create_email_mailbox(db_path=path, load_catalog=False, allow_initialize=False)
    email = gestore.get_readonly(id_email) if isinstance(gestore, GestioneEmailSQL) else gestore.get(id_email)
    if not email:
        return "Non ho trovato il messaggio nella casella selezionata.", []
    righe = _attachment_rows(email, base_path=base)
    risultati = [
        riga for riga in righe
        if riga["name"].casefold() == selettore.casefold()
    ] if isinstance(selettore, str) else [riga for riga in righe if riga["index"] == selettore]
    if not risultati:
        return "Non ho trovato l’allegato nel messaggio selezionato.", []
    if len(risultati) > 1:
        indici = ", ".join(str(riga["index"]) for riga in risultati)
        return f"Più allegati hanno questo nome. Ripeti la richiesta usando «allegato indice N». Indici disponibili: {indici}.", []
    allegato = risultati[0]
    indice = allegato["index"]
    nome = allegato["name"]
    originale = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri l’allegato originale", "href": allegato["viewHref"]},
        {"label": "Scarica l’allegato originale", "kind": "download", "href": allegato["downloadHref"]},
    ]}
    dimensione = gestore._size_allegato_info(email.allegati[indice] or {})
    if dimensione > MAX_DOCUMENTO_BYTES:
        return "L’allegato supera il limite del lettore interattivo di IUSENTRA.", [originale]
    try:
        percorso = gestore.percorso_allegato(email, indice)
        if percorso and percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
            return "L’allegato supera il limite del lettore interattivo di IUSENTRA.", [originale]
    except FileNotFoundError:
        pass
    except OSError:
        return "Il contenuto dell’allegato non è disponibile nella casella locale.", []
    try:
        data = gestore.leggi_allegato(email, indice)
    except OSError:
        data = None
    if data is None:
        return "Il contenuto dell’allegato non è disponibile nella casella locale.", []
    if len(data) > MAX_DOCUMENTO_BYTES:
        return "L’allegato supera il limite del lettore interattivo di IUSENTRA.", [originale]
    impronta = sha256(data).hexdigest()
    href = f"{allegato['viewHref']}?impronta={impronta}"
    originale["items"][0]["href"] = href
    originale["items"][1]["href"] = f"{href}&download=1"
    riferimento = _riferimento_allegato_id("pec" if base == "/email" else "ordinaria", id_email, indice)
    try:
        if sintesi:
            messaggio, blocchi = _sintesi_documento(data, nome, pagina, ultima, comando=f"Sintetizza {riferimento}")
            return messaggio, [*blocchi, originale]
        testo, totale, origine, avvisi = _testo_documento(data, nome, pagina)
    except DocumentToolError as exc:
        return f"Il lettore non ha restituito il testo richiesto. {exc}", [originale]
    messaggio, blocchi = formatta_testo_documento(
        testo, totale, origine, avvisi, nome, pagina, parte, comando=f"Leggi {riferimento}",
    )
    return messaggio, [*blocchi, originale]


def _messaggi_con_oggetto(path: str, tenant: str, oggetto: str, pagina: int) -> list[dict]:
    from web.services.email_mailbox_readonly import mailbox_reader
    from web.services.email_storage_runtime import create_email_mailbox
    from web.services.storage_runtime import get_request_storage_runtime

    offset = (pagina - 1) * _CORRISPONDENZE_PER_PAGINA
    limit = _CORRISPONDENZE_PER_PAGINA + 1
    profile = get_request_storage_runtime(path)
    if profile.effective_mode == "JSON" and profile.selected_mode == "JSON":
        gestore = create_email_mailbox(path, allow_initialize=False)
        # Come il catalogo nativo, con lettura senza deduplicazione o risalvataggio.
        matches = [mail for mail in gestore._carica().values() if mail.oggetto.strip().casefold() == oggetto.casefold()]
        matches.sort(key=lambda mail: str(mail.id))
        matches.sort(key=lambda mail: str(mail.data), reverse=True)
        return [mail.to_dict() for mail in matches[offset:offset + limit]]

    with mailbox_reader(path, expected_tenant=tenant) as repo:
        return list(repo.load_by_subject(oggetto, limit=limit, offset=offset).values())


def messaggio_casella_http_payload(
    question: str, canale: str, tipo: str, valore: str, parte: int, allegato: str | int | None = None, pagina: int = 1,
    sintesi: bool = False, ultima: int | None = None, *, risposta_testo: str | None = None,
    pagina_corrispondenze: int = 1,
) -> dict:
    from flask import g


    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="messaggio_casella")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Casella IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di consultare questa casella.")

    if risposta_testo is not None:
        if not utente.ha_permesso("messaggi.scrivi"):
            return risposta("Il profilo attivo non consente di comporre risposte.")
        if len(risposta_testo) > 3000:
            return risposta("Usa al massimo 3000 caratteri per il testo della risposta.")

    from pct.formatting import format_datetime_it
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.react_email_bridge import build_react_email_detail_payload
    from web.services.tenant_paths import _multi_tenant_enabled, tenant_data_path

    pec = canale == "pec"
    base = "/email" if pec else "/email-ordinaria"
    chiave = "EMAIL_CASELLA_DB" if pec else "EMAIL_ORDINARIA_DB"
    default = "./email/casella.json" if pec else "./email/ordinaria.json"
    try:
        path = tenant_data_path(chiave, default, require_tenant=True)
        tenant = _tenant_runtime_label()
        if tipo == "oggetto":
            tenant_casella = tenant if _multi_tenant_enabled() else "single-tenant"
            risultati = _messaggi_con_oggetto(path, tenant_casella, valore, pagina_corrispondenze)
            if not risultati:
                testo = ("Pagina delle corrispondenze non disponibile." if pagina_corrispondenze > 1
                         else "Non ho trovato un messaggio con quell’oggetto nella casella selezionata.")
                return risposta(testo)
            if len(risultati) > 1 or pagina_corrispondenze > 1:
                from .http_documento_cliente import separa_pagina_corrispondenze

                azioni = [{
                    "label": " · ".join(filter(None, (format_datetime_it(r.get("data")), r.get("mittente"), f"ID {r['id']}"))),
                    "href": f"{base}/messaggio/{quote(r['id'], safe='')}",
                } for r in risultati[:_CORRISPONDENZE_PER_PAGINA]]
                domanda_base, _ = separa_pagina_corrispondenze(question)
                domanda_base = domanda_base.rstrip(" .!?")
                if pagina_corrispondenze > 1:
                    azioni.append({
                        "label": "Pagina precedente",
                        "prompt": f"{domanda_base} corrispondenze pagina {pagina_corrispondenze - 1}",
                    })
                if len(risultati) > _CORRISPONDENZE_PER_PAGINA:
                    azioni.append({
                        "label": "Pagina successiva",
                        "prompt": f"{domanda_base} corrispondenze pagina {pagina_corrispondenze + 1}",
                    })
                return risposta(
                    "Più messaggi hanno lo stesso oggetto. Apri quello corretto oppure indica il suo ID nella richiesta. "
                    f"Pagina {pagina_corrispondenze}.",
                    [{"type": "actions", "title": "Messaggi corrispondenti", "items": azioni}],
                )
            valore = risultati[0]["id"]
        if allegato is not None:
            return risposta(*_leggi_allegato_casella(path, base, valore, allegato, pagina, parte, sintesi, ultima))
        dettaglio = build_react_email_detail_payload(
            db_path=path, id_email=valore, base_path=base, compose_path=base + "/scrivi",
            settings_path="/impostazioni?tab=pec" if pec else "/impostazioni?tab=smtp",
            include_telematic=pec, tenant_id=tenant, allow_initialize=False,
        )
    except Exception:
        _LOG.exception("Lettura della casella non riuscita")
        return risposta("La casella non ha restituito il messaggio. Riprova tra poco.")
    if not dettaglio:
        return risposta("Non ho trovato il messaggio nella casella selezionata.")

    item = dettaglio["item"]
    if risposta_testo is not None:
        from email.utils import getaddresses
        from .http_bozza_messaggio import _INDIRIZZO

        if item.get("folder") == "CESTINO":
            return risposta("Ripristina il messaggio dal cestino prima di preparare una risposta.")
        azione = urlsplit(dettaglio["actions"]["reply"])
        campi = parse_qs(azione.query)
        destinatari = getaddresses(campi.get("a", []))
        if len(destinatari) != 1 or not _INDIRIZZO.fullmatch(destinatari[0][1]):
            return risposta("Il messaggio non contiene un indirizzo mittente univoco a cui rispondere.")
        indirizzo = destinatari[0][1]
        oggetto = campi.get("oggetto", [""])[0]
        bozza = urlencode({"a": indirizzo, "oggetto": oggetto, "corpo": risposta_testo})
        return risposta("Risposta preparata per il mittente del messaggio originale.", [
            {"type": "client_card", "title": item["subject"] or "Messaggio originale", "fields": [
                {"label": "ID messaggio", "value": valore}, {"label": "Destinatario", "value": indirizzo},
                {"label": "Oggetto risposta", "value": oggetto},
            ]},
            {"type": "actions", "items": [
                {"label": "Apri risposta nel compositore", "href": f"{base}/scrivi#lex-bozza?{bozza}"},
                {"label": "Apri il messaggio originale", "href": item["operationalHref"]},
            ]},
        ])
    corpo = dettaglio["bodyText"]
    totale = max(1, (len(corpo) + _CARATTERI_PER_PARTE - 1) // _CARATTERI_PER_PARTE)
    fonte = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri il messaggio in casella", "href": item["operationalHref"]},
    ]}
    if (
        isinstance(valore, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", valore)
        and (utente.ha_permesso("messaggi.scrivi") or utente.ha_permesso("admin.configura"))
    ):
        nome_casella = "PEC" if pec else "email ordinaria"
        if item.get("folder") == "CESTINO":
            fonte["items"].append({
                "label": "Prepara ripristino dal cestino", "prompt": f"Ripristina dal cestino il messaggio {nome_casella} id {valore}",
            })
        elif item.get("folder") == "INBOX":
            fonte["items"].append({
                "label": "Prepara risposta",
                "prompt": f"Rispondi a {nome_casella} id {valore}",
            })
            fonte["items"].append({
                "label": "Prepara segna come non letto", "prompt": f"Segna come non letto il messaggio {nome_casella} id {valore}",
            })
    if pec:
        azioni_audit = (dettaglio.get("pecAudit") or {}).get("quickActions") or {}
        riesame = azioni_audit.get("runAudit") or ""
        if utente.ha_permesso("messaggi.scrivi") and (
            match := re.fullmatch(r"/api/pec/messages/([a-zA-Z0-9_-]+)/riesegui-controllo", riesame)
        ):
            fonte["items"].append({
                "label": "Riesegui il controllo PEC", "prompt": f"Riesegui il controllo della PEC audit ID {match[1]}",
            })
        if utente.ha_permesso("messaggi.scrivi") and (
            match := re.fullmatch(r"/api/pec/email/([a-zA-Z0-9_-]+)/acquisisci", riesame)
        ):
            fonte["items"].append({
                "label": "Acquisisci PEC per il controllo", "prompt": f"Acquisisci la PEC locale ID {match[1]}",
            })
        mime = azioni_audit.get("openMime") or ""
        if match := re.fullmatch(r"/api/pec/messages/([a-zA-Z0-9_-]+)/mime", mime):
            fonte["items"].append({"label": "Apri il MIME PEC originale", "href": mime})
            fonte["items"].append({
                "label": "Leggi il rapporto di controllo",
                "prompt": f"Leggi il rapporto di controllo della PEC audit ID {match[1]}",
            })
            if utente.ha_permesso("scadenziario.leggi"):
                fonte["items"].append({
                    "label": "Mostra proposta di scadenza", "prompt": f"Mostra la proposta di scadenza della PEC audit ID {match[1]}",
                })
        mancante = azioni_audit.get("requestMissingAttachment") or ""
        if utente.ha_permesso("messaggi.scrivi") and (
            match := re.fullmatch(r"/api/pec/messages/([a-zA-Z0-9_-]+)/richiedi-allegato-mancante", mancante)
        ):
            fonte["items"].append({
                "label": "Prepara richiesta allegati mancanti",
                "prompt": f"Prepara la richiesta per gli allegati mancanti della PEC audit ID {match[1]}",
            })
        salva = azioni_audit.get("saveMatter") or ""
        if utente.ha_permesso("fascicoli.leggi") and utente.ha_permesso("fascicoli.scrivi") and (
            match := re.fullmatch(r"/api/pec/messages/([a-zA-Z0-9_-]+)/salva-fascicolo", salva)
        ):
            fonte["items"].append({
                "label": "Archivia nel fascicolo", "prompt": f"Archivia la PEC audit ID {match[1]}",
            })
    if parte > totale:
        return risposta(f"Il testo disponibile è suddiviso in {totale} parti.", [fonte])
    blocchi = [{"type": "client_card", "title": item["subject"] or "Messaggio", "fields": [
        {"label": etichetta, "value": item[chiave]} for chiave, etichetta in (
            ("sender", "Mittente"), ("recipients", "Destinatari"), ("timeLabel", "Data"), ("folder", "Cartella"),
        ) if item.get(chiave)
    ]}]
    if corpo:
        inizio = (parte - 1) * _CARATTERI_PER_PARTE
        blocchi.append({
            "type": "document_text", "title": "Corpo del messaggio", "subtitle": f"Parte {parte} di {totale}",
            "text": corpo[inizio:inizio + _CARATTERI_PER_PARTE], "items": [dettaglio["bodyCompletenessLabel"]],
        })
    for allegato in dettaglio["attachments"]:
        scheda = {
            "type": "client_card", "title": allegato["name"], "subtitle": allegato["sizeLabel"],
            "url": allegato["viewHref"], "items": [allegato["statusLabel"]] if allegato["statusLabel"] else [],
        }
        if allegato["viewHref"]:
            riferimento = _riferimento_allegato_id(canale, valore, allegato["index"])
            scheda["actions"] = [
                {"label": "Leggi l’allegato", "prompt": f"Leggi {riferimento}"},
                {"label": "Sintetizza l’allegato", "prompt": f"Sintetizza {riferimento}"},
            ]
            if allegato["downloadHref"]:
                scheda["actions"].append({
                    "label": "Scarica l’allegato originale", "kind": "download", "href": allegato["downloadHref"],
                })
        blocchi.append(scheda)
    blocchi.append(fonte)
    descrizione = "Ho consultato il messaggio archiviato in casella." if corpo else "Il corpo del messaggio non è disponibile nella casella."
    if parte < totale:
        descrizione += f" Per continuare, ripeti la richiesta con «parte {parte + 1}»."
    return risposta(descrizione, blocchi)
