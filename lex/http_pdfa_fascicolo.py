"""Conversione PDF/A-2B del PDF archiviato, con conferma esplicita."""
from __future__ import annotations

import hashlib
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

_RICHIESTA = re.compile(
    r'(?:converti|trasforma) (?:il )?documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r' in PDF/?A(?:-2B)?(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_CONFERMA = re.compile(r"conferma conversione pdfa ([a-f0-9]{24})", re.I)
_AMBITO = "conversione_pdfa"


def pdfa_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.document_signature_state import document_bytes_have_real_digital_signature
    from web.helpers import get_fascicoli
    from web.services.archivio_letture_runtime import _bytes_documento

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="pdfa_fascicolo")
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Conversione PDF/A IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di convertire i documenti del fascicolo.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la conversione.")
            percorso.unlink()
            fid, did = proposta["fascicolo"], proposta["documento"]
            esito = current_app.make_response(current_app.view_functions["converti_documento_pdfa"](
                fid, did, impronta_attesa=proposta["impronta"], da_lex=True,
            ))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("messaggio") or "Il gestionale non ha completato la conversione.")
            scheda = _scheda(proposta["nome"], [
                ("Profilo", dati["versione"]), ("Impronta SHA-256", dati["sha256"]),
            ])
            base = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(did, safe='')}"
            scheda["actions"] = [{"label": "Visualizza il PDF/A", "href": f"{base}/visualizza"}]
            return risposta(dati["messaggio"], scheda)

        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        nome = richiesta["nome"].strip(' “„”«»"').casefold()
        if nome.startswith("id "):
            candidati = [d for d in fascicolo.documenti if d.id.casefold() == nome[3:].strip()]
        else:
            candidati = [d for d in fascicolo.documenti if nome in {
                d.nome.casefold(), str(d.nome_originale or "").casefold(), str(getattr(d, "nome_portale", "") or "").casefold(),
            }]
        if len(candidati) != 1:
            return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
        doc = candidati[0]
        if str(getattr(doc, "fonte_documento", "") or "").upper() == "PORTALE_TELEMATICO":
            return risposta("Il documento acquisito dal portale viene conservato nella forma ricevuta.")
        if getattr(doc, "firmato_digitalmente", False):
            return risposta("Il documento è già firmato. Seleziona la copia non firmata da convertire.")
        if not doc.nome.lower().endswith(".pdf"):
            return risposta("Per la conversione PDF/A del fascicolo seleziona un PDF non firmato.")
        if any(str(tag).upper().startswith("PDF/A-") for tag in doc.tags or []):
            return risposta("Il documento risulta già registrato come PDF/A.")
        contenuto = _bytes_documento(str(fascicolo.id), doc)
        if not contenuto.startswith(b"%PDF-"):
            return risposta("Il PDF originale del documento non è disponibile o non è leggibile.")
        impronta = hashlib.sha256(contenuto).hexdigest()
        if doc.hash_sha256 and impronta != str(doc.hash_sha256).casefold():
            return risposta("L’impronta del PDF non coincide con quella dell’archivio.")
        if document_bytes_have_real_digital_signature(contenuto, doc.nome):
            return risposta("Il documento è già firmato. Seleziona la copia non firmata da convertire.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "documento": str(doc.id), "nome": doc.nome, "impronta": impronta})
        scheda = _scheda(doc.nome, [("Fascicolo", fascicolo.titolo), ("Profilo richiesto", "PDF/A-2B"),
                                    ("Impronta dell’originale", impronta)])
        scheda["actions"] = [{"label": "Conferma conversione PDF/A", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma conversione pdfa {nonce}"}]
        return risposta("La conversione crea una nuova versione del PDF e conserva l’originale nello storico.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la conversione.")
    except Exception:
        current_app.logger.exception("Conversione PDF/A da Lex non riuscita")
        return risposta("Il gestionale non ha completato la conversione. Riprova.")
