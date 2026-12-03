"""Download autorizzato dell'archivio ZIP della cartella cliente."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload

_ZIP = re.compile(
    r'(?:scarica|esporta|genera) (?:lo |il |la )?(?:ZIP (?:della |del )?)?'
    r'(?:cartella|faldone)(?: in ZIP)? del cliente\s+(.+?)'
    r'(?:\s*[,]?\s+(inclusi (?:i )?fascicoli archiviati|anche (?:i )?fascicoli archiviati))?',
    re.I,
)


def zip_cartella_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    match = _ZIP.fullmatch(testo)
    if not match or not re.search(r"\bzip\b", testo[:match.start(1)], re.I):
        return None

    from flask import g, url_for
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(messaggio: str) -> dict:
        return direct_answer_payload(question, messaggio, query_type="zip_cartella_cliente")

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di esportare la cartella cliente.")
    clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
    candidati = clienti_per_riferimento(clienti, normalize_text(match[1]))
    if len(candidati) != 1:
        return risposta("Indica una sola scheda cliente per ID, codice fiscale o denominazione e partita IVA.")
    cliente = candidati[0]
    archiviati = bool(match[2])
    opzioni = {"archiviati": "1"} if archiviati else {}
    href = url_for("esporta_cartella", id_cliente=cliente.id, **opzioni)
    payload = risposta(f"Archivio ZIP della cartella di «{cliente.nome_completo}».")
    payload["lex_unified_chat"] = {"engine": "Clienti e Anagrafiche IUSENTRA", "renderer_blocks": [{
        "type": "client_card", "title": cliente.nome_completo,
        "fields": [
            {"label": "ID cliente", "value": cliente.id},
            {"label": "Fascicoli", "value": "Tutti, inclusi gli archiviati" if archiviati else "Fascicoli non archiviati"},
        ],
        "actions": [{"label": "Scarica ZIP della cartella", "href": href}],
    }]}
    return payload
