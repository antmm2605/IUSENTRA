"""Lettura in chat degli originali MIME conservati da IUSENTRA."""
from __future__ import annotations

import re
import sqlite3
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from textwrap import wrap
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_VERBO = r"\s*(?:leggi|mostra(?:mi)?|apri)\s+(?:(?:il|la)\s+|l['’])?"
_PAGINA = r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?\s*[.!?]?\s*$"
_LINK = re.compile(
    _VERBO + r"(?:/fascicoli/(?P<fascicolo>[\w-]{1,200})/documenti/(?P<documento>[\w-]{1,200})/(?:visualizza|scarica)"
    r"|(?:/api/pec/messages/(?P<pec_link>[\w-]{1,200})/mime|PEC di audit id\s+(?P<pec_id>[\w-]{1,200})))" + _PAGINA,
    re.I,
)
_ALLEGATO = re.compile(
    r"(?P<azione>leggi|sintetizza) l['’]allegato indice (?P<indice>\d{1,5}) dell['’]originale (?P<href>/\S+)"
    r"(?: impronta (?P<impronta>[a-f0-9]{64}))?"
    r"(?: pagina (?P<pagina>[1-9]\d{0,4})(?: parte (?P<parte>[1-9]\d{0,4}))?"
    r"| da pagina (?P<prima>[1-9]\d{0,4}) a pagina (?P<ultima>[1-9]\d{0,4}))?",
    re.I,
)
_NOME = re.compile(
    _VERBO + r"(?:messaggio\s+)?EML(?: archiviato)?\s+(.+?)\s+(?:del fascicolo|della pratica)\s+(.+?)"
    + _PAGINA,
    re.I,
)


def eml_archiviato_http_payload(question: str) -> dict | None:
    allegato = _ALLEGATO.fullmatch(question.strip().rstrip(".?!"))
    link = _LINK.fullmatch(f"Leggi {allegato['href']}" if allegato else question)
    nome = None if allegato else _NOME.fullmatch(question)
    if not (link or nome):
        return None

    from flask import g
    from pct.document_crypto import decrypt_doc
    from web.blueprints.pec_pipeline_api import _repo
    from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
    from web.helpers import get_fascicoli
    from web.services.react_email_bridge import fascicolo_email_archiviate
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.tenant_paths import TenantDataPathError

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="eml_archiviato")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.leggi"):
        return risposta("Il profilo attivo non consente di leggere le comunicazioni.")

    richiesta = link or nome
    pagina = int(richiesta["pagina"] or 1)
    pec_id = (link["pec_link"] or link["pec_id"]) if link else ""
    impronta_mime = ""
    if pec_id:
        href = f"/api/pec/messages/{quote(pec_id, safe='')}/mime"
        fonte = "Archivio PEC"
        try:
            repo = _repo(read_only=True)
            with repo.connect() as conn:
                riga = repo.get_message_row(conn, pec_id)
                raw = riga["original_mime"]
                impronta_mime = str(riga["mime_sha256"] or "")
        except (KeyError, OSError, sqlite3.Error, TenantDataPathError):
            return risposta("L’originale MIME di questa PEC non è disponibile nello studio attivo.")
        nome_file = f"{pec_id}.eml"
    else:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        gestore = get_fascicoli()
        riferimento = link["fascicolo"] if link else nome[2].strip(' “„”«»"')
        fascicoli = fascicoli_per_riferimento(gestore, riferimento)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")

        fascicolo = fascicoli[0]
        archiviate = fascicolo_email_archiviate(fascicolo)
        if link:
            documenti = [voce for voce in archiviate if str(voce["id"]) == link["documento"]]
        else:
            cercato = nome[1].strip(' “„”«»"').casefold()
            documenti = [voce for voce in archiviate if voce["name"].casefold() == cercato]
        if len(documenti) != 1:
            return risposta("Indica un solo messaggio EML presente tra i documenti correnti del fascicolo.")
        documento = documenti[0]
        nome_file = documento["name"]
        fonte = f"Documenti del fascicolo · {fascicolo.titolo}"
        href = documento["href"] + "?download=1"
        try:
            percorso = percorso_documento_lettura(gestore, fascicolo.id, documento["id"])
            if percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
                return risposta("L’originale supera il limite del lettore interattivo di IUSENTRA.")
            raw = decrypt_doc(percorso.read_bytes())
        except (ValueError, KeyError, OSError):
            return risposta("L’originale EML di questo documento non è disponibile.")

    if raw and len(raw) > MAX_DOCUMENTO_BYTES:
        return risposta("L’originale supera il limite del lettore interattivo di IUSENTRA.")
    if impronta_mime and raw and sha256(raw).hexdigest() != impronta_mime:
        return risposta("L’originale MIME di questa PEC non coincide con l’impronta registrata.")
    return _risposta_originale(
        risposta, raw, nome_file, fonte, href, pagina, allegato, impronta_mime=impronta_mime,
    )


def _risposta_originale(
    risposta, raw, nome_file: str, fonte: str, href: str, pagina: int, allegato=None, *, impronta_mime: str = "",
) -> dict:
    from pct.email_client import GestioneEmailRicevute
    from web.services.react_email_bridge import _message_readable_text, _safe_text

    azioni = {"type": "actions", "title": "Originale", "items": [{"label": "Apri il messaggio originale", "href": href}]}
    if not raw:
        return risposta("L’originale è presente nel registro ma il contenuto MIME non è disponibile.", [azioni])
    try:
        messaggio = BytesParser(policy=policy.default).parsebytes(raw)
        campi = []
        for etichetta, chiave in (("Mittente", "From"), ("Destinatari", "To"), ("Data", "Date")):
            if valore := _safe_text(messaggio.get(chiave)):
                campi.append({"label": etichetta, "value": valore})
        file_mime = GestioneEmailRicevute._iter_allegati_da_eml(raw)
        corpo = _message_readable_text(messaggio)
        oggetto = _safe_text(messaggio.get("Subject"))
    except (ValueError, TypeError, RecursionError):
        return risposta("L’originale è disponibile. Lex non riesce a leggerne il formato MIME.", [azioni])
    if not messaggio.keys():
        return risposta("L’originale è disponibile ma non contiene intestazioni MIME leggibili.", [azioni])

    riferimento = href.partition("?")[0]
    if allegato:
        return _leggi_allegato_originale(risposta, allegato, file_mime, riferimento, azioni)

    blocchi = [{"type": "client_card", "title": oggetto or nome_file, "subtitle": fonte, "fields": campi}]
    for indice, voce in enumerate(file_mime):
        nome_allegato = _safe_text(voce["nome"])
        comando = f"l’allegato indice {indice} dell’originale {riferimento} impronta {voce['sha256']}"
        collegamenti = [
            {"label": "Leggi l’allegato", "prompt": f"Leggi {comando}"},
            {"label": "Sintetizza l’allegato", "prompt": f"Sintetizza {comando}"},
        ]
        if riferimento.startswith("/fascicoli/"):
            base = riferimento.rsplit("/", 1)[0]
            link = f"{base}/allegati-eml/{indice}?impronta={voce['sha256']}"
            if voce["data"].startswith(b"%PDF-"):
                collegamenti.append({"label": "Apri PDF originale", "href": link})
            collegamenti.append({"label": "Scarica l’allegato originale", "kind": "download", "href": link + "&download=1"})
        elif impronta_mime:
            base = riferimento.rsplit("/", 1)[0]
            link = f"{base}/attachments/{indice}?impronta={impronta_mime}"
            if voce["data"].startswith(b"%PDF-"):
                collegamenti.append({"label": "Apri PDF originale", "href": link + "&anteprima=1"})
            collegamenti.append({"label": "Scarica l’allegato originale", "kind": "download", "href": link})
        blocchi.append({
            "type": "client_card", "title": nome_allegato,
            "fields": [{"label": "Indice nel messaggio", "value": str(indice)}],
            "actions": collegamenti,
        })
    pagine = wrap(corpo, width=9000, expand_tabs=False, replace_whitespace=False, drop_whitespace=False)
    testo = "Messaggio letto dall’originale archiviato."
    if not pagine:
        testo += " Il corpo del messaggio non è disponibile."
    elif pagina > len(pagine):
        testo += f" Il testo è disponibile in {len(pagine)} pagine."
    else:
        blocchi.append({"type": "document_text", "title": "Testo del messaggio", "text": pagine[pagina - 1]})
        if len(pagine) > 1:
            testo += f" Pagina {pagina} di {len(pagine)}."
        if pagina < len(pagine):
            testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, [*blocchi, azioni])



def _leggi_allegato_originale(risposta, richiesta, file_mime, href: str, fonte: dict) -> dict:
    from web.services.document_tools import DocumentToolError

    from .http_documento_cliente import _sintesi_documento, _testo_documento, formatta_testo_documento

    indice = int(richiesta["indice"])
    if indice >= len(file_mime):
        return risposta("L’indice indicato non corrisponde a un allegato dell’originale.", [fonte])
    voce = file_mime[indice]
    impronta = voce["sha256"]
    if richiesta["impronta"] and richiesta["impronta"].casefold() != impronta:
        return risposta("L’allegato è cambiato. Riapri il messaggio originale.", [fonte])
    azione = richiesta["azione"].casefold()
    comando = f"{azione.capitalize()} l’allegato indice {indice} dell’originale {href} impronta {impronta}"
    pagina = int(richiesta["prima"] or richiesta["pagina"] or 1)
    try:
        if azione == "sintetizza" and not richiesta["parte"]:
            ultima = richiesta["ultima"] or richiesta["pagina"]
            testo, blocchi = _sintesi_documento(
                voce["data"], voce["nome"], pagina, int(ultima) if ultima else None, comando=comando,
            )
        elif azione == "leggi" and not richiesta["prima"]:
            estratto, totale, origine, avvisi = _testo_documento(voce["data"], voce["nome"], pagina)
            testo, blocchi = formatta_testo_documento(
                estratto, totale, origine, avvisi, voce["nome"], pagina, int(richiesta["parte"] or 1), comando=comando,
            )
        else:
            return risposta("Indica una pagina per la lettura oppure un intervallo per la sintesi.", [fonte])
    except DocumentToolError as errore:
        return risposta(f"Il lettore non ha restituito il testo dell’allegato. {errore}", [fonte])
    return risposta(testo, [*blocchi, fonte])
