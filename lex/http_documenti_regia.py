"""Collegamento e validazione dei documenti richiesti nel fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_NOME = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|(?:id )?[a-z0-9_-]+)'
_COLLEGA = re.compile(
    rf"(?:collega|associa) (?:il )?documento (?P<documento>{_NOME}) "
    rf"(?:al|alla) (?:requisito|voce|slot) (?P<requisito>{_NOME})"
    r"(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?", re.I,
)
_VALIDA = re.compile(
    rf"(?:valida|verifica) (?:il |lo |la )?(?:requisito|voce documentale|slot) (?P<requisito>{_NOME})"
    r"(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?", re.I,
)
_CONFERMA = re.compile(r"conferma collegamento regia ([a-f0-9]{24})", re.I)
_AMBITO = "documenti_regia"


def _riferimento(valore: str | None) -> str:
    testo = (valore or "").strip(' “„”«»"')
    return testo[3:].strip() if testo.casefold().startswith("id ") else testo


def documenti_regia_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    collega = _COLLEGA.fullmatch(testo)
    valida = _VALIDA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (collega or valida or conferma):
        return None

    from web.blueprints.api_v1_react import (
        _collega_documento_regia, _revisione_documento_regia, fascicolo_regia_validate_slot,
    )
    from web.helpers import get_fascicoli, get_practice_engine

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="documenti_regia")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Regia Operativa", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di collegare o validare i documenti richiesti.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(_collega_documento_regia(proposta["fascicolo"], proposta["chiave"], {
                "document_id": proposta["documento"], "revisione_requisito": proposta["revisione"],
            }))
            dati = esito.get_json() or {}
            return risposta(dati.get("message") or dati.get("errore") or "Il gestionale non ha collegato il documento.")

        match = collega or valida
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), _riferimento(match["fascicolo"]), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        fid = str(fascicolo.id)
        repo = get_practice_engine()
        if not repo.get_profile_snapshot(fid):
            return risposta("Conferma prima il profilo procedurale nel presidio del fascicolo.")
        requisito = _riferimento(match["requisito"]).casefold()
        candidati = [slot for slot in repo.list_slots(fid) if requisito in {slot.slot_key.casefold(), slot.label.casefold()}]
        if len(candidati) != 1:
            return risposta("Indica un solo requisito esistente usando il codice o l’etichetta esatta.")
        slot = candidati[0]
        href = f"/fascicoli/{quote(fid, safe='')}#presidio-fascicolo"
        if valida:
            esito = current_app.make_response(fascicolo_regia_validate_slot(fid, slot.slot_key))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("errore") or "Il gestionale non ha completato la validazione.")
            aggiornato = dati["slot"]
            scheda = _scheda(slot.label, [("Fascicolo", fascicolo.titolo), ("Stato", aggiornato["status"]),
                                         ("Documento", aggiornato.get("document_id")), ("Dettaglio", aggiornato.get("message"))])
            scheda["actions"] = [{"label": "Apri il presidio del fascicolo", "href": href}]
            risultati = [_scheda(riga["key"], [("Stato", riga.get("status")), ("Dettaglio", riga.get("message")),
                                               ("Azione", riga.get("suggested_action"))]) for riga in dati["results"]]
            return risposta("Validazione del requisito eseguita.", [scheda, *risultati])

        nome = _riferimento(collega["documento"]).casefold()
        documenti = [doc for doc in fascicolo.documenti if nome in {
            doc.id.casefold(), doc.nome.casefold(), str(getattr(doc, "nome_originale", "") or "").casefold(),
        }]
        if len(documenti) != 1:
            return risposta("Indica un solo documento del fascicolo. Se il nome è ambiguo, usa l’ID.")
        documento = documenti[0]
        if slot.document_id == documento.id:
            return risposta("Questo documento è già collegato al requisito.")
        precedente = next((doc.nome for doc in fascicolo.documenti if doc.id == slot.document_id), slot.document_id)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": fid, "chiave": slot.slot_key, "documento": documento.id,
                       "revisione": _revisione_documento_regia(repo, fascicolo, slot, documento)})
        scheda = _scheda(slot.label, [("Fascicolo", fascicolo.titolo), ("Requisito", slot.slot_key),
                                     ("Documento da collegare", documento.nome), ("Documento già collegato", precedente)])
        scheda["actions"] = [
            {"label": "Conferma collegamento", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma collegamento regia {nonce}"},
            {"label": "Apri il presidio del fascicolo", "href": href},
        ]
        return risposta("Verifica il documento e il requisito prima di confermare.", [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Operazione sui documenti richiesti da Lex non riuscita")
        return risposta("Il requisito documentale non è disponibile. Riprova.")
