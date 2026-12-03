"""Apre la finestra nativa di attestazione sul PDF scelto in Lex."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:attesta (?:la conformità (?:del )?)?|(?:apri|prepara) (?:l[’\x27])?attestazione di conformità (?:del )?)'
    r'(?:il )?documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)


def attestazione_conformita_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not match:
        return None

    from flask import g
    from pct.document_signature_state import document_bytes_have_real_digital_signature
    from web.helpers import get_fascicoli
    from web.services.archivio_letture_runtime import _bytes_documento
    from web.services.attestazione_conformita_runtime import opzioni

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="attestazione_conformita")
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Attestazione di conformità", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di preparare l’attestazione sul fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), (match["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    nome = match["nome"].strip(' “„”«»"').casefold()
    if nome.startswith("id "):
        candidati = [d for d in fascicolo.documenti if d.id.casefold() == nome[3:].strip()]
    else:
        candidati = [d for d in fascicolo.documenti if nome in {
            d.nome.casefold(), str(d.nome_originale or "").casefold(), str(getattr(d, "nome_portale", "") or "").casefold(),
        }]
    if len(candidati) != 1:
        return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
    doc = candidati[0]
    if not doc.nome.lower().endswith(".pdf"):
        return risposta("Per l’attestazione serve la copia PDF non firmata del documento.")
    dati = opzioni(doc, str(fascicolo.id))
    contenuto = _bytes_documento(str(fascicolo.id), doc)
    if not contenuto.startswith(b"%PDF-"):
        return risposta("Il PDF originale del documento non è disponibile o non è leggibile.")
    impronta = hashlib.sha256(contenuto).hexdigest()
    if doc.hash_sha256 and impronta != str(doc.hash_sha256).casefold():
        return risposta("L’impronta del PDF non coincide con quella dell’archivio.")
    if dati["firmato"] or document_bytes_have_real_digital_signature(contenuto, doc.nome):
        return risposta("Il documento è già firmato. Per l’attestazione seleziona la copia non firmata.")
    scheda = _scheda(doc.nome, [
        ("Fascicolo", fascicolo.titolo), ("Ufficio giudiziario", fascicolo.tribunale), ("Registro", fascicolo.rg_completo),
        ("Avvocato", dati["predefiniti"]["avvocato"]), ("Luogo", dati["predefiniti"]["luogo"]),
        ("Impronta SHA-256", impronta), ("Dati da completare", ", ".join(dati["mancano"])),
    ])
    base = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    parametri = urlencode({"attesta_documento": doc.id, "impronta_attestazione": impronta})
    scheda["actions"] = [{"label": "Apri il modulo di attestazione", "href": f"{base}?{parametri}#documenti"}]
    return risposta("Apri il PDF nel modulo del gestionale per scegliere i riquadri e controllare l’anteprima.", scheda)
