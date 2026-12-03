"""Repertorio uffici e report delle variazioni già registrate."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICERCA = re.compile(
    r"\s*(?:cerca(?:mi)?|mostra(?:mi)?|leggi|consulta|trova)\s+(?:(?:gli|l['’]|il|la)\s*)?"
    r"(?:uffici giudiziari|ufficio giudiziario|tribunali\s*/\s*pec|pec dell['’]ufficio giudiziario)"
    r"(?:\s+tipo\s+(?P<tipo>[\w-]+))?(?:\s+(?!pagina [1-9]\d{0,4}\s*[?!]?\s*$)(?:cerca\s+)?(?P<query>.+?))?"
    r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_REPORT = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta)\s+(?:(?:lo|il|le)\s+)?"
    r"(?P<ambito>stato (?:dell['’])?elenco|(?:report )?variazioni)\s+(?:degli\s+)?uffici giudiziari"
    r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_IDENTIFICATIVO = re.compile(r"(codice(?: ministeriale)?|pec)\s+([^\s]+)", re.I)
_CAMPI_IDENTIFICATIVO = {
    "codice": ("codice", "codiceMinistero"),
    "codice ministeriale": ("codiceMinistero",),
}
_PAGINA = 8
_CAMPI_RICERCA = (
    "nome", "codice", "codiceMinistero", "pec", "tipo", "distretto",
    "comune", "provincia", "nomeCertificatoCifra", "certificatoMimetype",
)


def _normalize(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value.lower()) if not unicodedata.combining(char))


def _ufficio_corrisponde(ufficio: dict, query: str, tipo: str) -> bool:
    if tipo and tipo != ufficio["tipo"]:
        return False
    identificativo = _IDENTIFICATIVO.fullmatch(query)
    if identificativo:
        campo, valore = identificativo.groups()
        if campo == "pec":
            indirizzi = [ufficio["pec"], *(riga["pec"] for riga in ufficio.get("indirizziTelematici", []))]
            return any(_normalize(indirizzo) == valore for indirizzo in indirizzi if indirizzo)
        return any(_normalize(str(ufficio[chiave] or "")) == valore for chiave in _CAMPI_IDENTIFICATIVO[campo])
    certificato = ufficio["certificatoCifratura"]
    return not query or query in _normalize(" ".join([
        *(str(ufficio[campo] or "") for campo in _CAMPI_RICERCA),
        certificato["codiceUfficio"], certificato["stato"], certificato["nomeCertificatoCifra"],
    ]))


def _scheda_ufficio(ufficio: dict) -> dict:
    cert = ufficio["certificatoCifratura"]
    campi = [
        ("Tipo", ufficio["tipo"]), ("Distretto", ufficio["distretto"]), ("Comune", ufficio["comune"]),
        ("Provincia", ufficio["provincia"]), ("Regione", ufficio.get("regione")),
        ("Codice ufficio", ufficio["codice"]), ("Codice ministeriale", ufficio["codiceMinistero"]),
        ("Servizio PST", ufficio["servizioPst"]), ("PEC censita", ufficio["pec"] or "Assente"),
        ("Certificato di cifratura", cert["stato"]), ("Scadenza certificato", cert["notValidAfter"]),
    ]
    for indirizzo in ufficio["indirizziTelematici"]:
        campi.extend([
            ("Indirizzo PEC", indirizzo["pec"]), ("Uso della PEC", indirizzo["uso"]),
            ("Fonte PEC", indirizzo["fonte"]), ("Data di rilevazione", indirizzo["data_rilevazione"]),
            ("Note sulla PEC", indirizzo.get("note")),
        ])
    return _scheda(ufficio["nome"], campi)


def uffici_giudiziari_http_payload(question: str) -> dict | None:
    report = _REPORT.fullmatch(question)
    ricerca = _RICERCA.fullmatch(question) if not report else None
    if not (report or ricerca):
        return None

    from flask import current_app, g
    from web.services.react_telematico_bridge import build_react_tribunali_payload

    titolo = "Tribunali / PEC"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="uffici_giudiziari")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or (report and not utente.ha_permesso("utenti.leggi")):
        return risposta("Il profilo attivo non consente questa consultazione degli uffici giudiziari.")
    match = report or ricerca
    pagina = int(match["pagina"] or 1)
    inizio = (pagina - 1) * _PAGINA

    try:
        if report and "variazioni" in report["ambito"].lower():
            esito = current_app.make_response(current_app.view_functions["api_uffici_variazioni"]())
            dati = esito.get_json()
            if dati and dati.get("ok") is False and "verificato_il" not in dati:
                return risposta(dati.get("errore") or "Report variazioni uffici non disponibile.")
            if dati is None:
                return risposta("Il repertorio non contiene ancora un report di variazione.")
            sezioni = [("PEC modificata", "pec_modificate"), ("Ufficio aggiunto", "aggiunti"),
                       ("Ufficio rimosso", "rimossi")]
            righe = [(nome, riga) for nome, chiave in sezioni for riga in dati.get(chiave, [])]
            scheda = _scheda("Ultimo report variazioni uffici", [
                ("Data", dati.get("verificato_il")), ("Fonte", dati.get("sorgente")),
                ("Modalità di verifica", dati.get("modalita")), ("Variazioni", dati.get("n_variazioni")),
                ("Esito", dati.get("messaggio") or dati.get("errore")),
            ])
            scheda["actions"] = [{"label": "Apri il report registrato", "href": "/api/uffici/variazioni"}]
            dettagli = [_scheda(riga.get("nome") or riga.get("codice") or nome, [
                ("Variazione", nome), ("Codice ufficio", riga.get("codice")),
                ("PEC precedente", riga.get("pec_bundle")), ("PEC rilevata", riga.get("pec_remoto") or riga.get("pec")),
                ("Uso", riga.get("uso")), ("Fonte", riga.get("fonte_prevalente")),
            ]) for nome, riga in righe[inizio:inizio + _PAGINA]]
            pagine = max(1, (len(righe) + _PAGINA - 1) // _PAGINA)
            if pagina > pagine:
                return risposta(f"Il report è disponibile in {pagine} pagine.", [scheda])
            azioni = _azioni_pagine("Mostra il report variazioni degli uffici giudiziari", pagina, pagine)
            return risposta(f"Ultimo report registrato. Pagina {pagina} di {pagine}.", [scheda, *dettagli, *azioni])

        quadro = build_react_tribunali_payload()
    except Exception:
        current_app.logger.exception("Lettura del repertorio uffici da Lex non riuscita")
        return risposta("Il repertorio degli uffici giudiziari non è disponibile. Riprova.")

    stato = quadro["officeSummary"]
    cerca = (ricerca["query"] or "").strip(' “„”«»"')[:160] if ricerca else ""
    tipo = (ricerca["tipo"] or "").upper() if ricerca else ""
    chiave = _normalize(cerca)
    righe = [r for r in quadro["offices"] if _ufficio_corrisponde(r, chiave, tipo)]
    riepilogo = _scheda(titolo, [
        ("Fonte elenco", stato["source"]), ("Aggiornamento", stato["updatedAt"]),
        ("Elenco da aggiornare", "Sì" if stato["expired"] else "No"),
        ("Uffici censiti", quadro["summary"]["total"]), ("PEC censite", quadro["summary"]["imports"]),
        ("Certificati associati", stato["certificates"]["present"]), ("Ricerca", cerca), ("Tipo", tipo),
        ("Risultati", len(righe)) if ricerca else ("Uso delle PEC", stato["policy"]),
    ])
    identificativo = _IDENTIFICATIVO.fullmatch(cerca)
    query_nativa = identificativo[2] if identificativo else cerca
    parametri = urlencode({"q": query_nativa, "tipo": tipo}) if cerca or tipo else ""
    riepilogo["actions"] = [{"label": "Apri Tribunali / PEC", "href": f"/tribunali?{parametri}" if parametri else "/tribunali"}]
    if report:
        return risposta("Stato dell’elenco degli uffici giudiziari.", [riepilogo])
    if not righe:
        return risposta("Nessun ufficio corrisponde alla ricerca.", [riepilogo])
    pagine = (len(righe) + _PAGINA - 1) // _PAGINA
    if pagina > pagine:
        return risposta(f"I risultati sono disponibili in {pagine} pagine.", [riepilogo])
    base = "Cerca uffici giudiziari"
    if tipo:
        base += f" tipo {tipo}"
    if cerca:
        base += f" {cerca}"
    blocchi = [riepilogo, *(_scheda_ufficio(r) for r in righe[inizio:inizio + _PAGINA]),
               *_azioni_pagine(base, pagina, pagine)]
    conteggio = "1 ufficio" if len(righe) == 1 else f"{len(righe)} uffici"
    return risposta(f"{conteggio}. Pagina {pagina} di {pagine}.", blocchi)


def _azioni_pagine(base: str, pagina: int, pagine: int) -> list[dict]:
    azioni = []
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{base} pagina {pagina - 1}"})
    if pagina < pagine:
        azioni.append({"label": "Pagina successiva", "prompt": f"{base} pagina {pagina + 1}"})
    return [{"type": "actions", "items": azioni}] if azioni else []
