"""Lettura della lavorazione nativa di appuntamenti e scadenze visibili."""
from __future__ import annotations

import re
from urllib.parse import quote

from flask import current_app, g

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra|consulta|leggi) (?:la )?lavorazione "
    r"(?P<tipo>dell[’']appuntamento|dell[’']impegno|della scadenza) id (?P<id>[a-z0-9_-]+)",
    re.I,
)


def lavorazione_agenda_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not match:
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="lavorazione_agenda")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Lavorazione Agenda", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare l’Agenda.")

    from web.helpers import get_agenda, get_fascicoli, get_scadenziario
    from web.services.agenda_accesso import appuntamento_visibile
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile

    def scadenza_consultabile(scadenza) -> bool:
        if not scadenza or not proposta_scadenza_visibile(scadenza, get_fascicoli):
            return False
        cliente = getattr(scadenza, "id_cliente", "")
        return not cliente or cliente_visibile(cliente)

    identificativo = match["id"]
    scadenziario = get_scadenziario() if utente.ha_permesso("scadenziario.leggi") else None
    if match["tipo"].casefold() == "della scadenza":
        impegno = scadenziario.get(identificativo) if scadenziario else None
        if not scadenza_consultabile(impegno):
            return risposta("Scadenza non disponibile.")
        evento_id = f"scadenza-{impegno.id}"
        etichetta, route = "Scadenza", "scadenziario"
    else:
        impegno = get_agenda().get(identificativo)
        if not impegno or not appuntamento_visibile(impegno, get_fascicoli):
            return risposta("Appuntamento non disponibile.")
        evento_id = impegno.id
        etichetta, route = "Appuntamento", "agenda"
    vista = current_app.view_functions["api_v1_react.agenda_lavorazione"]
    response = current_app.make_response(vista(event_id=evento_id))
    dati = response.get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "Lavorazione non disponibile.")

    riepilogo = _scheda(impegno.titolo, [
        (f"ID {etichetta.lower()}", impegno.id), ("Arrivo comunicazione", dati.get("arrivo")),
        ("Prossimo passo registrato", dati.get("prossimo")),
    ])
    blocchi = [riepilogo]
    collegamento = dati.get("collegamento") or {}
    if collegamento.get("link"):
        from pct.notifications.web_push import safe_remote_hearing_url

        url = safe_remote_hearing_url({
            "remoteHearingUrl": collegamento["link"],
            "remoteHearingVerified": collegamento.get("verificato") == "sì",
            "remoteHearingSource": getattr(impegno, "remote_hearing_source", ""),
        })
        verificato = url.startswith("https://")
        scheda_remota = _scheda("Collegamento remoto", [
            ("Stato", "Verificato" if verificato else "Da verificare"),
            ("Piattaforma", collegamento.get("piattaforma")),
            ("ID riunione", collegamento.get("idRiunione") if verificato else ""),
            ("Codice di accesso", collegamento.get("codice") if verificato else ""),
        ])
        if verificato:
            scheda_remota["actions"] = [{"label": "Apri collegamento verificato", "href": url}]
        blocchi.append(scheda_remota)

    if scadenziario is not None:
        for proposta in dati.get("proposte", []):
            scadenza = scadenziario.get(proposta["id"])
            if not scadenza_consultabile(scadenza):
                continue
            scheda = _scheda(proposta["titolo"], [
                ("Data proposta", proposta["dataEtichetta"]), ("ID scadenza", proposta["id"]),
                ("Spiegazione", proposta["spiegazione"]),
            ])
            if utente.ha_permesso("scadenziario.scrivi"):
                scheda["actions"] = [
                    {"label": "Prepara conferma", "prompt": f"Conferma la proposta di scadenza id {scadenza.id}"},
                    {"label": "Prepara scarto", "prompt": f"Scarta la proposta di scadenza id {scadenza.id}"},
                ]
            blocchi.append(scheda)
    blocchi.append({"type": "actions", "title": "Agenda", "items": [{
        "label": f"Apri {etichetta.lower()}", "href": f"/{route}/{quote(impegno.id, safe='')}",
    }]})
    return risposta("Lavorazione registrata nell’Agenda di IUSENTRA.", blocchi)
