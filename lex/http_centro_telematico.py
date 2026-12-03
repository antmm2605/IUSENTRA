"""Lettura della cabina telematica e dei suoi presidi in Lex."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca|leggi|apri)\s+(?:(?:il|la)\s+)?"
    r"(?:centro servizi telematici|cabina telematica)"
    r"(?:\s+(pst|pdp|pat|ptt))?"
    r"(?:\s+(esiti in attesa|import incompleti|anomalie|bloccati|predeposito|pratiche recenti|attività recenti))?"
    r"\s*[?!]?\s*$",
    re.I,
)
_SEZIONI = {
    "esiti in attesa": "pendingOutcomes", "import incompleti": "incompleteImports",
    "anomalie": "warnings", "bloccati": "blockedCases", "predeposito": "predeposito",
    "pratiche recenti": "recentCases", "attività recenti": "recentEvents",
}


def centro_telematico_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.formatting import format_datetime_it
    from web.blueprints.api_v1_react import _leggi_centro_telematico
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente

    titolo = "Centro Servizi Telematici"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="centro_telematico")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i fascicoli telematici.")

    filtro = None
    if not accesso_globale_clienti():
        condivisi = clienti_condivisi_con_utente()

        def filtro(fascicoli: list) -> list:
            return [f for f in fascicoli if not f.id_cliente or str(f.id_cliente) in condivisi]

    g._react_telematico_failures = []
    quadro = _leggi_centro_telematico(filtro_fascicoli=filtro)
    portale, sezione = ((valore or "").casefold() for valore in match.groups())
    summary = quadro["summary"]
    riepilogo = _scheda(titolo, [
        ("Pratiche", summary["total"]), ("Esiti in attesa", summary["pendingOutcomes"]),
        ("Import incompleti", summary["incompleteImports"]), ("Anomalie", summary["warnings"]),
        ("Bloccati", summary["blocked"]),
    ] if not portale else [])
    riepilogo["actions"] = [{"label": "Apri il Centro Servizi Telematici",
                            "href": f"/telematico?focus={portale}" if portale else "/telematico"}]
    blocchi = [riepilogo]
    if g.get("_react_telematico_failures"):
        blocchi.append(_scheda("Dati parziali", [
            ("Dettaglio", "Alcune fonti del Centro non erano disponibili al momento della lettura."),
        ]))
    for avviso in quadro["notices"]:
        blocchi.append(_scheda(avviso["title"], [("Dettaglio", avviso["body"])]))
    if not sezione:
        for canale in quadro["channels"]:
            if portale and portale != canale["id"]:
                continue
            scheda = _scheda(canale["label"], [
                ("Stato registrato", canale["statusText"]), ("Ambiente", canale["environmentLabel"]),
                ("Pratiche", canale["cases"]), ("Import completati", canale["importCompleted"]),
                ("Da presidiare", canale["attentionNeeded"]), ("Ultimo aggiornamento", format_datetime_it(canale["lastSyncAt"])),
                ("Modalità di accesso", " · ".join(canale["badges"])),
            ])
            scheda["actions"] = [{"label": "Apri il canale", "href": canale["homeHref"]}]
            blocchi.append(scheda)
        return risposta("Stato dei canali nel Centro Servizi Telematici.", blocchi)

    chiave = _SEZIONI[sezione]
    elementi = quadro.get(chiave, quadro["controlTower"].get(chiave, []))
    for elemento in elementi:
        if portale and portale != elemento["portal"]:
            continue
        scheda = _scheda(elemento["title"], [
            ("Canale", elemento.get("portalLabel") or elemento["portal"].upper()),
            ("Dettaglio", elemento["subtitle"]), ("Oggetto", elemento.get("subject")),
            ("Stato", elemento.get("statusText") or elemento.get("badge")),
            ("Documenti", elemento.get("documentsCount")), ("Attività aperte", elemento.get("openTasks")),
            ("Data", format_datetime_it(elemento.get("timestamp") or elemento.get("syncedAt"))),
        ])
        scheda["actions"] = [{"label": "Apri il fascicolo", "href": elemento["href"]}]
        blocchi.append(scheda)
    presenti = any(not portale or portale == elemento["portal"] for elemento in elementi)
    return risposta(f"Centro Servizi Telematici · {sezione}." if presenti
                    else f"Nessuna voce nella sezione {sezione} della cabina.", blocchi)
