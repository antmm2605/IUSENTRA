"""Panoramica dei procedimenti penali visibili nello studio."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|elenca|leggi|apri)\s+(?:(?:la|i|il) )?"
    r"(?:panoramica|procedimenti|riepilogo)\s+(?:pdp|penali|penale)"
    r"(?:\s+dello studio)?(?:\s+(da fare|in attesa(?: di esito)?|non autorizzati|tutti))?"
    r"(?:\s+cerca\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_DA_FARE = {"RIFARE", "INVIARE", "COMPLETARE", "REGISTRO", "NOMINA"}
_FILTRI = {"da fare": "da-fare", "in attesa": "attesa", "in attesa di esito": "attesa", "non autorizzati": "non-autorizzati"}
_PER_PAGINA = 8


def _passa(voce: dict, filtro: str, cerca: str) -> bool:
    azione = voce["azione"]["codice"]
    if (filtro == "da-fare" and azione not in _DA_FARE
            or filtro == "attesa" and azione != "ESITO"
            or filtro == "non-autorizzati" and voce["autorizzato"]):
        return False
    return not cerca or any(cerca in str(valore or "").lower() for valore in (
        voce["titolo"], voce["cliente"], voce["protocollo"], voce["tribunale"],
        (voce.get("ultimo") or {}).get("identificativo"),
    ))


def panoramica_pdp_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g
    from pct.formatting import format_datetime_it
    from web.services.penale_pdp_panoramica import panoramica

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="panoramica_pdp")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Panoramica PDP IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i procedimenti penali.")
    filtro = _FILTRI.get((match[1] or "").casefold(), "tutti")
    cerca = (match[2] or "").strip(' “„”«»"')
    pagina = int(match[3] or 1)
    quadro = panoramica()
    totale = quadro["totali"]
    righe = [voce for voce in quadro["procedimenti"] if _passa(voce, filtro, cerca.lower())]
    riepilogo = _scheda("Panoramica PDP dello studio", [
        ("Procedimenti visibili", totale["procedimenti"]), ("Non autorizzati", totale["nonAutorizzati"]),
        ("Depositi in preparazione", totale["inPreparazione"]), ("Depositi in attesa di esito", totale["inAttesaEsito"]),
        ("Procedimenti con depositi da rifare", totale["daRifare"]), ("Depositi accolti", totale["accolti"]),
        ("Procedimenti con prossime udienze", totale["udienze"]), ("Procedimenti nel filtro", len(righe)),
    ])
    url = f"/pdp?{urlencode({'filtro': filtro})}"
    if cerca:
        url += f"#pdp?{urlencode({'cerca': cerca})}"
    riepilogo["actions"] = [{"label": "Apri la panoramica PDP", "href": url}]
    if not righe:
        return risposta("Nessun procedimento PDP corrisponde al filtro.", [riepilogo])
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La panoramica è disponibile in {pagine} pagine.", [riepilogo])
    comando = "Mostra i procedimenti PDP dello studio"
    if match[1]:
        comando += f" {match[1]}"
    if cerca:
        comando += f" cerca {match[2]}"
    if pagina > 1:
        riepilogo["actions"].append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if pagina < pagine:
        riepilogo["actions"].append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    inizio = (pagina - 1) * _PER_PAGINA
    schede = []
    for voce in righe[inizio:inizio + _PER_PAGINA]:
        ultimo = voce.get("ultimo") or {}
        scheda = _scheda(voce["titolo"], [
            ("Cliente", voce["cliente"]), ("Ufficio giudiziario", voce["tribunale"]), ("Registro", voce["protocollo"]),
            ("Autorizzazione registrata", "Sì" if voce["autorizzato"] else "No"),
            ("Prossima azione", voce["azione"]["testo"]), ("Ultimo atto", ultimo.get("atto")),
            ("Stato ultimo deposito", ultimo.get("statoEtichetta")), ("Identificativo invio", ultimo.get("identificativo")),
            ("Motivazione registrata", ultimo.get("motivazione")), ("Prossima udienza", format_datetime_it(voce["prossimaUdienza"])),
        ])
        scheda["actions"] = [{"label": "Apri il deposito penale", "href": voce["href"]},
                             {"label": "Apri accesso agli atti", "href": voce["accessoAttiHref"]}]
        schede.append(scheda)
    return risposta(f"Panoramica PDP. Pagina {pagina} di {pagine}.", [riepilogo, *schede])
