"""Aggiornamento confermato dei metadati di un documento del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_documento_cliente import _seleziona_documenti

_QUOTATO = r'(?:"[^"\r\n]*"|“[^”\r\n]*”|«[^»\r\n]*»)'
_RICHIESTA = re.compile(
    rf'(?:imposta|modifica|aggiorna) (?:la |le |i )?(?P<campo>nota|note|tag|etichette|data(?: del documento)?) '
    rf'(?:del|per il) documento (?P<nome>{_QUOTATO}|id [a-z0-9_-]+) '
    rf'(?:a|con|in|=) (?P<valore>{_QUOTATO}|\d{{4}}-\d{{2}}-\d{{2}})'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_CONFERMA = re.compile(r"conferma metadati documento ([a-f0-9]{24})", re.I)
_AMBITO = "metadati_documento"


def metadati_documento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.document_management import normalize_document_tags
    from pct.fascicoli import revisione_metadati_documento
    from web.helpers import get_fascicoli

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di modificare i metadati dei documenti.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(current_app.view_functions["aggiorna_metadati_documento"](
                proposta["fascicolo"], proposta["documento"], proposta=proposta,
            )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("messaggio") or "Il gestionale non ha aggiornato i metadati.")
            scheda = _scheda(proposta["nome"], [])
            scheda["actions"] = [{"label": "Apri Documenti e atti", "href": esito["redirect_url"]}]
            return risposta(esito["messaggio"], scheda)

        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta["fascicolo"] or "").strip(' “”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        riferimento = richiesta["nome"]
        if riferimento.lower().startswith("id "):
            candidati = [(fascicoli[0], doc) for doc in fascicoli[0].documenti
                         if doc.id.casefold() == riferimento[3:].casefold() and not doc.eliminato_il]
        else:
            candidati = _seleziona_documenti(fascicoli, riferimento[1:-1])
        if len(candidati) != 1:
            return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
        fascicolo, documento = candidati[0]
        campo = richiesta["campo"].lower()
        valore = richiesta["valore"]
        valore = valore[1:-1].strip() if valore[0] in '"“«' else valore
        if campo.startswith("data"):
            campo, label = "data_documento", "Data documento"
            if valore:
                try:
                    if date.fromisoformat(valore).isoformat() != valore:
                        raise ValueError
                except ValueError:
                    return risposta("Indica una data valida nel formato AAAA-MM-GG.")
        elif campo in {"tag", "etichette"}:
            campo, label = "tags", "Etichette"
        else:
            campo, label = "note", "Note"
        corrente = getattr(documento, campo)
        nuovo = normalize_document_tags(valore) if campo == "tags" else valore
        if nuovo == corrente:
            return risposta("Il documento ha già questo valore.")
        if campo == "tags":
            corrente, nuovo = ", ".join(corrente or ()), ", ".join(nuovo)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "documento": str(documento.id), "nome": documento.nome,
                       "valori": {campo: valore}, "revisione": revisione_metadati_documento(documento)})
        scheda = _scheda("Modifica dati del documento", [
            ("Fascicolo", fascicolo.titolo), ("Documento", documento.nome), ("Campo", label),
            ("Valore attuale", corrente or "Vuoto"), ("Nuovo valore", nuovo or "Vuoto"),
        ])
        scheda["actions"] = [{"label": "Conferma modifica", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma metadati documento {nonce}"}]
        return risposta("Verifica il valore e conferma l’aggiornamento.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Aggiornamento dei metadati da Lex non riuscito")
        return risposta("Il gestionale non ha completato l’aggiornamento dei metadati.")
