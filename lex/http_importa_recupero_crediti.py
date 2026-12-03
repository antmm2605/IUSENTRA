"""Importazione confermata di un CSV archiviato in un fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from hashlib import sha256
from pathlib import PurePath

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_ID = r"([a-z0-9][a-z0-9_-]{0,127})"
_RICHIESTA = re.compile(
    rf"importa il csv di recupero crediti documento id {_ID} del fascicolo id {_ID} per il creditore id {_ID}"
    r"(?:; lotto (.{1,80}))?", re.I,
)
_CONFERMA = re.compile(r"conferma importazione recupero crediti ([a-f0-9]{24})", re.I)
_AMBITO = "importazione_recupero_crediti"
_LIMITE = 5 * 1024 * 1024


def importa_recupero_crediti_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?")
    richiesta = _RICHIESTA.fullmatch(domanda)
    conferma = _CONFERMA.fullmatch(domanda)
    if not (richiesta or conferma):
        return None

    from flask import current_app, g, session
    from pct.document_crypto import decrypt_doc
    from pct.ora_italiana import oggi_roma
    from pct.recupero_crediti.archivio import ArchivioRecupero
    from pct.recupero_crediti.importazione import leggi_csv
    from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.recupero_crediti_runtime import importa

    def risposta(testo, blocchi=()):
        payload = direct_answer_payload(question, testo, query_type="importa_recupero_crediti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Recupero crediti in serie IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi", "clienti.leggi")):
        return risposta("Il profilo attivo non consente l’importazione di posizioni di recupero crediti.")
    studio = session.get("tenant_slug")
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri l’importazione.")
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri l’importazione.")
        did, fid, cid, lotto = proposta["riferimenti"]
    else:
        did, fid, cid, lotto = richiesta.groups()
        lotto = (lotto or "").strip() or f"Lotto del {oggi_roma().strftime('%d/%m/%Y')}"

    gestore = get_fascicoli()
    pratiche = fascicoli_per_riferimento(gestore, f"id {fid}")
    if len(pratiche) != 1:
        return risposta("Il fascicolo richiesto non è disponibile.")
    cliente = get_clienti().get(cid) if cliente_visibile(cid) else None
    if not cliente:
        return risposta("Il creditore non è disponibile nell’anagrafica visibile.")
    documento = next((doc for doc in pratiche[0].documenti if str(doc.id) == did), None)
    if not documento or PurePath(documento.nome).suffix.casefold() != ".csv":
        return risposta("Indica un documento CSV archiviato nel fascicolo.")
    try:
        file = percorso_documento_lettura(gestore, fid, did)
        with file.open("rb") as sorgente:
            grezzo = sorgente.read(_LIMITE + 4097)
        if len(grezzo) > _LIMITE + 4096:
            return risposta("Il file supera il limite di 5 MB.")
        contenuto = decrypt_doc(grezzo)
        if len(contenuto) > _LIMITE:
            return risposta("Il file supera il limite di 5 MB.")
        impronta = sha256(contenuto).hexdigest()
    except (OSError, ValueError):
        return risposta("Il CSV archiviato non è leggibile.")
    if conferma and (impronta != proposta["impronta"] or cliente.nome_completo != proposta["creditore"]):
        return risposta("Il documento o l’anagrafica del creditore è cambiata. Riapri l’importazione.")

    posizioni, errori = leggi_csv(contenuto, creditore_id=cliente.id, creditore=cliente.nome_completo, lotto=lotto)
    if not posizioni:
        return risposta("Nessuna posizione importabile. " + " ".join(errori[:5]))
    if conferma:
        try:
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri l’importazione.")
        runtime = current_app.extensions["core_runtime"]
        esito = importa(ArchivioRecupero.accanto_a(runtime["get_config_studio"]().percorso), posizioni)
        runtime["audit"]("recupero_crediti.importato", "recupero_crediti", lotto,
                         dettagli=f"importate={esito['importate']} errori={len(errori)}")
        return risposta(f"Posizioni importate: {esito['importate']}. Già presenti: {esito['gia_presenti']}. "
                        f"Righe da correggere: {len(errori)}.", [{
            "type": "actions", "title": "Recupero crediti in serie", "items": [
                {"label": "Mostra il lotto", "prompt": f"Mostra il recupero crediti in serie lotto «{lotto}»"},
                {"label": "Apri Recupero crediti in serie", "href": "/recupero-crediti"},
            ],
        }])

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {"riferimenti": [did, fid, cid, lotto], "impronta": impronta,
                                   "creditore": cliente.nome_completo, "studio": studio,
                                   "utente": str(utente.id), "creato": time.time()})
    campi = [{"label": label, "value": valore} for label, valore in (
        ("Documento", documento.nome), ("Creditore", cliente.nome_completo), ("Lotto", lotto),
        ("Posizioni lette", str(len(posizioni))), ("Righe da correggere", str(len(errori))),
    )]
    campi.extend({"label": "Riga da correggere", "value": errore} for errore in errori[:50])
    return risposta("Controlla l’anteprima del CSV prima di importare le posizioni valide.", [
        {"type": "client_card", "title": lotto, "fields": campi},
        {"type": "actions", "title": "Recupero crediti in serie", "items": [
            {"label": "Conferma importazione CSV", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma importazione recupero crediti {nonce}"},
        ]},
    ])
