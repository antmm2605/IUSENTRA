"""Trasferimento confermato di un allegato raster alla libreria del Sito Studio."""
from __future__ import annotations

import base64
import io
import json
import re
import secrets
import time
from hashlib import sha256
from pathlib import PureWindowsPath

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "carica_immagine_sito"
_VIRGOLETTE = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_RICHIESTA = re.compile(
    r"carica (?:l[’']immagine allegata|(?:il )?file allegato)(?: (?P<nome>" + _VIRGOLETTE + r"))?"
    r" (?:nel|sul) sito (?:dello studio|studio)"
    r"(?: con testo alternativo (?P<alt>" + _VIRGOLETTE + r"))?[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma caricamento immagine sito ([a-f0-9]{24}) ([a-f0-9]{32})", re.I)
_FORMATI = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".ico": "ICO"}
_FORMATI_PIL = tuple(dict.fromkeys(_FORMATI.values()))


def carica_immagine_sito_http_payload(question: str, allegati: list, file_originale: object) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, url_for
    from PIL import Image
    from werkzeug.datastructures import FileStorage
    from werkzeug.exceptions import Forbidden
    from pct.sync import FileLock
    from tools.lex_document_context import MAX_ATTACHMENT_BYTES
    from web.services.studio_site_assets import _max_image_bytes, save_builder_asset
    from web.services.studio_site_runtime import audit_studio_site_action, find_site_for_current_tenant

    def risposta(testo, scheda=None):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Sito Studio IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    try:
        sito = find_site_for_current_tenant()
        if not sito:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        contesto = [str(g.utente_corrente.id), int(sito["id"]), sito["public_slug"]]
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            with FileLock(str(percorso)):
                try:
                    dati = json.loads(percorso.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return risposta("La conferma non è più disponibile.")
                if dati["contesto"] != contesto or dati["allegato"] != conferma[2].casefold() or time.time() - dati["creato"] > TTL:
                    return risposta("La conferma non è valida per la sessione attiva.")
                limite = min(_max_image_bytes(), MAX_ATTACHMENT_BYTES)
                if not isinstance(file_originale, str) or not file_originale:
                    return risposta("L’originale non è disponibile. Allega di nuovo l’immagine.")
                if len(file_originale) > ((limite + 2) // 3) * 4:
                    return risposta("L’immagine supera il limite di caricamento.")
                try:
                    contenuto = base64.b64decode(file_originale, validate=True)
                except ValueError:
                    return risposta("L’originale non è leggibile. Allega di nuovo l’immagine.")
                if not contenuto or len(contenuto) > limite or sha256(contenuto).hexdigest() != dati["impronta"]:
                    return risposta("L’originale non coincide con l’immagine proposta o supera il limite.")
                try:
                    with Image.open(io.BytesIO(contenuto), formats=_FORMATI_PIL) as immagine:
                        if immagine.format != dati["formato"]:
                            return risposta("Il contenuto dell’immagine non corrisponde all’estensione del file.")
                        immagine.verify()
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                    return risposta("L’originale non è un’immagine raster leggibile.")
                with io.BytesIO(contenuto) as stream:
                    salvato = save_builder_asset(sito, FileStorage(stream=stream, filename=dati["nome"]), payload={"alt_text": dati["alt"]})
                percorso.unlink(missing_ok=True)
                audit_studio_site_action("sito_studio.lex.carica_immagine", resource_id=str(salvato["id"]), details="Allegato della chat")
                scheda = _scheda(salvato["title"], [("ID immagine", salvato["id"]), ("Testo alternativo", salvato["alt_text"])])
                scheda["actions"] = [
                    {"label": "Apri immagine", "href": url_for("studio_site_builder.get_asset_file", asset_id=salvato["id"])},
                ]
                return risposta("Immagine caricata nella libreria del Sito Studio.", scheda)

        alt = (proposta["alt"] or "").strip(' “„”«»"')
        if not alt or len(alt) > 500:
            return risposta("Indica un testo alternativo da 1 a 500 caratteri tra virgolette.")
        nome = (proposta["nome"] or "").strip(' “„”«»"').casefold()
        candidati = []
        for voce in allegati:
            if not isinstance(voce, dict):
                continue
            filename = str(voce.get("name") or "")
            estensione = PureWindowsPath(filename).suffix.casefold()
            if estensione in _FORMATI and (not nome or nome == filename.casefold()):
                candidati.append((voce, filename, estensione))
        if len(candidati) != 1:
            return risposta("Allega un solo PNG, JPEG, WebP o ICO, oppure indica tra virgolette il nome esatto dell’immagine.")
        voce, filename, estensione = candidati[0]
        allegato = str(voce.get("id") or "").casefold()
        impronta = str(voce.get("archive_sha256") or "").casefold()
        if PureWindowsPath(filename).name != filename or any(c in filename for c in "/\\\0\r\n"):
            return risposta("Il nome del file allegato non è valido.")
        if not re.fullmatch(r"[a-f0-9]{32}", allegato) or not re.fullmatch(r"[a-f0-9]{64}", impronta):
            return risposta("L’originale non è disponibile. Allega di nuovo l’immagine.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "allegato": allegato, "impronta": impronta,
            "nome": filename, "alt": alt, "formato": _FORMATI[estensione],
        })
        scheda = _scheda(filename, [("Libreria", "Sito Studio"), ("Testo alternativo", alt)])
        scheda["actions"] = [{
            "label": "Conferma caricamento immagine",
            "prompt": f"Conferma caricamento immagine sito {nonce} {allegato}",
        }]
        return risposta("Verifica l’immagine prima di trasferirla nella libreria del sito pubblico.", scheda)
    except Forbidden:
        return risposta("Il profilo attivo non consente di caricare immagini nel Sito Studio.")
    except ValueError as exc:
        return risposta(str(exc))
    except Exception:
        current_app.logger.exception("Caricamento Lex dell’immagine Sito Studio non riuscito")
        return risposta("Caricamento interrotto. Verifica la libreria prima di riprovare.")
