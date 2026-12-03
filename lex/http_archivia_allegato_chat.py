"""Archivia nel fascicolo il file originale scelto negli allegati della chat."""
from __future__ import annotations

import base64
import binascii
import io
import json
import re
import secrets
import time
from contextlib import closing
from hashlib import sha256
from pathlib import PureWindowsPath
from urllib.parse import quote

from flask import current_app, g, session
from werkzeug.datastructures import FileStorage

from tools.lex_document_context import MAX_ATTACHMENT_BYTES

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_documento_cliente import _seleziona_documenti

_RICHIESTA = re.compile(
    r'(?:archivia|salva|carica) (?:l[’\']allegato|(?:il )?file allegato|(?:il )?documento allegato)'
    r'(?: (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r'(?: (?:nel|del) fascicolo(?: (?P<fascicolo>.+?))?)?', re.I,
)
_SOSTITUZIONE = re.compile(
    r'(?:sostituisci|rimpiazza) (?:il )?documento (?P<documento>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r' con (?:l[’\']allegato|(?:il )?file allegato)(?: (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r'(?: (?:nel|del) fascicolo(?: (?P<fascicolo>.+?))?)?', re.I,
)
_CONFERMA = re.compile(r"conferma archiviazione allegato ([a-f0-9]{24}) ([a-f0-9]{32})", re.I)
_AMBITO = "archivia_allegato_chat"


def archivia_allegato_chat_http_payload(question: str, allegati: list, fascicolo_id: str, file_originale: object) -> dict | None:
    testo = question.strip().rstrip(".?!")
    sostituzione = _SOSTITUZIONE.fullmatch(testo)
    richiesta = sostituzione or _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.fascicoli import revisione_rinomina_documento, verifica_sostituzione_allegato
    from web.helpers import get_fascicoli
    from web.services.archivio_letture_runtime import _bytes_documento

    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di archiviare allegati nei fascicoli.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or proposta.get("allegato") != conferma[2].lower() or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            if not isinstance(file_originale, str) or not file_originale:
                return risposta("Il file originale non è più disponibile nella chat. Allegalo di nuovo e ripeti la richiesta.")
            if len(file_originale) > ((MAX_ATTACHMENT_BYTES + 2) // 3) * 4:
                return risposta("Il file supera il limite di 12 MB per gli allegati della chat.")
            try:
                dati = base64.b64decode(file_originale, validate=True)
            except (ValueError, binascii.Error):
                return risposta("Il file originale non è leggibile. Allegalo di nuovo.")
            if (not dati or len(dati) > MAX_ATTACHMENT_BYTES
                    or sha256(dati).hexdigest() != proposta["impronta"]):
                return risposta("Il file non coincide con quello della proposta. Allegalo di nuovo e ripeti la richiesta.")
            fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", proposta["fascicolo"])
            if len(fascicoli) != 1 or _identita_fascicolo(fascicoli[0]) != proposta.get("identita_fascicolo"):
                return risposta("I riferimenti del fascicolo sono cambiati. Riapri la proposta.")
            percorso.unlink()
            if proposta.get("documento"):
                return risposta("Nuova versione salvata. La versione precedente resta nello storico.",
                                salva_nuova_versione_lex(proposta, dati, utente))
            with closing(FileStorage(stream=io.BytesIO(dati), filename=proposta["nome"])) as allegato:
                esito = current_app.make_response(current_app.view_functions["carica_documento"](
                    proposta["fascicolo"], allegato=allegato,
                )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("messaggio") or "Il gestionale non ha archiviato il file.")
            base = f"/fascicoli/{quote(proposta['fascicolo'], safe='')}/documenti/{quote(esito['documento_id'], safe='')}"
            scheda = _scheda(proposta["nome"], [("Fascicolo", proposta["titolo"])])
            scheda["actions"] = [
                {"label": "Apri il documento archiviato", "href": base + "/visualizza"},
                {"label": "Scarica il documento archiviato", "href": base + "/scarica"},
            ]
            return risposta(esito["messaggio"], scheda)

        riferimento = (richiesta["fascicolo"] or "").strip(' “”«»"')
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        nome = (richiesta["nome"] or "").strip(' “”«»"').casefold()
        candidati = [a for a in allegati if isinstance(a, dict) and (not nome or str(a.get("name") or "").casefold() == nome)]
        if len(candidati) != 1:
            return risposta("Allega un solo file oppure indica tra virgolette il nome esatto dell’allegato da archiviare.")
        allegato = candidati[0]
        id_allegato = str(allegato.get("id") or "").lower()
        impronta = str(allegato.get("archive_sha256") or "").lower()
        nome_file = str(allegato.get("name") or "").strip()
        if not re.fullmatch(r"[a-f0-9]{32}", id_allegato) or not re.fullmatch(r"[a-f0-9]{64}", impronta):
            return risposta("Il file originale non è più disponibile nella chat. Allegalo di nuovo e ripeti la richiesta.")
        if (not nome_file or nome_file in {".", ".."} or PureWindowsPath(nome_file).name != nome_file
                or any(c in nome_file for c in "/\\\0\r\n")):
            return risposta("Il nome del file allegato non è valido.")
        fascicolo = fascicoli[0]
        destinazione = {}
        campi = [
            ("Fascicolo", fascicolo.titolo), ("R.G.", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale), ("Impronta del file allegato", impronta),
        ]
        if sostituzione:
            riferimento_doc = sostituzione["documento"].strip(' “”«»"')
            documenti = _seleziona_documenti(fascicoli, riferimento_doc)
            if len(documenti) != 1:
                return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
            _, documento = documenti[0]
            originale = _bytes_documento(str(fascicolo.id), documento)
            if not originale:
                return risposta("Il file corrente del documento non è disponibile.")
            verifica_sostituzione_allegato(documento, originale, nome_file)
            impronta_originale = sha256(originale).hexdigest()
            if impronta_originale == impronta:
                return risposta("L’allegato coincide con il file corrente.")
            destinazione = {"documento": str(documento.id),
                            "revisione": (*revisione_rinomina_documento(documento), impronta_originale)}
            campi.append(("Documento da sostituire", documento.nome))
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "titolo": fascicolo.titolo, "allegato": id_allegato,
                       "identita_fascicolo": _identita_fascicolo(fascicolo),
                       "nome": nome_file, "impronta": impronta, **destinazione})
        scheda = _scheda(nome_file, campi)
        label = "Conferma nuova versione" if sostituzione else "Conferma archiviazione allegato"
        scheda["actions"] = [{"label": label, "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma archiviazione allegato {nonce} {id_allegato}"}]
        messaggio = ("Verifica l’allegato e il documento. La versione corrente resterà nello storico dopo la conferma."
                     if sostituzione else "Verifica il file e il fascicolo prima di confermare l’archiviazione.")
        return risposta(messaggio, scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Archiviazione dell’allegato da Lex non riuscita")
        return risposta("Il gestionale non ha archiviato il file.")



def salva_nuova_versione_lex(proposta: dict, dati: bytes, utente) -> dict:
    from pct.document_crypto import encrypt_doc
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_cache import clear_react_fascicoli_list_cache

    gestore = get_fascicoli()
    fid, did = proposta["fascicolo"], proposta["documento"]
    if not fascicoli_per_riferimento(gestore, "", fid):
        raise ValueError("Fascicolo non trovato o non visibile.")
    documento = gestore.sostituisci_documento(
        fid, did, proposta["nome"], encrypt_doc(dati),
        caricato_da=utente.username, nome_originale=proposta["nome"], hash_contenuto_sha256=proposta["impronta"],
        salvataggio_mirato=True, revisione_attesa=tuple(proposta["revisione"]),
    )
    audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
    if callable(audit):
        audit("fascicoli.documento.sostituisci", "fascicolo", fid, dettagli=f"doc {did}")
    clear_react_fascicoli_list_cache()
    base = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(did, safe='')}"
    scheda = _scheda(documento.nome, [("Fascicolo", proposta["titolo"])])
    scheda["actions"] = [
        {"label": "Apri la nuova versione", "href": base + "/visualizza"},
        {"label": "Scarica la nuova versione", "href": base + "/scarica"},
    ]
    return scheda
