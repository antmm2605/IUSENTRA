"""Impronte e confronto di documenti già archiviati in un fascicolo."""
from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_documento_cliente import _seleziona_documenti

_ID = r"([a-z0-9_-]{1,128})"
_CODA = r"(?: (?:del|nel) fascicolo (.+?))?[.!?]?"
_IMPRONTA = re.compile(r"(?:calcola|mostra|verifica) (?:l['’])?impronta(?: sha-256)? del documento id " + _ID + _CODA, re.I)
_CONFRONTO = re.compile(
    r"confronta (?:(il testo dei) |i )?documenti id " + _ID + r" e (?:id )?" + _ID + _CODA, re.I,
)


def impronta_documenti_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    impronta = _IMPRONTA.fullmatch(testo)
    confronto = _CONFRONTO.fullmatch(testo)
    if not (impronta or confronto):
        return None

    from flask import g
    from pct.document_crypto import decrypt_doc
    from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
    from web.helpers import get_fascicoli
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="impronta_documenti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i documenti del fascicolo.")
    testuale = bool(confronto and confronto[1])
    *ids, riferimento = impronta.groups() if impronta else confronto.groups()[1:]
    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, (riferimento or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile per eseguire il confronto.")
    fascicolo = fascicoli[0]
    contenuti = []
    blocchi = []
    testi = []
    for ident in ids:
        selezionati = _seleziona_documenti(fascicoli, f"id {ident}")
        if len(selezionati) != 1:
            return risposta("Almeno un documento non è disponibile nel fascicolo indicato.")
        _, documento = selezionati[0]
        try:
            percorso = percorso_documento_lettura(gestore, fascicolo.id, documento.id)
            with percorso.open("rb") as file:
                archiviato = file.read(MAX_DOCUMENTO_BYTES + 1)
            if len(archiviato) > MAX_DOCUMENTO_BYTES:
                return risposta("Almeno un documento supera il limite di lettura in chat.")
            originale = decrypt_doc(archiviato)
        except (OSError, KeyError, ValueError):
            return risposta("Almeno un documento archiviato non è leggibile.")
        if testuale:
            from pct.document_intelligence.extraction import extract_text_from_document
            from web.bootstrap.fascicoli_document_helpers import nome_documento_operativo

            nome = nome_documento_operativo(documento, percorso, originale)
            estratto = extract_text_from_document(originale, nome, Path(nome).suffix.lstrip("."))
            if not estratto.ok or not estratto.text.strip():
                return risposta(f"Il lettore non ha restituito testo per «{documento.nome}».")
            if len(estratto.text) > 100_000:
                return risposta("Almeno un testo supera il limite di 100.000 caratteri del confronto.")
            righe = estratto.text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if len(righe) > 500:
                return risposta("Confronta documenti fino a 500 righe per versione.")
            testi.append(righe)
        contenuti.append(originale)
        href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(str(documento.id), safe='')}/visualizza"
        blocchi.append({
            "type": "client_card", "title": documento.nome, "fields": [
                {"label": "SHA-256", "value": sha256(originale).hexdigest()},
                {"label": "Dimensione in byte", "value": str(len(originale))},
            ],
            "actions": [{"label": "Apri documento", "href": href}],
        })
    if testuale:
        rimosse, aggiunte, modifiche = _differenze(*testi)
        if modifiche:
            blocchi.append({"type": "document_text", "title": "Differenze nel testo estratto", "text": "\n".join(modifiche)})
        return risposta(f"Righe rimosse {rimosse}. Righe aggiunte {aggiunte}.", blocchi)
    if confronto:
        esito = "I documenti coincidono byte per byte." if contenuti[0] == contenuti[1] else "I documenti hanno contenuti binari diversi."
    else:
        esito = "Impronta SHA-256 calcolata sui byte del documento archiviato."
    return risposta(esito, blocchi)


def _differenze(prima: list[str], dopo: list[str]) -> tuple[int, int, list[str]]:
    # Stessa sottosequenza comune e stessa precedenza alle rimozioni della vista nativa.
    lunghezze = [[0] * (len(dopo) + 1) for _ in range(len(prima) + 1)]
    for i in range(len(prima) - 1, -1, -1):
        for j in range(len(dopo) - 1, -1, -1):
            lunghezze[i][j] = (
                lunghezze[i + 1][j + 1] + 1 if prima[i] == dopo[j]
                else max(lunghezze[i + 1][j], lunghezze[i][j + 1])
            )
    i = j = rimosse = aggiunte = 0
    modifiche = []
    while i < len(prima) or j < len(dopo):
        if i < len(prima) and j < len(dopo) and prima[i] == dopo[j]:
            i += 1
            j += 1
        elif i < len(prima) and (j == len(dopo) or lunghezze[i + 1][j] >= lunghezze[i][j + 1]):
            modifiche.append(f"Rimossa · Riga {i + 1} · {prima[i]}")
            rimosse += 1
            i += 1
        else:
            modifiche.append(f"Aggiunta · Riga {j + 1} · {dopo[j]}")
            aggiunte += 1
            j += 1
    return rimosse, aggiunte, modifiche
