"""Ricerca della Gazzetta Ufficiale nel catalogo IUSENTRA."""

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload


_CERCA = re.compile(
    r'(?:cerca|trova) nella Gazzetta Ufficiale ("[^"\r\n]{1,250}"|“[^”\r\n]{1,250}”)'
    r'(?: serie ([a-z0-9]{1,4}))?(?: dal (\d{4}-\d{2}-\d{2}) al (\d{4}-\d{2}-\d{2}))?'
    r'(?: (includi tutti gli atti))?(?: pagina ([1-9]\d{0,4}))?[.!?]?',
    re.I,
)

_DETTAGLIO = re.compile(
    r"(?:leggi|mostra(?:mi)?) (?:il )?(testo|sommario) (?:dell['’]atto|della Gazzetta Ufficiale per l['’]atto)"
    r" ID (gu_[a-f0-9]{24})(?: pagina ([1-9]\d{0,4}))?[.!?]?",
    re.I,
)


def _azioni_atto(atto_id: str) -> list[dict]:
    return [
        {"label": "Leggi il testo archiviato", "prompt": f"Leggi il testo dell’atto ID {atto_id}"},
        {"label": "Mostra il sommario dell’edizione", "prompt": f"Mostra il sommario dell’atto ID {atto_id}"},
    ]


def _url_ufficiale(url: str) -> bool:
    return url.startswith((
        "https://www.gazzettaufficiale.it/", "https://gazzettaufficiale.it/",
        "https://eur-lex.europa.eu/", "https://www.normattiva.it/",
    ))


def dettaglio_gazzetta_http_payload(question: str) -> dict | None:
    match = _DETTAGLIO.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from web.blueprints.api_v1_gazzetta import gazzetta_ufficiale_sommario, gazzetta_ufficiale_testo

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="dettaglio_gazzetta_ufficiale")

    modo, identita, numero = match.groups()
    modo = modo.casefold()
    identita = identita.casefold()
    pagina = int(numero or 1)
    backend = gazzetta_ufficiale_testo(identita) if modo == "testo" else gazzetta_ufficiale_sommario(identita)
    dati = make_response(backend).get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "L’atto non è disponibile nella Gazzetta Ufficiale.")

    blocchi = []
    azioni = []
    if modo == "testo":
        titolo = dati.get("heading") or "Testo dell’atto"
        corpo = dati.get("text") or ""
        dimensione = 8000
        totale = max(1, (len(corpo) + dimensione - 1) // dimensione)
        if corpo and pagina <= totale:
            inizio = (pagina - 1) * dimensione
            blocchi.append({
                "type": "document_text", "title": titolo, "subtitle": dati.get("source") or "",
                "text": corpo[inizio:inizio + dimensione],
            })
        url = dati.get("textUrl") or dati.get("eurlexUrl") or (dati.get("item") or {}).get("officialUrl") or ""
        if _url_ufficiale(url):
            azioni.append({"label": "Apri la fonte ufficiale", "href": url})
        azioni.append(_azioni_atto(identita)[1])
    else:
        titolo = "Sommario dell’edizione"
        voci = dati["items"]
        dimensione = 12
        totale = max(1, (len(voci) + dimensione - 1) // dimensione)
        inizio = (pagina - 1) * dimensione
        for voce in voci[inizio:inizio + dimensione]:
            blocchi.append({
                "type": "client_card", "title": voce["title"] or voce["heading"], "subtitle": voce.get("description", ""),
                "actions": [_azioni_atto(voce["id"])[0]],
            })
        url = voci[0].get("issueUrl") or "" if voci else ""
        if _url_ufficiale(url):
            azioni.append({"label": "Apri il sommario ufficiale", "href": url})
    for label, indice in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= indice <= totale:
            azioni.append({"label": label, "prompt": f"Mostra il {modo} dell’atto ID {identita} pagina {indice}"})
    blocchi.append({"type": "actions", "title": "Gazzetta Ufficiale", "items": azioni})
    messaggio = dati.get("message") or f"{titolo}. Pagina {pagina} di {totale}."
    if pagina > totale:
        messaggio = f"La pagina richiesta non è disponibile. Pagine disponibili: {totale}."
    payload = risposta(messaggio)
    payload["lex_unified_chat"] = {"engine": "Gazzetta Ufficiale IUSENTRA", "renderer_blocks": blocchi}
    return payload


def gazzetta_ufficiale_http_payload(question: str) -> dict | None:
    match = _CERCA.fullmatch(question.strip())
    if not match:
        return None

    from datetime import date

    from flask import make_response
    from web.blueprints.api_v1_gazzetta import gazzetta_ufficiale_elenco
    from web.services.gazzetta_runtime import PER_CODICE

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="ricerca_gazzetta_ufficiale")

    testo, serie, dal, al, tutti, pagina = match.groups()
    query = testo[1:-1].strip()
    if not query:
        return risposta("Indica cosa cercare nella Gazzetta Ufficiale.")
    if serie and serie.upper() not in PER_CODICE:
        return risposta("La serie indicata non è disponibile nell’archivio della Gazzetta Ufficiale.")
    if dal and al:
        try:
            date.fromisoformat(dal)
            date.fromisoformat(al)
        except ValueError:
            return risposta("Indica due date valide nel formato AAAA-MM-GG.")
        dal, al = sorted((dal, al))
    parametri = {
        "q": query, "serie": (serie or "").upper(), "dal": dal or "", "al": al or "",
        "pagina": pagina or "1", "tutti": "1" if tutti else "",
    }
    dati = make_response(gazzetta_ufficiale_elenco(argomenti=parametri)).get_json(silent=True) or {}
    if not dati.get("ok") or dati.get("archiveMissing"):
        return risposta(dati.get("message") or "L’archivio della Gazzetta Ufficiale non è disponibile.")
    blocchi = []
    for voce in dati["items"]:
        scheda = {
            "type": "client_card", "title": voce["title"] or voce["heading"],
            "subtitle": voce.get("description", ""),
            "actions": _azioni_atto(voce["id"]),
            "fields": [{"label": label, "value": str(voce[key])} for label, key in (
                ("Serie", "seriesLabel"), ("Numero G.U.", "issueNumber"), ("Pubblicazione", "issueDate"),
                ("Ente", "authority"), ("Codice redazionale", "editorialCode"),
            ) if voce.get(key)],
        }
        if ufficiale := voce.get("officialUrl"):
            if ufficiale.startswith(("https://www.gazzettaufficiale.it/", "https://gazzettaufficiale.it/")):
                scheda["url"] = ufficiale
        blocchi.append(scheda)
    base = "/ricerca-legale/gazzetta-ufficiale"
    azioni = [{"label": "Apri la ricerca in IUSENTRA", "href": base + "?" + urlencode({
        chiave: valore for chiave, valore in parametri.items() if valore
    })}]
    comando = f"Cerca nella Gazzetta Ufficiale {testo}"
    if serie:
        comando += f" serie {serie.upper()}"
    if dal and al:
        comando += f" dal {dal} al {al}"
    if tutti:
        comando += " includi tutti gli atti"
    corrente = int(dati["page"])
    if corrente > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {corrente - 1}"})
    if dati["hasMore"]:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {corrente + 1}"})
    blocchi.append({"type": "actions", "title": "Gazzetta Ufficiale", "items": azioni})
    payload = risposta(f"Atti trovati nella Gazzetta Ufficiale: {dati['total']}. Pagina {corrente}.")
    payload["lex_unified_chat"] = {"engine": "Gazzetta Ufficiale IUSENTRA", "renderer_blocks": blocchi}
    return payload
