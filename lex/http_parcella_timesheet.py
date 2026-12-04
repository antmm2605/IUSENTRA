"""Preparazione e conferma della parcella per voci validate del timesheet."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_DATA = r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
_RICHIESTA = re.compile(
    r"\s*(?:prepara|genera|crea)\s+(?:(?:la|una)\s+)?parcella\s+(?:dal timesheet|dalle ore validate)"
    r"\s+(?:del|per il|della|delle)\s+(cliente|fascicolo|pratica|voce|voci)\s+(.+?)"
    rf"(?:\s+dal\s+({_DATA})\s+al\s+({_DATA}))?"
    rf"(?:\s*;\s*scadenza\s+({_DATA}))?\s*[.!?]?\s*$",
    re.I,
)


_AMBITO = "parcella_timesheet"
_CONFERMA = re.compile(r"conferma parcella timesheet ([a-f0-9]{24})", re.I)


def _data_iso(valore: str) -> str:
    return (datetime.strptime(valore, "%d/%m/%Y").date() if "/" in valore else date.fromisoformat(valore)).isoformat()


def parcella_timesheet_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    conferma = _CONFERMA.fullmatch(question.strip().rstrip(".!?"))
    if not (match or conferma):
        return None

    from flask import current_app, g, session
    from pct.economic_pipeline import select_billable_timesheet_entries
    from pct.formatting import format_euro_it
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from pct.timesheet_sql_writer import TimesheetConflict
    from web.helpers import get_clienti, get_fascicoli, get_timesheet
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_timesheet_bridge import _hours_label
    from web.services.timesheet_accesso import revisione_voci_parcella, voce_timesheet_visibile

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="parcella_timesheet")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Timesheet IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(key) for key in ("agenda.leggi", "fatturazione.scrivi")):
        return risposta("Il profilo attivo non consente di predisporre parcelle dalle ore lavorate.")

    identita = {"utente": str(utente.id), "studio": session.get("tenant_slug")}
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(chiave) != valore for chiave, valore in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        try:
            revisioni = proposta["revisioni"]
            esito = current_app.extensions["genera_parcella_timesheet"](
                list(revisioni), revisioni=revisioni, data_scadenza=proposta["data_scadenza"],
            )
        except TimesheetConflict:
            return risposta("Le voci selezionate sono cambiate. Riapri la proposta da Lex.")
        except (KeyError, PermissionError):
            return risposta("La selezione delle ore lavorate non è più disponibile.")
        except ValueError as exc:
            return risposta(str(exc))
        return risposta(esito["message"], [{"type": "actions", "title": "Parcella", "items": [
            {"label": "Apri la parcella", "href": esito["redirect"]},
        ]}])

    ambito, riferimento, dal_raw, al_raw, scadenza_raw = match.groups()
    riferimento = riferimento.strip(' “„”«»"')
    try:
        dal, al = (_data_iso(dal_raw), _data_iso(al_raw)) if dal_raw else ("", "")
    except ValueError:
        return risposta("Indica date valide per il periodo delle ore lavorate.")
    if dal > al:
        return risposta("La data iniziale deve precedere o coincidere con quella finale.")
    try:
        data_scadenza = _data_iso(scadenza_raw) if scadenza_raw else ""
    except ValueError:
        return risposta("Indica una data di scadenza valida.")

    gestore = get_timesheet()
    selezione_esplicita = ambito.casefold() in {"voce", "voci"}
    if ambito.casefold() == "voci":
        ids = re.split(r"\s*,\s*", re.sub(r"^id\s+", "", riferimento, flags=re.I))
        if not 2 <= len(ids) <= 100 or any(not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,127}", fid, re.I) for fid in ids):
            return risposta("Indica da 2 a 100 ID di voci timesheet separati da virgole.")
        if len(set(ids)) != len(ids):
            return risposta("Indica ciascuna voce del timesheet una sola volta.")
        voci = [gestore.get(fid) for fid in ids]
        if any(voce is None or not voce_timesheet_visibile(voce) for voce in voci):
            return risposta("Una o più voci del timesheet non sono disponibili.")
        scope = {"id_voci": ",".join(ids)}
        titolo = "Voci timesheet selezionate"
    elif ambito.casefold() == "voce":
        id_voce = re.fullmatch(r"id\s+([a-z0-9][a-z0-9_-]{0,127})", riferimento, re.I)
        voce = gestore.get(id_voce[1]) if id_voce else None
        if not voce or not voce_timesheet_visibile(voce):
            return risposta("Indica l’ID di una voce del timesheet visibile.")
        scope = {"id_voce": voce.id}
        voci = [voce]
        titolo = voce.descrizione
    elif ambito.casefold() == "cliente":
        clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        candidati = clienti_per_riferimento(list(clienti), normalize_text(riferimento))
        if len(candidati) != 1:
            return risposta("Indica un solo cliente visibile, usando il nome completo o il codice fiscale.")
        cliente = candidati[0]
        scope = {"id_cliente": cliente.id}
        voci = gestore.per_cliente(cliente.id)
        titolo = cliente.nome_completo
    else:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        fascicolo = candidati[0]
        scope = {"id_fascicolo": fascicolo.id}
        voci = gestore.per_fascicolo(fascicolo.id)
        titolo = fascicolo.titolo

    selezione = select_billable_timesheet_entries([
        voce for voce in voci if (not dal or dal <= voce.data_attivita[:10] <= al) and voce_timesheet_visibile(voce)
    ])
    if not selezione.ready:
        return risposta(selezione.issues[0])
    if selezione_esplicita and len(selezione.entries) != len(voci):
        return risposta("La selezione comprende voci fuori periodo, non validate o non fatturabili.")
    if not selezione.id_cliente:
        return risposta("Collega le ore validate a un cliente prima di predisporre la parcella.")

    scope.update(stato="VALIDATO", fatturabile="1", lex_parcella=revisione_voci_parcella(selezione.entries))
    if dal:
        scope.update(data_da=dal, data_a=al)
    campi = [
        {"label": "Voci validate fatturabili", "value": str(len(selezione.entries))},
        {"label": "Tempo", "value": _hours_label(sum(voce.minuti for voce in selezione.entries))},
        {"label": "Valore delle attività", "value": format_euro_it(selezione.valore_totale)},
    ]
    if data_scadenza:
        campi.append({"label": "Data di scadenza", "value": data_scadenza})
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        **identita, "creato": time.time(), "data_scadenza": data_scadenza,
        "revisioni": {voce.id: voce.revisione for voce in selezione.entries},
    })
    return risposta("Verifica le voci prima di generare la parcella dalle ore lavorate.", [
        {"type": "client_card", "title": titolo, "fields": campi},
        {"type": "actions", "title": "Parcella", "items": [
            {"label": "Verifica le voci per la parcella", "href": "/timesheet?" + urlencode(scope) + "#parcella-timesheet"},
            {"label": "Conferma parcella timesheet", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma parcella timesheet {nonce}"},
        ]},
    ])
