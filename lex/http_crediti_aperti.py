"""Lettura dei crediti e degli incassi dal cruscotto dello studio."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?P<verbo>mostra(?:mi)?|elenca(?:mi)?|consulta|quali sono|esporta|scarica(?:mi)?)\s+(?:(?:il|lo|i|gli|le)\s+)?"
    r"(?P<tipo>crediti aperti|credito aperto|insoluti|scaduto|fatture scadute da incassare"
    r"|fatture da incassare|parcelle da incassare|da incassare|incassato dell['’]anno|incassi dell['’]anno)"
    r"(?:\s+(?:del|per il) cliente\s+(?P<cliente>.+?))?(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?(?:\s+in csv)?",
    re.I,
)
_GRUPPI = {
    "crediti aperti": "crediti", "credito aperto": "crediti",
    "insoluti": "scaduto", "scaduto": "scaduto", "fatture scadute da incassare": "scaduto",
    "fatture da incassare": "da_incassare", "parcelle da incassare": "da_incassare", "da incassare": "da_incassare",
}
_PER_PAGINA = 8


def crediti_aperti_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".!?").rstrip())
    if not richiesta:
        return None

    from flask import current_app, g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_fatturazione, get_pagamenti
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_fatturazione_bridge import documenti_archivio_visibili
    from web.services.react_incassi_pagamenti_bridge import build_react_incassi_pagamenti_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="crediti_aperti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Incassi e pagamenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare crediti e incassi.")
    gruppo = _GRUPPI.get(richiesta["tipo"].casefold(), "incassato")
    indici = {"da_incassare", "scaduto"} if gruppo == "crediti" else {gruppo}
    try:
        clienti_ammessi = loader_clienti_visibili(get_clienti)
        clienti = {cliente.id: cliente for cliente in clienti_ammessi().tutti(stato=None)}
        filtri = {}
        if richiesta["cliente"]:
            riferimento = normalize_text(richiesta["cliente"].strip(' “„”«»"'))
            codice_fiscale = re.fullmatch(r"codice fiscale ([a-z0-9]+)", riferimento)
            if codice_fiscale:
                candidati = [cliente for cliente in clienti.values()
                             if normalize_text(cliente.codice_fiscale) == codice_fiscale[1]]
            else:
                candidati = clienti_per_riferimento(list(clienti.values()), riferimento)
            if len(candidati) != 1:
                return risposta("Indica un solo cliente visibile, usando il nome completo, il codice fiscale o l’ID.")
            filtri["id_cliente"] = candidati[0].id
        fatturazione = get_fatturazione()
        vista = build_react_incassi_pagamenti_payload(
            get_fatturazione=lambda: fatturazione, get_pagamenti=get_pagamenti,
            get_clienti=clienti_ammessi, current_user=utente,
        )
        carica_fascicolo = get_fascicoli().get if utente.ha_permesso("fascicoli.leggi") else None
        documenti, _ = documenti_archivio_visibili(
            fatturazione.tutte(), filtri, clienti=clienti, carica_fascicolo=carica_fascicolo,
        )
    except Exception:
        current_app.logger.exception("Lettura dei crediti da Lex non riuscita")
        return risposta("L’archivio degli incassi non è disponibile. Riprova il caricamento.")

    disponibili = {f"parcella:{voce.id}" for voce in documenti}
    righe = [r for r in vista["cardRecords"] if r["id"] in disponibili and indici.intersection(r["metricIds"])]
    if richiesta["verbo"].casefold().startswith(("esporta", "scarica")):
        if vista["warnings"]:
            return risposta("Gli archivi necessari per l’esportazione non sono verificabili.")
        if not righe:
            return risposta("Non risultano documenti visibili da esportare per questo riepilogo.")
        query = urlencode({"riepilogo": gruppo, **filtri})
        return risposta(f"Documenti di Incassi e pagamenti nel CSV {len(righe)}.", [{
            "type": "actions", "title": "Incassi e pagamenti", "items": [{
                "label": "Scarica il CSV di Incassi e pagamenti", "href": "/api/v1/ui/incassi-pagamenti/esporta?" + query,
            }],
        }])
    pagina = int(richiesta["pagina"] or 1)
    pagine = max(1, (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA)
    if pagina > pagine:
        return risposta(f"I documenti visibili sono disponibili in {pagine} pagine.")
    campi = [{"label": metrica["label"], "value": str(metrica["value"])}
             for metrica in vista["metrics"] if metrica["id"] in indici]
    blocchi = [{"type": "client_card", "title": "Totali dello studio", "fields": campi}]
    links = [{"label": "Apri Incassi e pagamenti", "href": "/incassi-pagamenti?" + urlencode({"riepilogo": gruppo})}]
    offset = (pagina - 1) * _PER_PAGINA
    for riga in righe[offset:offset + _PER_PAGINA]:
        valori = (
            ("Cliente", riga["customer"]), ("Stato", riga["stateLabel"]), ("Data documento", riga["dateLabel"]),
            ("Incassato nell’anno", riga["annualReceivedDisplay"] if gruppo == "incassato" else ""),
            ("Residuo", (riga["residualDisplay"] or riga["amountDisplay"]) if gruppo != "incassato" else ""),
        )
        blocchi.append({"type": "client_card", "title": riga["label"], "fields": [
            {"label": campo, "value": valore} for campo, valore in valori if valore
        ]})
        links.append({
            "label": f"Apri gli incassi di {riga['label']}",
            "href": "/fatturazione?" + urlencode({"id_documento": riga["id"].partition(":")[2], "tab": "incassi"}),
        })
    if pagine > 1:
        comando = f"Mostra {richiesta['tipo']}"
        if cliente_id := filtri.get("id_cliente"):
            comando += f" del cliente ID {cliente_id}"
        if pagina > 1:
            links.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
        if pagina < pagine:
            links.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "title": "Incassi e pagamenti", "items": links})
    testo = f"Documenti visibili {len(righe)}. Pagina {pagina} di {pagine}." if righe else "Non risultano documenti visibili per il riepilogo richiesto."
    if any(warning["code"] == "fatturazione_non_disponibile" for warning in vista["warnings"]):
        testo += " I totali del cruscotto sono da riscontrare."
    return risposta(testo, blocchi)
