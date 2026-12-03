"""Checklist ufficiali dell'applicazione e controlli della regia del fascicolo."""
from __future__ import annotations

import re
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_CANALI = {
    "pct": "pct", "civile": "pct", "pst": "pst", "polisweb": "pst",
    "pdp": "pdp", "penale": "pdp", "pat": "pat", "tar": "pat", "siga": "pat", "amministrativo": "pat",
    "ptt": "ptt", "sigit": "ptt", "tributario": "ptt",
}
_GUIDA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta|elenca)\s+(?:(?:la|i) )?"
    r"(?:checklist (?:di |del )?deposito|controlli prima del deposito)"
    rf"(?:\s+(?:per (?:il )?)?({'|'.join(_CANALI)}))?\s*[.!?]?\s*$",
    re.I,
)
_FASCICOLO = re.compile(
    r"\s*(mostra(?:mi)?|leggi|consulta|elenca|esegui|avvia)\s+(?:la |i |il )?"
    r"(checklist (?:di |del )?deposito|documenti richiesti|(?:check|controll[io]|esiti|blocchi|avvisi) (?:di )?predeposito)"
    r"(?:\s+(?:del|nel|per il) fascicolo\s+(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def _scheda_voce(voce: dict, fid: str, documenti: dict[str, str], *, puo_validare: bool = False) -> dict:
    doc_id = str(voce.get("documentId") or voce.get("document_id") or "")
    codice = voce.get("slotKey")
    scheda = _scheda(voce.get("label") or voce.get("key") or "Controllo", [
        ("Codice requisito", codice), ("Stato", voce.get("status")), ("Gravità", voce.get("severity")), ("Dettaglio", voce.get("message")),
        ("Azione", voce.get("suggestedAction") or voce.get("suggested_action")),
        ("Obbligatorio", ("Sì" if voce["required"] else "No") if "required" in voce else ""),
        ("Bloccante", ("Sì" if voce["blocking"] else "No") if "blocking" in voce else ""),
        ("Documento collegato", documenti.get(doc_id) or doc_id), ("Verificato il", voce.get("lastValidationAt") or voce.get("created_at")),
    ])
    if doc_id in documenti:
        percorso = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(doc_id, safe='')}"
        scheda["actions"] = [{"label": "Apri il documento collegato", "href": f"{percorso}/visualizza"}]
        if codice and puo_validare and re.fullmatch(r"[a-z0-9_-]+", codice, re.I):
            scheda["actions"].append({
                "label": "Valida il requisito",
                "prompt": f"Valida il requisito {codice} del fascicolo {fid}",
            })
    return scheda


def checklist_deposito_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    fascicolo_match = _FASCICOLO.fullmatch(question)
    guida = _GUIDA.fullmatch(question)
    if not (guida or fascicolo_match):
        return None

    from flask import current_app, g
    from web.blueprints.api_v1_react import fascicolo_regia_operativa, fascicolo_regia_predeposito
    from web.helpers import get_fascicoli
    from web.services.react_telematico_bridge import _portal_surface_href, _surface_checklist

    titolo = "Controlli prima del deposito"

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="checklist_deposito")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": titolo, "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not (utente.ha_permesso("fascicoli.leggi") or (guida and utente.ha_permesso("telematico.leggi"))):
        return risposta("Il profilo attivo non consente questa consultazione.")

    if guida and (guida[1] or not fascicolo_id or not fascicolo_match):
        canale = _CANALI.get((guida[1] or "").casefold(), "")
        href = "/deposito/checklist"
        gruppi = _surface_checklist("checklist")
        if canale == "pct":
            gruppi = [gruppo for gruppo in gruppi if gruppo["id"] in {"kit-base", "pct"}]
        elif canale:
            gruppi = _surface_checklist("", canale)
            href = _portal_surface_href(canale, "#checklist-operativa")
        blocchi = []
        for gruppo in gruppi:
            scheda = _scheda(gruppo["title"], [
                (f"{voce['label']} (critico)" if voce["critical"] else voce["label"], voce["description"])
                for voce in gruppo["items"]
            ])
            blocchi.append(scheda)
        if blocchi:
            blocchi[0]["actions"] = [{"label": "Apri la checklist nel gestionale", "href": href}]
        if not canale:
            blocchi.append({"type": "actions", "items": [
                {"label": f"Controlli {nome}", "prompt": f"Mostra i controlli prima del deposito {sigla}"}
                for nome, sigla in (("civile", "PCT"), ("penale", "PDP"), ("amministrativo", "PAT"), ("tributario", "PTT"))
            ]})
        return risposta(f"{titolo}{' · ' + canale.upper() if canale else ''}.", blocchi)

    verbo, ambito, riferimento, pagina = fascicolo_match.groups()
    if not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il fascicolo.")
    esegui = verbo.lower() in {"esegui", "avvia"}
    if esegui and ambito.lower() not in {"check predeposito", "check di predeposito", "controllo predeposito", "controllo di predeposito"}:
        return risposta("Per lanciare la validazione usa «Esegui il check predeposito del fascicolo» e indica il fascicolo.")
    if esegui and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Per avviare il check predeposito serve il permesso di scrittura sul fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    fid = str(fascicolo.id)
    try:
        esito = current_app.make_response((fascicolo_regia_predeposito if esegui else fascicolo_regia_operativa)(fid))
        dati = esito.get_json() or {}
    except Exception:
        current_app.logger.exception("Lettura dei controlli di deposito del fascicolo da Lex non riuscita")
        return risposta("I controlli di deposito del fascicolo non sono disponibili. Riprova.")

    testata = dati.get("header", {})
    validazione = dati if esegui else dati.get("validation", {})
    scheda = _scheda(fascicolo.titolo, [
        ("Fascicolo", fascicolo.numero), ("Ufficio giudiziario", fascicolo.tribunale), ("Registro", fascicolo.rg_completo),
        ("Profilo", testata.get("practiceType")), ("Canale", testata.get("channel")),
        ("Stato dei controlli", validazione.get("status")), ("Blocchi", len(validazione.get("blockers", []))),
        ("Avvisi", len(validazione.get("warnings", []))), ("Prossima azione", testata.get("nextAction")),
        ("Indicazione del gestionale", dati.get("errore") or dati.get("message") or validazione.get("message")),
    ])
    scheda["actions"] = [{"label": "Apri il presidio del deposito", "href": f"/fascicoli/{quote(fid, safe='')}#presidio-fascicolo"}]
    if esito.status_code >= 400 or dati.get("page_state") == "profilo_da_confermare":
        return risposta(dati.get("errore") or "Il profilo del fascicolo richiede conferma nel gestionale.", [scheda])

    sezione = ambito.lower()
    if sezione.startswith("checklist"):
        righe = dati.get("checklist", [])
    elif sezione == "documenti richiesti":
        righe = dati.get("documentSlots", [])
    elif sezione.startswith("blocchi "):
        righe = validazione.get("blockers", [])
    elif sezione.startswith("avvisi "):
        righe = validazione.get("warnings", [])
    else:
        righe = validazione.get("results", [])
    if not righe:
        return risposta("Il gestionale non riporta voci per questa sezione.", [scheda])
    p = int(pagina or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if p > pagine:
        return risposta(f"I risultati sono disponibili in {pagine} pagine.", [scheda])
    start = (p - 1) * _PER_PAGINA
    documenti = {str(doc.id): doc.nome for doc in fascicolo.documenti}
    puo_validare = utente.ha_permesso("fascicoli.scrivi")
    blocchi = [scheda, *(
        _scheda_voce(voce, fid, documenti, puo_validare=puo_validare)
        for voce in righe[start:start + _PER_PAGINA]
    )]
    # Per sfogliare i risultati già registrati non si rilancia la validazione.
    if esegui:
        sezione = "esiti predeposito"
    base = f"Mostra {sezione} del fascicolo {fid}"
    azioni = []
    if p > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{base} pagina {p - 1}"})
    if p < pagine:
        azioni.append({"label": "Pagina successiva", "prompt": f"{base} pagina {p + 1}"})
    if azioni:
        blocchi.append({"type": "actions", "items": azioni})
    return risposta(f"{'Check eseguito. ' if esegui else ''}Pagina {p} di {pagine}.", blocchi)
