"""Lettura delle metriche della piattaforma dalle sezioni native di Osservabilità."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|consulta|leggi) (?:l['’])?osservabilit[àa](?: della piattaforma)?"
    r"(?: (?P<sezione>riepilogo|avvisi|endpoint|ai locale|ocr|funzioni))?"
    r"(?: pagina (?P<pagina>[1-9]\d{0,3}))?[.!?]?",
    re.I,
)
_SEZIONI = {
    "riepilogo": "",
    "avvisi": "Segnali di degrado",
    "endpoint": "Latenza degli endpoint",
    "ai locale": "AI locale",
    "ocr": "Pipeline OCR",
    "funzioni": "Funzioni del prodotto",
}
_PER_PAGINA = 8


def osservabilita_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import current_app, g

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="osservabilita_piattaforma")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Osservabilità IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.is_superadmin:
        if utente and utente.ha_permesso("audit.leggi"):
            return risposta("Il tuo profilo può consultare il Registro attività dello studio.", [{
                "type": "actions", "items": [
                    {"label": "Apri Registro attività", "href": "/registro-attivita"},
                    {"label": "Consulta in Lex", "prompt": "Mostra il Registro attività dello studio"},
                ],
            }])
        return risposta("La consultazione di Osservabilità richiede un account amministratore di piattaforma.")

    from web.services import react_piattaforma_pagine_sistema as sistema

    chiave = (match["sezione"] or "riepilogo").casefold()
    titolo_nativo = _SEZIONI[chiave]
    try:
        quadro = sistema.osservabilita(sistema.costruisci_osservabilita())
        sezione = next(s for s in quadro["sections"] if s["title"] == titolo_nativo)
    except Exception:
        current_app.logger.exception("Lettura dell’Osservabilità di piattaforma tramite Lex non riuscita")
        return risposta("Le metriche di Osservabilità non sono disponibili in questa richiesta.")

    titolo = titolo_nativo or quadro["title"]
    pagina = int(match["pagina"] or 1)
    righe = _blocchi_sezione(sezione, titolo)
    totale = max(1, (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA)
    azioni = [{"label": "Apri Osservabilità", "href": "/admin/osservabilita"}]
    if chiave == "riepilogo":
        azioni.extend({"label": nome, "prompt": f"Mostra l’osservabilità della piattaforma {codice}"}
                     for codice, nome in _SEZIONI.items() if codice != chiave)
    if pagina > totale:
        return risposta(f"{titolo}. Ultima pagina disponibile {totale}.", [{"type": "actions", "items": azioni}])
    for etichetta, prossima in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= prossima <= totale:
            azioni.append({"label": etichetta, "prompt": f"Mostra l’osservabilità della piattaforma {chiave} pagina {prossima}"})
    inizio = (pagina - 1) * _PER_PAGINA
    return risposta(f"{titolo}. Pagina {pagina} di {totale}.", [
        *righe[inizio:inizio + _PER_PAGINA], {"type": "actions", "items": azioni},
    ])


def _blocchi_sezione(sezione: dict, titolo: str) -> list[dict]:
    from .http_depositi_portale import _scheda

    tipo = sezione["kind"]
    if tipo == "table":
        colonne = sezione["columns"]
        return [
            _scheda(riga["cells"][colonne[0]["key"]],
                    [(colonna["label"], riga["cells"][colonna["key"]]) for colonna in colonne[1:]])
            for riga in sezione["rows"]
        ] or [{"type": "client_card", "title": titolo, "items": [sezione["empty"]]}]
    if tipo == "status":
        return [_scheda(riga["title"], [("Stato", riga["statusLabel"]), ("Dettaglio", riga["detail"] or riga["summary"])])
                for riga in sezione["items"]]
    if tipo == "notes":
        return [{"type": "client_card", "title": titolo, "items": sezione["items"]}]
    return [_scheda(titolo, [(riga["label"], riga["value"]) for riga in sezione["items"]])]
