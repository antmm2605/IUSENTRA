"""Promozione di una versione storica verificata a nuova versione corrente."""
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
from .http_archivia_allegato_chat import salva_nuova_versione_lex
from .http_depositi_portale import _scheda
from .http_documento_cliente import _seleziona_documenti

_RICHIESTA = re.compile(
    r'(?:ripristina|rimetti) (?:la )?versione (?P<versione>[1-9]\d{0,7})'
    r' (?:del )?documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_CONFERMA = re.compile(r"conferma ripristino versione ([a-f0-9]{24})", re.I)
_AMBITO = "ripristino_versione_documento"


def ripristina_versione_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.document_crypto import decrypt_doc
    from pct.document_signature_state import document_bytes_have_real_digital_signature
    from pct.fascicoli import revisione_rinomina_documento, verifica_sostituzione_allegato
    from web.helpers import get_fascicoli
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.documento_versioni import leggi_versione_documento

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Storico del documento", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di ripristinare versioni dei documenti.")

    try:
        gestore = get_fascicoli()
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            fascicoli = fascicoli_per_riferimento(gestore, "", proposta["fascicolo"])
            documenti = _seleziona_documenti(fascicoli, "id " + proposta["documento"])
            if len(documenti) != 1:
                return risposta("Il documento non è più disponibile nel fascicolo.")
            _, documento = documenti[0]
            percorso.unlink()
            _, precedente = leggi_versione_documento(
                gestore, documento, proposta["versione"], proposta["impronta_storica"], decrypt_doc,
                limite_bytes=MAX_DOCUMENTO_BYTES,
            )
            if sha256(precedente).hexdigest() != proposta["impronta"]:
                return risposta("Il file storico è cambiato. Riapri la proposta.")
            scheda = salva_nuova_versione_lex(proposta, precedente, utente)
            return risposta(f"Versione {proposta['versione']} ripristinata. La versione sostituita resta nello storico.", scheda)

        fascicoli = fascicoli_per_riferimento(gestore, (richiesta["fascicolo"] or "").strip(' “”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        documenti = _seleziona_documenti(fascicoli, richiesta["nome"].strip(' “”«»"'))
        if len(documenti) != 1:
            return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
        fascicolo, documento = documenti[0]
        versione = richiesta["versione"]
        if int(versione) > len(documento.versioni or ()):
            return risposta("La versione indicata non è nello storico.")
        impronta_storica = str(documento.versioni[int(versione) - 1].hash_sha256 or "").casefold()
        nome, precedente = leggi_versione_documento(
            gestore, documento, versione, impronta_storica, decrypt_doc, limite_bytes=MAX_DOCUMENTO_BYTES,
        )
        _, corrente = leggi_versione_documento(
            gestore, documento, "attuale", str(documento.hash_sha256 or "").casefold(), decrypt_doc,
            limite_bytes=MAX_DOCUMENTO_BYTES,
        )
        verifica_sostituzione_allegato(documento, corrente, nome)
        if document_bytes_have_real_digital_signature(precedente, nome):
            return risposta("La versione storica è firmata. Puoi scaricarla dallo storico.")
        impronta = sha256(precedente).hexdigest()
        impronta_corrente = sha256(corrente).hexdigest()
        if impronta == impronta_corrente:
            return risposta("La versione storica coincide con il file corrente.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "titolo": fascicolo.titolo, "documento": str(documento.id),
                       "versione": versione, "nome": nome, "impronta": impronta, "impronta_storica": impronta_storica,
                       "revisione": (*revisione_rinomina_documento(documento), impronta_corrente)})
        scheda = _scheda(documento.nome, [("Fascicolo", fascicolo.titolo), ("Versione da ripristinare", versione),
                                        ("File storico", nome), ("Impronta del file storico", impronta)])
        scheda["actions"] = [{"label": "Conferma ripristino versione", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma ripristino versione {nonce}"}]
        return risposta("Verifica la versione prima di confermare. Il file corrente sarà conservato nello storico.", scheda)
    except FileNotFoundError as exc:
        return risposta(str(exc) if exc.filename is None else "La conferma non è più valida. Riapri la proposta.")
    except (ValueError, LookupError) as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Ripristino della versione da Lex non riuscito")
        return risposta("Il gestionale non ha ripristinato la versione.")
