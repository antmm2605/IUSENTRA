"""Validazione, annullamento e riapertura confermati dalla chat."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(valida|annulla|riapri)\s+(?:la\s+)?voce\s+(?:del\s+)?timesheet\s+(.+?)"
    r"(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s*[.!?]?\s*$", re.I,
)
_CONFERMA = re.compile(r"conferma stato voce timesheet ([a-f0-9]{24})", re.I)
_AMBITO = "stato_voce_timesheet"
_STATI = {"valida": ("VALIDATO", "Validata"), "annulla": ("ANNULLATO", "Annullata"), "riapri": ("APERTO", "Aperta")}


def stato_timesheet_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    conferma = _CONFERMA.fullmatch(question.strip())
    if not match and not conferma:
        return None

    import json
    import secrets
    import time

    from flask import current_app, g, session
    from pct.timesheet_sql_writer import TimesheetConflict
    from pct.formatting import format_date_it
    from pct.timesheet import StatoTimesheet
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli, get_timesheet
    from web.services.react_timesheet_bridge import _hours_label, STATUS_LABELS
    from web.services.timesheet_accesso import puo_modificare_stato_timesheet, voce_timesheet_visibile

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="stato_timesheet")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Timesheet IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not puo_modificare_stato_timesheet(utente):
        return risposta("Il profilo attivo non consente di aggiornare lo stato delle ore lavorate.")

    studio = session.get("tenant_slug")
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la voce.")
            gestore = get_timesheet()
            voce = gestore.get(proposta["voce"])
            if not voce or not voce_timesheet_visibile(voce):
                return risposta("La voce non è più visibile.")
            if voce.revisione != proposta["revisione"] or voce.stato == StatoTimesheet.FATTURATO:
                return risposta("La voce è cambiata. Riapri la proposta prima di confermare.")
            nuovo_stato = StatoTimesheet(proposta["stato"])
            percorso.unlink()
            gestore.cambia_stato(voce.id, nuovo_stato)
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la voce.")
        except TimesheetConflict:
            return risposta("La voce è stata modificata da un’altra operazione. Riapri la proposta.")
        except Exception:
            current_app.logger.exception("Conferma stato Timesheet tramite Lex non riuscita")
            return risposta("L’aggiornamento non è stato confermato. Controlla la voce in Ore lavorate.")
        audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
        if audit:
            audit("timesheet.stato", "timesheet", voce.id, dettagli=nuovo_stato.value)
        link = urlencode({"id_voce": voce.id})
        return risposta(f"Stato registrato per «{voce.descrizione}»: {STATUS_LABELS[nuovo_stato.value]}.", [
            {"type": "actions", "title": "Ore lavorate", "items": [
                {"label": "Apri la voce aggiornata", "href": f"/timesheet?{link}#voce-timesheet"},
            ]},
        ])

    verbo, titolo, riferimento = match.groups()
    pratica = None
    if riferimento or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica = candidati[0]

    gestore = get_timesheet()
    titolo = titolo.strip(' “„”«»"')
    if titolo.casefold().startswith("id "):
        voce = gestore.get(titolo[3:].strip())
        candidati = [voce] if voce else []
    else:
        chiave = normalize_text(titolo)
        voci = gestore.per_fascicolo(pratica.id) if pratica else gestore.tutte()
        candidati = [voce for voce in voci if chiave and normalize_text(voce.descrizione) == chiave]
    candidati = [voce for voce in candidati if (not pratica or voce.id_fascicolo == pratica.id)
                 and voce_timesheet_visibile(voce)]
    if not candidati:
        return risposta("Non ho trovato una voce timesheet visibile con questo riferimento.")
    if len(candidati) != 1:
        return risposta("Più voci timesheet corrispondono. Indica l’ID della voce o il fascicolo con l’ufficio giudiziario.")

    voce = candidati[0]
    nuovo_stato, etichetta = _STATI[verbo.casefold()]
    if voce.stato == nuovo_stato:
        return risposta(f"La voce è già nello stato «{etichetta}».")
    if voce.stato == StatoTimesheet.FATTURATO:
        return risposta("La voce è già fatturata. Verifica prima la parcella nella sezione Ore lavorate.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "creato": time.time(), "studio": studio, "utente": str(utente.id),
        "voce": voce.id, "revisione": voce.revisione, "stato": nuovo_stato,
    })
    parametri = urlencode({"id_voce": voce.id, "lex_stato": nuovo_stato, "lex_revisione": voce.revisione})
    campi = [
        {"label": "Stato registrato", "value": STATUS_LABELS.get(voce.stato.value, voce.stato.value)},
        {"label": "Stato proposto", "value": etichetta},
        {"label": "Data", "value": format_date_it(voce.data_attivita)},
        {"label": "Tempo", "value": _hours_label(voce.minuti)},
    ]
    if pratica:
        campi.append({"label": "Fascicolo", "value": pratica.titolo})
    return risposta("Controlla la voce e conferma il cambio di stato.", [
        {"type": "client_card", "title": voce.descrizione, "fields": campi},
        {"type": "actions", "title": "Ore lavorate", "items": [
            {"label": "Conferma il cambio di stato", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma stato voce timesheet {nonce}"},
            {"label": "Verifica lo stato della voce", "href": f"/timesheet?{parametri}#voce-timesheet"},
        ]},
    ])
