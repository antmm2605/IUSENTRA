"""Accesso al riconoscimento nativo con il documento del fascicolo preselezionato."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from flask import g

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_documento_cliente import _seleziona_documenti

_RICHIESTA = re.compile(
    r'(?:riconosci (?:il )?testo|apri (?:il )?riconoscimento(?: del testo)?|(?:avvia|apri) (?:l[’\'])?OCR)'
    r' (?:del|sul|per il) documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)


def riconoscimento_testo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from web.helpers import get_fascicoli
    from web.services.fascicolo_documento_ocr import documenti_riconoscibili

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="riconoscimento_testo")
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i documenti del fascicolo.")
    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, (richiesta["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    candidati = _seleziona_documenti(fascicoli, richiesta["nome"].strip(' “„”«»"'))
    if len(candidati) != 1:
        return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
    fascicolo, documento = candidati[0]
    id_documento = str(documento.id)
    documenti = documenti_riconoscibili(gestore, fascicolo.id, documento_iniziale=id_documento)
    if not any(voce["id"] == id_documento for voce in documenti):
        return risposta("Il documento non è disponibile nell’elenco del riconoscimento del testo.")
    query = urlencode({"ocr_documento": id_documento})
    href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}?{query}#documenti"
    scheda = _scheda(documento.nome, [("Fascicolo", fascicolo.titolo)])
    scheda["actions"] = [{"label": "Apri riconoscimento del testo", "href": href}]
    return risposta("Apri il pannello per riconoscere e rivedere il testo del documento selezionato.", scheda)
