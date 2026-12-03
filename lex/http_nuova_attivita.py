"""Compila il modulo nativo per aggiungere un'attività al fascicolo."""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_INIZIO = re.compile(r"\s*(?:registra|aggiungi|prepara(?:mi)?)\s+(?:un['’]\s*|una\s+)?attivit[àa]\b", re.I)
_VIRGOLETTE = r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)'
_DETTAGLI = re.compile(
    r"(?:\s+(?:nel|per il) fascicolo\s+(.+?))?\s+(?:il\s+)?(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})"
    r"\s+(?:con\s+)?titolo\s+" + _VIRGOLETTE
    + r"(?:\s+tipo\s+([\w ]+?)(?=\s+descrizione\b|\s*[.!?]?\s*$))?"
    + r"(?:\s+descrizione\s+" + _VIRGOLETTE + r")?\s*[.!?]?\s*$",
    re.I,
)
_ESEMPIO = "Indica data e titolo. Per esempio «Registra un’attività nel fascicolo Rossi il 25/11/2026 titolo “Incontro con il cliente”»."


def nuova_attivita_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    inizio = _INIZIO.match(question)
    if not inizio:
        return None

    from flask import g
    from pct.fascicoli import TipoAttivita
    from web.helpers import get_fascicoli

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="nuova_attivita")

    utente = g.get("utente_corrente")
    if not utente or not (utente.ha_permesso("fascicoli.leggi") and utente.ha_permesso("fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di registrare attività nel fascicolo.")
    match = _DETTAGLI.fullmatch(question[inizio.end():])
    if not match:
        return risposta(_ESEMPIO)
    riferimento, data_raw, titolo_a, titolo_b, titolo_c, tipo_raw, descr_a, descr_b, descr_c = match.groups()
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    try:
        giorno = date.fromisoformat(data_raw) if "-" in data_raw else datetime.strptime(data_raw, "%d/%m/%Y").date()
        tipo = TipoAttivita("_".join((tipo_raw or "ALTRO").strip().upper().split()))
    except ValueError:
        return risposta("Controlla la data e il tipo di attività. Usa una data come 25/11/2026 e un tipo presente nel fascicolo.")
    titolo = (titolo_a or titolo_b or titolo_c or "").strip()
    descrizione = (descr_a or descr_b or descr_c or "").strip()
    if not titolo or len(titolo) > 250 or len(descrizione) > 1000:
        return risposta("Indica un titolo da 1 a 250 caratteri e una descrizione di massimo 1000 caratteri.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) != 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")

    fascicolo = fascicoli[0]
    parametri = urlencode({"data": giorno.isoformat(), "tipo": tipo.value, "titolo": titolo, "descrizione": descrizione})
    href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}#attivita?{parametri}"
    payload = risposta(f"Ho preparato l’attività «{titolo}» nel fascicolo «{fascicolo.titolo}». Apri il modulo e premi Aggiungi per registrarla.")
    payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": [{
        "type": "actions", "title": "Attività processuale",
        "items": [{"label": "Apri il modulo dell’attività", "href": href}],
    }]}
    return payload
