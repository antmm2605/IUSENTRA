"""Ricerca della prassi tramite la casella unica di IUSENTRA."""

import re
from urllib.parse import urlencode, urlsplit

from .formatting.ui_payloads import direct_answer_payload


_RICHIESTA = re.compile(
    r'(?:cerca|trova) nella prassi (?:"([^"\r\n]{1,300})"|“([^”\r\n]{1,300})”)'
    r'(?: ente (INPS|Agenzia delle Entrate))?(?: anno ([1-9]\d{3}))?[.!?]?',
    re.I,
)
_ENTI = {"inps": "INPS", "agenzia delle entrate": "Agenzia delle Entrate"}


def ricerca_prassi_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_ricerca_legale import ricerca_unica

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="ricerca_prassi")

    query = (match[1] or match[2]).strip()
    if not query:
        return risposta("Indica cosa cercare nella prassi.")
    ente = _ENTI.get((match[3] or "").casefold(), "")
    anno = match[4] or ""
    dati = make_response(ricerca_unica(query_prassi=query, ente_prassi=ente, anno_prassi=anno)).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "La ricerca nella prassi non è disponibile.")
    gruppo = (dati.get("gruppi") or {}).get("prassi") or {}
    if gruppo.get("stato") != "ok":
        return risposta(gruppo.get("messaggio") or "L’archivio della prassi non ha restituito risultati consultabili.")
    blocchi = []
    risultati = gruppo.get("risultati") or []
    for voce in risultati:
        campi = []
        if ente_voce := (voce.get("dettagli") or {}).get("ente"):
            campi.append({"label": "Ente", "value": ente_voce})
        if brano := voce.get("brano"):
            campi.append({"label": "Estratto", "value": brano})
        scheda = {"type": "client_card", "title": voce["titolo"], "subtitle": voce.get("estremi", ""), "fields": campi}
        link = voce.get("link_ufficiale") or voce.get("link") or ""
        try:
            url = urlsplit(link)
            if url.scheme in {"http", "https"} and url.hostname and not url.username and not url.password:
                scheda["url"] = link
        except ValueError:
            pass
        blocchi.append(scheda)
    parametri = {"q": query, "scheda": "prassi"}
    if ente:
        parametri["ente"] = ente
    if anno:
        parametri["anno"] = anno
    blocchi.append({"type": "actions", "title": "Ricerca giuridica", "items": [{
        "label": "Apri la ricerca nel gestionale", "href": "/ricerca-legale?" + urlencode(parametri),
    }]})
    payload = risposta(f"Documenti di prassi trovati: {len(risultati)}.")
    payload["lex_unified_chat"] = {"engine": "Ricerca giuridica IUSENTRA", "renderer_blocks": blocchi}
    return payload
