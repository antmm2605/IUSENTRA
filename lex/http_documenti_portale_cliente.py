"""Lettura e download dei documenti del Portale Clienti nel fascicolo indicato."""
from __future__ import annotations

import hashlib
import re

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .portale_cliente_link import url_portale_cliente
from .http_documento_cliente import _sintesi_documento, _testo_documento, formatta_testo_documento

_LISTA = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:i )?documenti (?:(?:del|nel) portale clienti|ricevuti (?:del|nel) portale(?: clienti)?) del fascicolo"
    r"\s+(.+?)(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_DOCUMENTO = re.compile(
    r"(mostra(?:mi)?|apri|scarica|leggi(?:mi)?|sintetizza) (?:il )?documento\s+(.+?)\s+"
    r"(?:del|nel) portale(?: clienti)? del fascicolo\s+(.+?)"
    r"(?: pagina ([1-9]\d{0,3})(?: parte ([1-9]\d{0,3}))?| pagine ([1-9]\d{0,3})[–-]([1-9]\d{0,3}))?",
    re.I,
)
_PER_PAGINA = 12


def documenti_portale_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    elenco = _LISTA.fullmatch(testo)
    documento = _DOCUMENTO.fullmatch(testo)
    if not (elenco or documento):
        return None

    from flask import current_app, g, url_for
    from pct.condivisione import RuoloCondivisione
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.react_client_portal_bridge import _current_tenant_id, repository_for_current_request, studio_document_download

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="documenti_portale_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Portale Clienti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare i documenti del portale.")
    riferimento = elenco[1] if elenco else documento[3]
    candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento)
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
    fascicolo = candidati[0]
    runtime = current_app.extensions.get("core_runtime") or {}
    accessibile = runtime.get("cliente_accessibile")
    if not fascicolo.id_cliente or not callable(accessibile) or not accessibile(fascicolo.id_cliente, RuoloCondivisione.LETTURA):
        return risposta("La cartella del cliente collegato non è accessibile.")

    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    pratica = repo.pratica_del_fascicolo(tenant_id, fascicolo.id)
    if not pratica or pratica["client_id"] != fascicolo.id_cliente:
        return risposta("Per questo fascicolo non risulta una pratica nel Portale Clienti.")
    righe = repo.documenti_della_pratica(tenant_id, pratica["id"], fascicolo.id_cliente)
    url = url_portale_cliente(fascicolo.id_cliente, pratica["id"])
    riferimento_esatto = f"nel Portale Clienti del fascicolo ID {fascicolo.id}"

    def azioni(voce: dict) -> list[dict]:
        id_doc = voce["id"]
        sha = voce["sha256"]
        parametri = {"sha256": sha} if re.fullmatch(r"[a-f0-9]{64}", sha or "") else {}
        download = url_for("api_v1_client_portal.studio_document_file", document_id=id_doc, **parametri)
        elementi = [{"label": "Scarica il documento", "href": download}]
        if voce["content_type"] == "application/pdf":
            inline = url_for("api_v1_client_portal.studio_document_file", document_id=id_doc, inline="1", **parametri)
            elementi.insert(0, {"label": "Apri PDF", "href": inline})
        elementi.append({"label": "Leggi il testo", "prompt": f"Leggi il documento ID {id_doc} {riferimento_esatto}"})
        return elementi

    def scheda(voce: dict) -> dict:
        valori = (
            ("ID documento", voce["id"]), ("Stato", voce["status"]), ("Tipo", voce["content_type"]),
            ("Caricato il", voce["uploaded_at"]), ("Richiesta", voce["request_id"]),
            ("Revisionato il", voce["reviewed_at"]), ("Nota di revisione", voce["review_note"]),
        )
        return {
            "type": "client_card", "title": voce["filename"], "subtitle": fascicolo.titolo, "url": url,
            "fields": [{"label": label, "value": valore} for label, valore in valori if valore], "actions": azioni(voce),
        }

    if elenco:
        if not righe:
            return risposta("La pratica non contiene documenti visibili.")
        pagina = int(elenco[2] or 1)
        pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
        if pagina > pagine:
            return risposta(f"La pagina richiesta non è disponibile. Le pagine sono {pagine}.")
        inizio = (pagina - 1) * _PER_PAGINA
        blocchi = [scheda(voce) for voce in righe[inizio:inizio + _PER_PAGINA]]
        pulsanti = [{"label": label, "prompt": f"Elenca i documenti del Portale Clienti del fascicolo ID {fascicolo.id} pagina {numero}"}
                    for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                    if 1 <= numero <= pagine]
        if pulsanti:
            blocchi.append({"type": "actions", "title": "Documenti del portale", "items": pulsanti})
        return risposta(f"Documenti del portale per «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", blocchi)

    ricerca = normalize_text(documento[2])
    if ricerca.startswith("id "):
        trovati = [voce for voce in righe if ricerca[3:] == normalize_text(voce["id"])]
    else:
        trovati = [voce for voce in righe if ricerca == normalize_text(voce["filename"])]
    if not trovati:
        return risposta("Nessun documento della pratica corrisponde al riferimento.")
    if len(trovati) != 1:
        return risposta("Il nome corrisponde a più documenti. Indica l’ID del documento.", [scheda(v) for v in trovati[:12]])

    voce = trovati[0]
    azione = documento[1].casefold()
    if not azione.startswith("leggi") and azione != "sintetizza":
        return risposta(f"Documento «{voce['filename']}» nel Portale Clienti.", [scheda(voce)])
    fonte = {"type": "actions", "title": "Documento del portale", "items": azioni(voce)[:-1]}
    risultato = studio_document_download(voce["id"])
    if isinstance(risultato, dict):
        return risposta(str(risultato.get("message") or "Documento non disponibile."), [fonte])
    path, nome, _ = risultato
    try:
        if path.stat().st_size > MAX_DOCUMENTO_BYTES:
            return risposta("Il file supera il limite del lettore interattivo di IUSENTRA.", [fonte])
        dati = path.read_bytes()
        if voce["sha256"] and hashlib.sha256(dati).hexdigest() != voce["sha256"]:
            return risposta("L’impronta del file non corrisponde a quella registrata nel portale.", [fonte])
        pagina = int(documento[4] or documento[6] or 1)
        esatto = f"il documento ID {voce['id']} {riferimento_esatto}"
        if azione == "sintetizza":
            ultima = int(documento[7]) if documento[7] else (pagina if documento[4] else None)
            messaggio, blocchi = _sintesi_documento(dati, nome, pagina, ultima, comando=f"Sintetizza {esatto}")
        else:
            estratto = _testo_documento(dati, nome, pagina)
            messaggio, blocchi = formatta_testo_documento(
                *estratto, nome, pagina, int(documento[5] or 1), comando=f"Leggi {esatto}",
            )
    except Exception:
        current_app.logger.exception("Lettura documento del portale non riuscita")
        return risposta("Il contenuto del documento non è disponibile per la lettura.", [fonte])
    return risposta(messaggio, [*blocchi, fonte])
