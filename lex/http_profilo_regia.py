"""Lettura e applicazione esplicita dei profili della Regia Operativa."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(mostra(?:mi)?|consulta|leggi|elenca|applica|scegli|cambia) (?:il )?"
    r"profilo (?:operativo|procedurale)(?: (?:codice )?([A-Z][A-Z0-9_]{2,}))?"
    r"(?: (?:del|nel|per il) fascicolo (.+?))?(?: pagina ([1-9]\d{0,3}))?",
    re.I,
)
_CONFERMA = re.compile(r"conferma profilo regia ([a-f0-9]{24})", re.I)
_AMBITO = "profilo_regia"


def _opzioni(profilo: dict, da_confermare: bool) -> dict:
    righe = ([profilo.get("candidate"), *profilo.get("alternatives", [])]
             if da_confermare else profilo.get("changeOptions", []))
    opzioni = {}
    for riga in righe:
        if isinstance(riga, dict):
            codice = riga.get("code") or riga.get("procedureCode") or riga.get("procedure_code")
            if codice:
                opzioni.setdefault(codice.upper(), riga)
    return opzioni


def profilo_regia_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.blueprints.api_v1_react import (
        _applica_profilo_regia, _revisione_profilo_regia, fascicolo_regia_operativa,
    )
    from web.helpers import get_fascicoli, get_practice_engine

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="profilo_procedurale")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Regia Operativa", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    scrittura = bool(conferma or richiesta[1].casefold() in {"applica", "scegli", "cambia"})
    if scrittura and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di cambiare il profilo procedurale.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(_applica_profilo_regia(proposta["fascicolo"], {
                "profile_code": proposta["codice"], "revisione_profilo": proposta["revisione"],
                "reason": f"Conferma esplicita tramite Lex del profilo {proposta['codice']}.",
            }))
            dati = esito.get_json() or {}
            return risposta(dati.get("message") or dati.get("errore") or "Il gestionale non ha applicato il profilo.")

        riferimento = (richiesta[3] or "").strip(' “„”«»"')
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        fid = str(fascicolo.id)
        revisione = _revisione_profilo_regia(get_practice_engine(), fascicolo)
        dati = current_app.make_response(fascicolo_regia_operativa(fid)).get_json() or {}
        if dati.get("errore") or dati.get("notFound"):
            return risposta(dati.get("errore") or "Fascicolo non disponibile.")
        profilo = dati.get("profile") or {}
        testata = dati.get("header") or {}
        da_confermare = dati.get("page_state") == "profilo_da_confermare"
        opzioni = _opzioni(profilo, da_confermare)
        codice = (richiesta[2] or "").upper()
        if scrittura and codice and codice not in opzioni:
            return risposta("Il codice non figura tra le scelte disponibili per questo fascicolo.")
        riepilogo = _scheda(fascicolo.titolo, [
            ("Fascicolo", fascicolo.numero), ("Ufficio giudiziario", fascicolo.tribunale),
            ("Stato", "Da confermare" if da_confermare else "Applicato"),
            ("Profilo", testata.get("practiceType") or profilo.get("name")),
            ("Codice applicato", profilo.get("code") if not da_confermare else ""),
            ("Motivazione", profilo.get("reason")), ("Scelte disponibili", len(opzioni)),
        ])
        riepilogo["actions"] = [{"label": "Apri il presidio del fascicolo", "href": f"/fascicoli/{quote(fid, safe='')}#presidio-fascicolo"}]
        if scrittura and codice:
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id),
                          "studio": session.get("tenant_slug"), "fascicolo": fid, "codice": codice, "revisione": revisione})
            scelta = _scheda(opzioni[codice].get("name") or codice, [("Codice", codice),
                           ("Effetto", "Il gestionale applica il profilo e rigenera checklist e documenti richiesti.")])
            scelta["actions"] = [{"label": "Conferma profilo", "kind": "mutation", "requires_confirmation": True,
                                  "prompt": f"Conferma profilo regia {nonce}"}]
            return risposta("Verifica il profilo scelto prima di applicarlo.", [riepilogo, scelta])

        pagina = int(richiesta[4] or 1)
        pagine = max(1, (len(opzioni) + 7) // 8)
        if pagina > pagine:
            return risposta(f"Le scelte disponibili occupano {pagine} pagine.", [riepilogo])
        start = (pagina - 1) * 8
        schede = [_scheda(riga.get("name") or chiave, [
            ("Codice", chiave), ("Materia", riga.get("area")), ("Canale", riga.get("channel")),
            ("Registro", riga.get("registry")), ("Fonte", riga.get("source") or profilo.get("source")),
            ("Motivazione", riga.get("reason")),
        ]) for chiave, riga in list(opzioni.items())[start:start + 8]]
        return risposta(f"Profilo procedurale del fascicolo. Scelte disponibili, pagina {pagina} di {pagine}.", [riepilogo, *schede])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Operazione sul profilo procedurale da Lex non riuscita")
        return risposta("Il profilo procedurale non è disponibile. Riprova.")
