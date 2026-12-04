"""Prepara l’attestazione sul PDF scelto e la registra dopo conferma."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:attesta (?:la conformità (?:del )?)?|(?:apri|prepara|salva) (?:l[’\x27])?attestazione di conformità (?:del )?)'
    r'(?:il )?documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?', re.I,
)

_CONFERMA = re.compile(r"conferma attestazione di conformità ([a-f0-9]{24})", re.I)
_DATI = re.compile(r" con dati (?=\{)", re.I)
_AMBITO = "attestazione_conformita"


def attestazione_conformita_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta_dati = _DATI.search(testo)
    match = _RICHIESTA.fullmatch(testo[:richiesta_dati.start()] if richiesta_dati else testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (match or conferma):
        return None

    from flask import current_app, g, session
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
    contesto = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri l’attestazione.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri l’attestazione.")
        nativa = current_app.view_functions["attestazione_conformita"](
            proposta["fascicolo"], proposta["documento"], proposta=proposta,
        )
        esito = current_app.make_response(nativa).get_json() or {}
        if not esito.get("ok"):
            return risposta(esito.get("messaggio") or "Il gestionale non ha salvato l’attestazione.")
        scheda = _scheda(esito["documento"]["nome"], [("Documento", esito["documento"]["id"])])
        scheda["actions"] = [{"label": "Apri la firma digitale", "href": esito["firmaUrl"]}]
        return risposta(esito["messaggio"], scheda)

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
    if richiesta_dati:
        from pct import attestazione_conformita as attestazione

        try:
            valori = json.loads(testo[richiesta_dati.end():])
        except ValueError:
            return risposta("I dati dell’attestazione devono formare un oggetto JSON valido.")
        predefiniti = dati["predefiniti"]
        campi = set(predefiniti) | {"testo", "riquadroAttestazione", "riquadroFirma"}
        if not isinstance(valori, dict) or set(valori) - campi:
            return risposta("Usa le opzioni del modulo di attestazione. Apri la scheda per consultarle.", scheda)
        valori = {**{campo: predefiniti[campo] for campo in ("avvocato", "luogo", "data")}, **valori}
        try:
            compilata = attestazione.da_dati(valori)
            anteprima = attestazione.applica_con_esito(contenuto, compilata)
        except ValueError as exc:
            return risposta(str(exc), scheda)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "fascicolo": str(fascicolo.id), "documento": str(doc.id),
            "impronta": impronta, "dati": valori,
        })
        scheda["fields"].extend([
            {"label": "Posizione", "value": anteprima.descrizione()},
            {"label": "Testo da apporre", "value": "\n".join(compilata.paragrafi())},
        ])
        scheda["actions"].append({
            "label": "Conferma l’inserimento sul PDF", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma attestazione di conformità {nonce}",
        })
        return risposta("Verifica il testo e conferma l’inserimento dell’attestazione sul PDF.", scheda)
    return risposta("Apri il PDF nel modulo del gestionale per scegliere i riquadri e controllare l’anteprima.", scheda)
