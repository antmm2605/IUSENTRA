"""Prepara l'apertura del fascicolo con il modulo nativo dello studio."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload

_INIZIO = re.compile(r"\s*(?:(?:prepara(?:mi)?|crea(?:mi)?|registra)\s+(?:un\s+)?(?:nuovo\s+)?|apri(?:mi)?\s+(?:un\s+(?:nuovo\s+)?|(?:il\s+)?nuovo\s+))fascicolo\b", re.I)
_CAMPO = r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)'
_DETTAGLI = re.compile(
    r"(?:\s+per\s+(?:(?:il|la)\s+)?cliente\s+(.+?))?"
    r"\s+(?:con\s+)?titolo\s+" + _CAMPO +
    r"(?:\s+(?:con\s+)?oggetto\s+" + _CAMPO + r")?"
    r"(?:\s+RG\s+([0-9]{1,9})/([0-9]{4}))?"
    r"(?:\s+(?:presso|ufficio(?: giudiziario)?)\s+([^\r\n]{1,160}?))?\s*[.!?]?\s*$",
    re.I,
)
_ESEMPIO = "Indica il titolo tra virgolette. Per esempio «Prepara un fascicolo civile per il cliente Mario Rossi titolo “Restituzione del bene”»."


def nuovo_fascicolo_http_payload(question: str) -> dict | None:
    inizio = _INIZIO.match(question)
    if not inizio:
        return None

    from flask import g
    from pct.fascicoli import TipoFascicolo
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="nuovo_fascicolo")

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di aprire nuovi fascicoli.")

    resto = question[inizio.end():]
    tipo = re.match(r"\s+(?:di tipo\s+)?([a-z]+)(?=\s)", resto, re.I)
    parametri = {}
    if tipo and tipo[1].upper() in TipoFascicolo.__members__:
        parametri["tipo"] = tipo[1].upper()
        resto = resto[tipo.end():]
    dettagli = _DETTAGLI.fullmatch(resto)
    if not dettagli:
        return risposta(_ESEMPIO)
    riferimento, *campi, numero_rg, anno_rg, ufficio = dettagli.groups()
    titolo = next(valore.strip() for valore in campi[:3] if valore is not None)
    oggetto = next((valore.strip() for valore in campi[3:] if valore is not None), "")
    if not titolo or len(titolo) > 250 or len(oggetto) > 1000:
        return risposta("Indica un titolo da 1 a 250 caratteri e un oggetto di massimo 1000 caratteri.")
    parametri["titolo"] = titolo
    if oggetto:
        parametri["oggetto"] = oggetto
    if numero_rg:
        if not int(numero_rg) or not int(anno_rg):
            return risposta("Indica un numero RG e un anno validi.")
        parametri.update(numero_rg=numero_rg, anno_rg=anno_rg)
    if ufficio:
        parametri["ufficio_competente"] = ufficio.strip(' “„”«»"')
    if riferimento:
        clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        chiave = normalize_text(riferimento.strip(' “„”«»"'))
        candidati = clienti_per_riferimento(list(clienti), chiave) if chiave else []
        if not candidati:
            return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        parametri["id_cliente"] = candidati[0].id

    payload = risposta("Ho preparato il modulo di apertura. Verifica i dati e salvalo per creare il fascicolo.")
    payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": [{
        "type": "actions", "title": "Apertura fascicolo", "items": [{
            "label": "Apri il modulo del fascicolo", "kind": "fascicolo_form",
            "href": "/fascicoli/nuovo?" + urlencode(parametri),
        }],
    }]}
    return payload
