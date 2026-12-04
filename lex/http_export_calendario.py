"""Download nativi di agenda, scadenze e calendario combinato."""
from __future__ import annotations

import re
from datetime import date

from flask import g, url_for

from pct.agenda import StatoAppuntamento

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:esporta|scarica) (?:la |le |l[’\']|il |lo )?'
    r'(?P<tipo>agenda|scadenze|scadenziario|calendario completo|calendario)'
    r'(?: (?:in )?(?P<formato>CSV|ICS|iCal))?(?: (?P<filtri>.+))?', re.I,
)
_FILTRO = re.compile(
    r'\s*(?P<chiave>dal|(?:fino\s+)?al|fascicolo|cliente|stato)\s+(?P<valore>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|[\w-]+)(?=\s|$)', re.I,
)
_FORMATI = {
    ("agenda", "csv"): ("export_csv.agenda_csv", "Agenda", ("agenda.leggi",)),
    ("agenda", "ics"): ("agenda_ical", "Agenda", ("agenda.leggi",)),
    ("scadenze", "ics"): ("scadenziario_ical", "Scadenze", ("scadenziario.leggi",)),
    ("completo", "ics"): ("calendario_completo_ical", "Calendario completo", ("agenda.leggi", "scadenziario.leggi")),
}


def export_calendario_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="export_calendario")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Calendario IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    tipo = richiesta["tipo"].lower()
    formato = (richiesta["formato"] or "ICS").lower()
    if formato == "ical":
        formato = "ics"
    filtri = richiesta["filtri"] or ""
    if not richiesta["formato"] and re.match(r"(?:in )?(?:pdf|csv)\b", filtri, re.I):
        return None
    if tipo in {"scadenziario", "scadenze"} and formato == "csv":
        return None
    tipo = {"scadenziario": "scadenze", "calendario": "agenda", "calendario completo": "completo"}.get(tipo, tipo)
    opzione = _FORMATI.get((tipo, formato))
    if opzione is None:
        return risposta("Scegli ICS per il calendario completo.")
    endpoint, titolo, permessi = opzione
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente di esportare il calendario richiesto.")

    try:
        opzioni, campi = _filtri_calendario(filtri, utente, fascicolo_id, accetta_stato=(tipo, formato) == ("agenda", "csv"))
    except ValueError as exc:
        return risposta(str(exc))
    campi.insert(0, ("Formato", formato.upper()))

    scheda = _scheda(titolo, campi)
    scheda["actions"] = [{"label": f"Scarica {formato.upper()}", "href": url_for(endpoint, **opzioni)}]
    return risposta("Il file del calendario viene generato quando apri il collegamento.", scheda)


def _filtri_calendario(filtri: str, utente, fascicolo_id: str, *, accetta_stato: bool):
    opzioni = {}
    campi = []
    while filtri:
        match = _FILTRO.match(filtri)
        if not match:
            raise ValueError("Usa i filtri «dal», «al», «fascicolo» o «cliente», oppure «stato» per l’Agenda in CSV. Metti tra virgolette i riferimenti di più parole.")
        chiave = match["chiave"].casefold().split()[-1]
        valore = match["valore"].strip(' “„”«»"')
        if chiave == "fascicolo":
            from web.helpers import get_fascicoli

            if not utente.ha_permesso("fascicoli.leggi"):
                raise ValueError("Il profilo attivo non consente di consultare i fascicoli.")
            fascicoli = fascicoli_per_riferimento(get_fascicoli(), valore, fascicolo_id)
            if len(fascicoli) != 1:
                raise ValueError("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
            parametro = "id_fascicolo"
            valore_query = fascicoli[0].id
            valore = fascicoli[0].titolo
        elif chiave == "cliente":
            from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
            from web.helpers import get_clienti
            from web.services.clienti_visibilita import loader_clienti_visibili

            anagrafica = loader_clienti_visibili(get_clienti)().tutti(stato=None)
            clienti = clienti_per_riferimento(anagrafica, normalize_text(valore))
            if len(clienti) != 1:
                raise ValueError("Indica un solo cliente visibile, usando il nome completo, il codice fiscale o l’ID.")
            parametro = "id_cliente"
            valore_query = clienti[0].id
            valore = clienti[0].nome_completo
        elif chiave == "stato":
            if not accetta_stato:
                raise ValueError("Scegli Agenda in CSV per esportare gli appuntamenti per stato.")
            parametro = "stato"
            try:
                valore_query = StatoAppuntamento(valore.upper()).value
            except ValueError:
                stati = ", ".join(stato.value.lower() for stato in StatoAppuntamento)
                raise ValueError(f"Indica uno stato valido tra {stati}.")
        else:
            parametro = chiave
            try:
                valore_query = date.fromisoformat(valore).isoformat()
                if valore_query != valore:
                    raise ValueError
            except ValueError:
                raise ValueError("Indica date valide nel formato AAAA-MM-GG.")
        if parametro in opzioni:
            raise ValueError("Indica un solo valore per ogni filtro.")
        opzioni[parametro] = valore_query
        campi.append((chiave.capitalize(), valore))
        filtri = filtri[match.end():].strip()
    if opzioni.get("dal") and opzioni.get("al") and opzioni["dal"] > opzioni["al"]:
        raise ValueError("La data finale deve essere uguale o successiva a quella iniziale.")

    return opzioni, campi


_STAMPA = re.compile(
    r"(?:stampa (?:l[’']agenda|agenda)|prepara la stampa dell[’']agenda)"
    r'(?: (giornaliera|settimanale|mensile|cronologica))?'
    r'(?: del (\d{4}-\d{2}-\d{2}))?(?: con ricerca ("[^"\r\n]+"|“[^”\r\n]+”))?'
    r'(?: (?P<filtri>(?:dal|(?:fino\s+)?al|fascicolo|cliente|stato) .+))?',
    re.I,
)
_VISTE_STAMPA = {"giornaliera": "day", "settimanale": "week", "mensile": "month", "cronologica": "timeline"}


def stampa_agenda_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _STAMPA.fullmatch(question.strip().rstrip(".!?"))
    if not match:
        return None

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="stampa_agenda")

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare l’agenda.")
    vista, giorno, ricerca, filtri = match.groups()
    try:
        criteri, campi = _filtri_calendario(filtri or "", utente, fascicolo_id, accetta_stato=True)
    except ValueError as exc:
        return risposta(str(exc))
    if giorno:
        try:
            date.fromisoformat(giorno)
        except ValueError:
            return risposta("Indica una data valida nel formato AAAA-MM-GG.")
    giorno = giorno or criteri.get("dal") or criteri.get("al")
    vista = (vista or ("cronologica" if criteri.get("dal") and criteri.get("al") else "settimanale")).casefold()
    query = ricerca[1:-1].strip() if ricerca else ""
    if ricerca and not query:
        return risposta("Indica il testo da cercare nell’agenda.")
    opzioni = {"vista": _VISTE_STAMPA[vista], "stampa": "1"}
    if giorno:
        opzioni["data"] = giorno
    if query:
        opzioni["q"] = query
    if "id_fascicolo" in criteri:
        criteri["fascicolo"] = criteri.pop("id_fascicolo")
    if "stato" in criteri:
        criteri["stato"] = "stato:" + criteri["stato"]
    opzioni.update(criteri)
    scheda = _scheda("Stampa Agenda", [("Vista", vista.capitalize()), ("Data", giorno), ("Ricerca", query), *campi])
    scheda["actions"] = [{"label": "Apri Agenda pronta per la stampa", "href": url_for("agenda_view", **opzioni)}]
    payload = risposta("L’agenda si apre con la vista richiesta e il comando Stampa già visibile.")
    payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": [scheda]}
    return payload
