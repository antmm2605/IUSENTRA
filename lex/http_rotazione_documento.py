"""Salva una copia ruotata tramite il lettore nativo del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import sha256

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_documento_cliente import _seleziona_documenti

_RICHIESTA = re.compile(
    r'(?:ruota|gira) (?:il )?(?:documento|PDF) (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r' (?:di |a )?(?P<angolo>[0-9]{1,3})(?: gradi|°)(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_CONFERMA = re.compile(r"conferma rotazione documento ([a-f0-9]{24})", re.I)
_AMBITO = "rotazione_documento"


def rotazione_documento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.document_signature_state import document_bytes_have_real_digital_signature
    from web.helpers import get_fascicoli
    from web.services.archivio_letture_runtime import _bytes_documento

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di salvare una copia ruotata.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(current_app.view_functions["salva_rotazione_documento"](
                proposta["fascicolo"], proposta["documento"], proposta=proposta,
            )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("messaggio") or "Il gestionale non ha salvato la copia ruotata.")
            scheda = _scheda(esito["nome"], [("Documento originale", proposta["nome"])])
            scheda["actions"] = [
                {"label": "Apri la copia ruotata", "href": esito["desktop_preview_url"]},
                {"label": "Scarica la copia ruotata", "href": esito["download_url"]},
            ]
            return risposta(esito["messaggio"], scheda)

        angolo = int(richiesta["angolo"])
        if angolo not in {90, 180, 270}:
            return risposta("Scegli una rotazione di 90, 180 o 270 gradi.")
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta["fascicolo"] or "").strip(' “”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        candidati = _seleziona_documenti(fascicoli, richiesta["nome"].strip(' “”«»"'))
        if len(candidati) != 1:
            return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
        fascicolo, documento = candidati[0]
        if documento.firmato_digitalmente or documento.nome.casefold().endswith((".p7m", ".enc")):
            return risposta("Il documento è firmato o imbustato. Per salvare una copia ruotata, scegli un PDF non firmato.")
        dati = _bytes_documento(str(fascicolo.id), documento)
        if not dati.lstrip().startswith(b"%PDF-"):
            return risposta("La rotazione salvata è disponibile per PDF non firmati.")
        if document_bytes_have_real_digital_signature(dati, documento.nome):
            return risposta("Il documento è firmato. Per salvare una copia ruotata, scegli un PDF non firmato.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "documento": str(documento.id), "nome": documento.nome,
                       "rotation": angolo, "impronta": sha256(dati).hexdigest()})
        scheda = _scheda(documento.nome, [("Fascicolo", fascicolo.titolo), ("Rotazione oraria", f"{angolo}°")])
        scheda["actions"] = [{"label": "Conferma rotazione", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma rotazione documento {nonce}"}]
        return risposta("Conferma il salvataggio della copia ruotata. L’originale resta nel fascicolo.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Salvataggio della rotazione da Lex non riuscito")
        return risposta("Il gestionale non ha salvato la copia ruotata.")
