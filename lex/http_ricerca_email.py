"""Ricerca per intestazione nella casella PEC o email ordinaria dello studio."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:cerca(?:mi)?|trova(?:mi)?|elenca(?:mi)?|mostra(?:mi)?)\s+"
    r"(?:(?:le|la)\s+|l['’])?(PEC|e-?mail ordinar(?:ia|ie))"
    r"(?:\s+(?:con\s+)?(?:per\s+)?(oggetto|mittente|da|testo)\s+(.+?))?"
    r"(?:\s+(non lett[ae]|lett[ae]))?"
    r"(?:\s+cartella (inbox|ricevute|inviati|cestino|bozze))?"
    r"(?:\s+(con allegati))?"
    r"(?:\s+dal ([0-9]{4}-[0-9]{2}-[0-9]{2}) al ([0-9]{4}-[0-9]{2}-[0-9]{2}))?"
    r"((?:\s*;\s*(?:solo PEC/PST|solo con auto-esiti registrati|solo da presidiare|esito PCT [a-z0-9_-]+))*)"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def filtri_ricerca_email(match: re.Match[str], *, lettura_multipla: bool = False) -> tuple[bool, int, dict[str, str]]:
    canale, campo, filtro, lettura, cartella, allegati, dal, al, telematici, pagina_raw = match.groups()
    if dal:
        try:
            data_iniziale, data_finale = date.fromisoformat(dal), date.fromisoformat(al)
        except ValueError as exc:
            raise ValueError("Indica date valide nel formato AAAA-MM-GG.") from exc
        if data_iniziale > data_finale:
            raise ValueError("La data iniziale deve precedere o coincidere con quella finale.")
    if lettura_multipla and campo and not re.fullmatch(r'"[^"\r\n]+"|“[^”\r\n]+”', filtro.strip()):
        raise ValueError("Racchiudi tra virgolette il testo, l’oggetto o il mittente.")
    filtro = (filtro or "").strip().strip('“„”«»"').strip()
    if campo and (not filtro or len(filtro) > 240):
        raise ValueError("Indica un testo, un oggetto o un mittente di massimo 240 caratteri.")
    ordinaria = canale.casefold() != "pec"
    if ordinaria and telematici:
        raise ValueError("I filtri per PEC/PST ed esiti PCT sono disponibili nella casella PEC.")
    criteri_pec = [voce.strip().casefold() for voce in telematici.split(";") if voce.strip()]
    esiti_pct = [voce.removeprefix("esito pct ").upper() for voce in criteri_pec if voce.startswith("esito pct ")]
    if len(esiti_pct) > 1:
        raise ValueError("Indica un solo esito PCT per ricerca.")
    esito_pct = esiti_pct[0] if esiti_pct else ""
    solo_pst = "solo pec/pst" in criteri_pec
    solo_collegate = "solo con auto-esiti registrati" in criteri_pec
    solo_da_presidiare = "solo da presidiare" in criteri_pec

    pagina = int(pagina_raw or 1)
    campo = (campo or "").casefold()
    stato = "" if not lettura else "NON_LETTA" if lettura.casefold().startswith("non ") else "LETTA"
    cartella_esplicita = bool(cartella)
    cartella = (cartella or ("INBOX" if lettura_multipla else "TUTTE")).upper()
    if cartella == "RICEVUTE":
        cartella = "INBOX"
    if lettura_multipla and (cartella != "INBOX" or pagina_raw):
        raise ValueError("Usa i filtri della posta in arrivo senza indicare una pagina.")
    filtri = {
        "cartella": cartella, "stato": stato,
        "oggetto": filtro if campo == "oggetto" else "",
        "mittente": filtro if campo in {"da", "mittente"} else "",
        "q": filtro if campo == "testo" else "",
        "con_allegati": "1" if allegati else "",
        "data_da": dal or "", "data_a": al or "",
        "pst": "1" if solo_pst else "", "collegate": "1" if solo_collegate else "",
        "da_presidiare": "1" if solo_da_presidiare else "", "stato_pct": esito_pct,
    }
    if lettura_multipla and not cartella_esplicita and not any(
        valore for chiave, valore in filtri.items() if chiave != "cartella"
    ):
        raise ValueError("Indica almeno un criterio o scrivi «nella posta in arrivo» per selezionare l’intera cartella.")
    return ordinaria, pagina, filtri


def ricerca_email_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.email_mailbox_repository import MailboxNotInitialized
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.react_email_bridge import build_react_email_payload
    from web.services.tenant_paths import TenantDataPathError, tenant_data_path

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="ricerca_email")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di leggere le comunicazioni.")

    try:
        ordinaria, pagina, filtri = filtri_ricerca_email(match)
    except ValueError as exc:
        return risposta(str(exc))
    base = "/email-ordinaria" if ordinaria else "/email"
    chiave = "EMAIL_ORDINARIA_DB" if ordinaria else "EMAIL_CASELLA_DB"
    try:
        db_path = tenant_data_path(chiave, require_tenant=True)
        if not db_path:
            return risposta("La casella dello studio attivo non è disponibile.")
        dati = build_react_email_payload(
            db_path=db_path, base_path=base, compose_path=f"{base}/scrivi", include_telematic=not ordinaria,
            tenant_id=_tenant_runtime_label(), folder=filtri["cartella"], sola_lettura=True,
            oggetto=filtri["oggetto"], mittente=filtri["mittente"],
            query=filtri["q"], con_allegati=bool(filtri["con_allegati"]), stato=filtri["stato"],
            data_da=filtri["data_da"], data_a=filtri["data_a"],
            solo_pst=bool(filtri["pst"]), solo_collegate=bool(filtri["collegate"]),
            solo_da_presidiare=bool(filtri["da_presidiare"]), stato_pct=filtri["stato_pct"],
            limit=_PER_PAGINA, offset=(pagina - 1) * _PER_PAGINA,
        )
    except (TenantDataPathError, MailboxNotInitialized):
        return risposta("La casella dello studio attivo non è disponibile.")

    totale = dati["summary"]["filtered"]
    canale_label = "email ordinaria" if ordinaria else "PEC"
    url = f"{base}/?" + urlencode({chiave: valore for chiave, valore in filtri.items() if valore})
    apri_ricerca = {"label": f"Apri la ricerca in {canale_label}", "href": url}
    if not totale:
        return risposta(f"Nessun messaggio corrispondente nella casella {canale_label}.", [
            {"type": "actions", "items": [apri_ricerca]},
        ])
    pagine = (totale + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"I {totale} messaggi trovati sono disponibili in {pagine} pagine.")
    blocchi = []
    azioni = [apri_ricerca]
    puo_modificare = utente.ha_permesso("messaggi.scrivi") or utente.ha_permesso("admin.configura")
    for voce in dati["items"]:
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("sender", "Mittente"), ("timeLabel", "Data"), ("folder", "Cartella"),
        ) if voce.get(key)]
        scheda = {"type": "client_card", "title": voce["subject"], "fields": campi}
        ident = str(voce.get("id") or "")
        if puo_modificare and re.fullmatch(r"[a-z0-9_-]{1,200}", ident, re.I):
            stato_corrente = voce.get("status")
            if voce.get("folder") == "INBOX" and stato_corrente in {"LETTA", "NON_LETTA"}:
                verbo = "Segna come letto" if stato_corrente == "NON_LETTA" else "Segna come non letto"
                scheda["actions"] = [{"label": verbo, "prompt": f"{verbo} il messaggio {canale_label} ID {ident}"}]
            elif voce.get("folder") == "CESTINO":
                verbo = "Ripristina dal cestino"
                scheda["actions"] = [{"label": verbo, "prompt": f"{verbo} il messaggio {canale_label} ID {ident}"}]
        blocchi.append(scheda)
        if voce.get("auditOnly") and ident.startswith("pec-audit:"):
            azioni.append({"label": f"Apri · {voce['subject']}", "href": voce["operationalHref"]})
            azioni.append({"label": f"Leggi in chat · {voce['subject']}", "prompt": f"Leggi la PEC da audit ID {ident.removeprefix('pec-audit:')}"})
        elif href := voce.get("detailHref"):
            azioni.append({"label": f"Apri · {voce['subject']}", "href": href})
            azioni.append({"label": f"Leggi in chat · {voce['subject']}", "prompt": f"Leggi {href}"})
    base_domanda = re.sub(r"\s+pagina [1-9]\d{0,4}$", "", question.strip(" !?"), flags=re.I)
    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            azioni.append({"label": label, "prompt": f"{base_domanda} pagina {numero}"})
    if azioni:
        blocchi.append({"type": "actions", "title": "Messaggi trovati", "items": azioni})
    testo = f"Messaggi trovati nella casella {canale_label} {totale}. Pagina {pagina} di {pagine}."
    return risposta(testo, blocchi)
