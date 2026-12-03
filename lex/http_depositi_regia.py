"""Sessioni, ricevute e cronologia del deposito nella Regia Operativa."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|consulta|leggi|elenca|apri|scarica|carica)\s+(?:(?:le|la|il|una)\s+)?"
    r"(?P<ambito>sessioni (?:di )?deposito|cronologia (?:del )?deposito|ricevut[ae] (?:del )?deposito|"
    r"pacchetto prove (?:del )?deposito|evidence pack)(?:\s+(?:regia|della regia))"
    r"(?:\s+(?:sessione\s+)?(?:id\s+)?(?P<sessione>dep_[a-z0-9_-]+|ultima))?"
    r"(?:\s+(?:del|nel) fascicolo\s+(?P<fascicolo>.+?))?"
    r"(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def _scheda_sessione(sessione, formatta) -> dict:
    return _scheda(f"Sessione {sessione.id}", [
        ("Profilo", sessione.profile_id), ("Canale", sessione.channel), ("Stato", sessione.status),
        ("Trasporto", sessione.transport_mode), ("Predeposito", sessione.predeposit_status),
        ("Creata", formatta(sessione.created_at)), ("Aggiornata", formatta(sessione.updated_at)),
        ("Ricevuta finale", sessione.final_receipt_id), ("Messaggi", " · ".join(sessione.messages)),
    ])


def depositi_regia_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import g, current_app
    from pct.formatting import format_datetime_it
    from web.helpers import get_fascicoli, get_practice_engine

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="depositi_regia")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Regia Operativa", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le sessioni di deposito.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), (match["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    fid = str(fascicolo.id)
    ambito = match["ambito"].casefold()
    carica = question.strip().casefold().startswith("carica ")
    if carica and (not ambito.startswith("ricevut") or not utente.ha_permesso("fascicoli.scrivi")):
        return risposta("Per caricare un originale serve il permesso di scrittura sul fascicolo.")
    riferimento = (match["sessione"] or "").casefold()
    pagina = int(match["pagina"] or 1)
    riepilogo = _scheda(fascicolo.titolo, [
        ("Fascicolo", fascicolo.numero), ("Ufficio giudiziario", fascicolo.tribunale), ("Registro", fascicolo.rg_completo),
    ])
    base = f"/api/v1/ui/fascicoli/{quote(fid, safe='')}/depositi"
    riepilogo["actions"] = [{"label": "Apri il presidio del fascicolo", "href": f"/fascicoli/{quote(fid, safe='')}#presidio-fascicolo"}]
    blocchi = [riepilogo]
    try:
        repo = get_practice_engine()
        sessioni = repo.list_deposit_sessions(fid)
        if not sessioni:
            return risposta("Il fascicolo non ha sessioni di deposito nella Regia.", blocchi)
        if ambito.startswith("sessioni") and not riferimento:
            righe = [_scheda_sessione(s, format_datetime_it) for s in sessioni]
        else:
            if not riferimento and len(sessioni) > 1:
                return risposta("Indica l’ID della sessione oppure scrivi «ultima».",
                                [*blocchi, *(_scheda_sessione(s, format_datetime_it) for s in sessioni[:_PER_PAGINA])])
            sessione = sessioni[0] if riferimento in {"", "ultima"} else next(
                (s for s in sessioni if s.id.casefold() == riferimento), None,
            )
            if sessione is None:
                return risposta("La sessione indicata non appartiene al fascicolo.", blocchi)
            href = f"{base}/{quote(sessione.id, safe='')}"
            scheda = _scheda_sessione(sessione, format_datetime_it)
            scheda["actions"] = [{"label": "Scarica il pacchetto prove", "href": f"{href}/evidence-pack"}]
            if ambito.startswith("ricevut") and utente.ha_permesso("fascicoli.scrivi"):
                scheda["actions"].append({"label": "Carica ricevuta originale", "href": f"{href}/ricevute/carica"})
            blocchi.append(scheda)
            if carica:
                return risposta("Apri il caricamento guidato per questa sessione.", blocchi)
            if ambito.startswith(("pacchetto", "evidence", "sessioni")):
                return risposta("Sessione di deposito e pacchetto prove del gestionale.", blocchi)
            righe = []
            if ambito.startswith("cronologia"):
                righe = [_scheda(r.event_type, [
                    ("Stato", r.status), ("Messaggio", r.message), ("Data", format_datetime_it(r.created_at)),
                    ("Riferimento", r.evidence_ref),
                ]) for r in repo.list_timeline(sessione.id) if r.fascicolo_id == fid]
            else:
                for r in repo.list_receipts(sessione.id):
                    if r.fascicolo_id != fid:
                        continue
                    ricevuta = _scheda(r.original_name or r.receipt_type, [
                        ("Tipo", r.receipt_type), ("Stato", r.status), ("Fonte", r.source),
                        ("Messaggio", r.message), ("Registrata", format_datetime_it(r.imported_at)),
                        ("Impronta SHA-256", r.original_hash_sha256),
                    ])
                    if r.original_path and r.original_hash_sha256:
                        ricevuta["actions"] = [{"label": "Scarica la ricevuta originale",
                                                "href": f"{href}/ricevute/{quote(r.id, safe='')}/originale"}]
                    righe.append(ricevuta)
    except Exception:
        current_app.logger.exception("Lettura sessioni di deposito da Lex non riuscita")
        return risposta("Le sessioni di deposito non sono disponibili. Riprova.")

    if not righe:
        return risposta("Il gestionale non riporta voci per questa sezione.", blocchi)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"I risultati sono disponibili in {pagine} pagine.", blocchi)
    inizio = (pagina - 1) * _PER_PAGINA
    return risposta(f"Pagina {pagina} di {pagine}.", [*blocchi, *righe[inizio:inizio + _PER_PAGINA]])
