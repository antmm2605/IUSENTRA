"""Ricerca ed esportazione del catalogo telematico nativo."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"\s*(?P<azione>mostra(?:mi)?|consulta|elenca|cerca|leggi|esporta|scarica)\s+(?:(?:le|i|il|l')\s*)?"
    r"(?:l['’])?(?P<ambito>archivio telematico|pratiche telematiche|presidi telematici)"
    r"(?:\s+(?P<portale>pst e pdp|pst|pdp|pat|ptt|altro))?"
    r"(?:\s+(?:cerca|con)\s+(?P<cerca>.+?))?(?:\s+pagina (?P<pagina>[1-9]\d{0,6}))?\s*[?!]?\s*$",
    re.I,
)


def catalogo_telematico_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import current_app, g
    from pct.formatting import format_datetime_it
    from web.blueprints.api_v1_react import (
        _fascicoli_catalogo_telematico, _prepara_export_catalogo_telematico, _telematico_loader,
    )
    from web.services.document_tools import DocumentToolError
    from web.services.telematico_case_catalog import build_telematico_case_catalog

    presidi = match["ambito"].casefold() == "presidi telematici"
    titolo = "Presidi telematici" if presidi else "Pratiche telematiche"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="catalogo_telematico")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il catalogo dei fascicoli telematici.")

    portale = (match["portale"] or "").casefold().replace(" e ", "-")
    cerca = (match["cerca"] or "").strip(' “„”«»"')[:160]
    pagina = int(match["pagina"] or 1)
    esporta = match["azione"].casefold() in {"esporta", "scarica"}
    try:
        quadro = build_telematico_case_catalog(
            repository=_telematico_loader()(), fascicoli=_fascicoli_catalogo_telematico(),
            portal=portale, query=cerca, page=pagina, presidi=presidi,
        )
        totale = quadro["total"]
        file = None
        if esporta and totale:
            file = _prepara_export_catalogo_telematico({
                "portal": portale, "query": cerca, "scope": "presidi" if presidi else "",
                "all": not bool(match["pagina"]), "selected": [voce["id"] for voce in quadro["items"]] if match["pagina"] else [],
                "excluded": [], "total": totale, "count": len(quadro["items"]) if match["pagina"] else totale,
            })
    except (ValueError, DocumentToolError) as errore:
        return risposta(str(errore))
    except Exception:
        current_app.logger.exception("Lettura del catalogo telematico da Lex non riuscita")
        return risposta("Il catalogo telematico non è disponibile. Riprova.")

    pagina = quadro["page"]
    parametri = urlencode({"catalogo": "presidi" if presidi else "pratiche",
                           "portale": portale, "query": cerca, "pagina": pagina})
    riepilogo = _scheda(titolo, [
        ("Ricerca", cerca), ("Risultati", totale), ("Pagina", f"{pagina} di {quadro['pages']}"),
    ])
    riepilogo["actions"] = [{"label": "Apri il catalogo telematico", "href": f"/telematico?{parametri}"}]
    if file:
        riepilogo["actions"].append({"label": f"Scarica CSV ({file['count']})", "href": file["downloadUrl"]})
        return risposta(f"CSV pronto con {file['count']} elementi.", [riepilogo])

    blocchi = [riepilogo]
    for voce in quadro["items"]:
        aggiornamento = voce["syncedAt"]
        scheda = _scheda(voce["title"], [
            ("Ufficio e registro", voce["subtitle"]), ("Canale", voce["portalLabel"]), ("Oggetto", voce["subject"]),
            ("Presidio", voce.get("controlCategory")), ("Stato", voce["statusText"]),
            ("Documenti", voce["documentsCount"]), ("Attività aperte", voce["openTasks"]),
            ("Ultimo aggiornamento", (format_datetime_it(aggiornamento) or "Data da verificare") if aggiornamento else ""),
        ])
        if voce["href"].startswith("/fascicoli/"):
            scheda["actions"] = [{"label": "Apri il fascicolo", "href": voce["href"]}]
        blocchi.append(scheda)
    return risposta(f"{titolo}. Pagina {pagina} di {quadro['pages']}." if totale
                    else "Nessun risultato per i filtri scelti.", blocchi)
