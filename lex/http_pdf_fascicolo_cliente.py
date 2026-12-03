"""Accesso ai PDF nativi di fascicolo e faldone cliente."""
from __future__ import annotations

import re

from flask import g, url_for

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_FASCICOLO = re.compile(
    r'(?:mostra(?:mi)? |apri |scarica |genera |esporta |stampa )?(?:la |il )?'
    r'(?:(?P<copertina>copertina)(?: (?:in )?PDF)? (?:del )?fascicolo'
    r'|PDF (?:del )?fascicolo|fascicolo in PDF)'
    r'(?: (?P<riferimento>.+?))?', re.I,
)
_FALDONE = re.compile(
    r'(?:mostra(?:mi)? |apri |scarica |genera |esporta |stampa )?(?:la |il )?'
    r'(?:(?P<copertina>copertina)(?: (?:in )?PDF)? (?:del |della )?(?:faldone|cartella)'
    r'|(?:PDF|indice PDF) (?:del |della )?(?:faldone|cartella))'
    r' (?:del cliente|cliente) (?P<riferimento>.+?)', re.I,
)


def pdf_fascicolo_cliente_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    faldone = _FALDONE.fullmatch(testo)
    richiesta = faldone or _FASCICOLO.fullmatch(testo)
    if not richiesta:
        return None

    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="pdf_fascicolo_cliente")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    permessi = ["fascicoli.leggi"]
    copertina = bool(richiesta["copertina"])
    if faldone:
        permessi.append("clienti.leggi")
        if not copertina:
            permessi.append("scadenziario.leggi")
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(permesso) for permesso in permessi):
        return risposta("Il profilo attivo non consente di consultare il PDF richiesto.")

    riferimento = (richiesta["riferimento"] or "").strip(' “„”«»"')
    if faldone:
        clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        corrispondenze = clienti_per_riferimento(list(clienti), normalize_text(riferimento))
        if not corrispondenze:
            return risposta("Non ho trovato una cartella cliente visibile con questo riferimento.")
        if len(corrispondenze) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        cliente = corrispondenze[0]
        titolo = cliente.nome_completo
        href = url_for("copertina_faldone" if copertina else "faldone_pdf_export", id_cliente=cliente.id)
        scheda = _scheda(titolo, [("Cliente", titolo)])
    else:
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        titolo = fascicolo.titolo
        href = url_for("copertina_fascicolo" if copertina else "fascicolo_pdf_export", id_fasc=fascicolo.id)
        scheda = _scheda(titolo, [("Fascicolo", fascicolo.numero), ("Ufficio giudiziario", fascicolo.tribunale)])

    scheda["actions"] = [{"label": "Apri la copertina PDF" if copertina else "Scarica il PDF", "href": href}]
    return risposta(f"Il PDF di «{titolo}» viene generato da IUSENTRA quando apri il collegamento.", scheda)
