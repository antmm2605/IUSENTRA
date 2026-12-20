"""Consultazione delle aree e delle revisioni guidate del catalogo IUSENTRA."""

import re
from urllib.parse import quote

from .formatting.ui_payloads import direct_answer_payload


_RICHIESTA = re.compile(
    r"(?:elenca|mostra(?:mi)?) (?:le )?(?:aree di revisione guidata|revisioni guidate)"
    r"(?: dell['’]area (?:ID )?([a-z0-9_-]+))?[.!?]?",
    re.I,
)


def revisioni_guidate_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip())
    if not match:
        return None

    from flask import make_response
    from .legal_skills.exceptions import LegalSkillsError
    from web.blueprints.api_v1_legal_skills import list_packs, list_skills

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="revisioni_guidate")

    area = match[1]
    try:
        # Usa gli stessi controlli di accesso e la stessa fonte della pagina.
        backend = make_response(list_skills(area) if area else list_packs())
    except LegalSkillsError:
        return risposta("L’area di revisione guidata indicata non è disponibile.")
    dati = backend.get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "Le revisioni guidate non sono disponibili per il profilo attivo.")

    base = "/legal-skills"
    voci = dati["skills"] if area else dati["packs"]
    blocchi = []
    for voce in voci:
        codice = voce["skill_id" if area else "pack_id"]
        scheda = {
            "type": "client_card",
            "title": voce["name"],
            "subtitle": voce.get("description", ""),
            "fields": [{"label": "ID revisione" if area else "ID area", "value": codice}],
        }
        if not area:
            scheda["url"] = f"{base}/packs/{quote(codice, safe='')}/skills"
            scheda["actions"] = [{
                "label": "Mostra le revisioni",
                "prompt": f"Mostra le revisioni guidate dell’area ID {codice}",
            }]
        blocchi.append(scheda)
    blocchi.append({"type": "actions", "title": "Procedure guidate", "items": [
        {"label": "Apri il catalogo", "href": base},
    ]})
    payload = risposta(f"Revisioni guidate nell’area {area}: {len(voci)}." if area else f"Aree di revisione guidata: {len(voci)}.")
    payload["lex_unified_chat"] = {"engine": "Procedure guidate IUSENTRA", "renderer_blocks": blocchi}
    return payload


_PERCORSI = re.compile(
    r"(?:elenca|mostra(?:mi)?) (?:(?:i )?percorsi guidati(?: per procedimento)?|"
    r"(?:il )?percorso guidato ID ([a-z0-9_-]+)(?: del fascicolo ID ([a-z0-9_-]+))?)[.!?]?",
    re.I,
)


def percorsi_guidati_http_payload(question: str) -> dict | None:
    match = _PERCORSI.fullmatch(question.strip())
    if not match:
        return None

    from urllib.parse import urlencode

    from flask import g, make_response
    from web.blueprints.api_v1_prompt_pathways import get_percorso, list_percorsi

    from .legal_skills.exceptions import LegalSkillsError

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="percorsi_guidati")

    codice, fascicolo = match.groups()
    try:
        backend = make_response(get_percorso(codice, fascicolo_id=fascicolo or "") if codice else list_percorsi())
    except LegalSkillsError:
        return risposta("Il percorso guidato indicato non è disponibile.")
    dati = backend.get_json(silent=True) or {}
    if not dati.get("ok"):
        return risposta(dati.get("message") or "I percorsi guidati non sono disponibili per il profilo attivo.")

    base = "/legal-skills"
    blocchi = []
    if codice:
        percorso = dati["percorso"]
        intestazione = percorso["nome"]
        utente = g.get("utente_corrente")
        puo_aggiornare = bool(fascicolo and utente and utente.ha_permesso("legal_skills.esegui"))
        if prossimo := percorso.get("prossimo_passo"):
            nome = next((passo["nome"] for passo in percorso["passi"] if passo["passo_id"] == prossimo), "")
            if nome:
                intestazione += f" · Prossimo passo: {nome}"
        for passo in percorso["passi"]:
            campi = [{"label": "ID passo", "value": passo["passo_id"]}]
            for label, valore in (
                ("Termini", "\n".join(passo.get("termini") or [])),
                ("Riferimenti", "\n".join(passo.get("riferimenti") or [])),
                ("Richiesta Lex", passo.get("prompt_titolo")),
            ):
                if valore:
                    campi.append({"label": label, "value": valore})
            if fascicolo:
                stato = "Completato" if passo.get("completato") else "Da completare"
                campi.append({"label": "Stato", "value": stato})
                if passo.get("completato_il"):
                    campi.append({"label": "Completato il", "value": passo["completato_il"]})
            azioni = [{"label": voce["titolo"], "href": voce["url"]} for voce in passo.get("templates", [])]
            if passo.get("prompt_titolo") and (prompt_id := passo.get("prompt_ref")):
                contesto = f" del fascicolo ID {fascicolo}" if fascicolo else ""
                azioni.append({
                    "label": "Mostra la richiesta del passo",
                    "prompt": f"Mostra la richiesta pronta ID {prompt_id}{contesto}",
                })
            if puo_aggiornare:
                riferimento = f"passo ID {passo['passo_id']} del percorso ID {codice} del fascicolo ID {fascicolo}"
                riapri = passo.get("completato")
                azioni.append({
                    "label": "Riapri il passo" if riapri else "Segna come completato",
                    "prompt": f"Riapri il {riferimento}" if riapri else f"Segna come completato il {riferimento}",
                })
            blocchi.append({
                "type": "client_card", "title": passo["nome"], "subtitle": passo["descrizione"], "fields": campi,
                "actions": azioni,
            })
        parametri = {"percorso": codice}
        if fascicolo:
            parametri["fascicolo"] = fascicolo
        base += "?" + urlencode(parametri)
    else:
        intestazione = f"Percorsi guidati per procedimento: {dati['totale']}"
        for percorso in dati["percorsi"]:
            identita = percorso["percorso_id"]
            blocchi.append({
                "type": "client_card", "title": percorso["nome"], "subtitle": percorso["descrizione"],
                "fields": [{"label": "Passi", "value": str(percorso["numero_passi"])}],
                "actions": [{"label": "Mostra i passi", "prompt": f"Mostra il percorso guidato ID {identita}"}],
            })
    blocchi.append({"type": "actions", "title": "Procedure guidate", "items": [
        {"label": "Apri in IUSENTRA", "href": base},
    ]})
    payload = risposta(f"{intestazione}.")
    payload["lex_unified_chat"] = {"engine": "Procedure guidate IUSENTRA", "renderer_blocks": blocchi}
    return payload


_STATO_PASSO = re.compile(
    r"(?:segna come completato il|riapri il) passo ID ([a-z0-9_-]+) del percorso ID ([a-z0-9_-]+)"
    r" del fascicolo ID ([a-z0-9_-]+)[.!?]?",
    re.I,
)
_CONFERMA_PASSO = re.compile(r"conferma avanzamento percorso ([a-f0-9]{24})", re.I)


def stato_passo_guidato_http_payload(question: str) -> dict | None:
    testo = question.strip()
    richiesta = _STATO_PASSO.fullmatch(testo)
    conferma = _CONFERMA_PASSO.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    import json
    import secrets
    import time

    from flask import g, make_response, session
    from web.blueprints.api_v1_prompt_pathways import get_percorso, segna_passo

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .legal_skills.exceptions import LegalSkillsError

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="stato_passo_guidato")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Procedure guidate IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("legal_skills.esegui", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di aggiornare l’avanzamento dei percorsi.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    ambito = "passo_guidato"
    try:
        if conferma:
            file = percorso_conferma(ambito, conferma[1].casefold())
            try:
                proposta = json.loads(file.read_text(encoding="utf-8"))
                if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                    return risposta("La conferma non è più valida. Riapri la proposta.")
                file.unlink()
            except FileNotFoundError:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            dati = make_response(segna_passo(proposta["percorso"], proposta["passo"], payload={
                "fascicolo": proposta["fascicolo"], "completato": proposta["completato"],
            })).get_json(silent=True) or {}
            if not dati.get("ok"):
                return risposta(dati.get("message") or "L’avanzamento non è stato salvato.")
            return risposta("Passo completato." if proposta["completato"] else "Passo riaperto.", [{
                "type": "actions", "title": "Avanzamento percorso", "items": [{
                    "label": "Mostra il percorso aggiornato",
                    "prompt": f"Mostra il percorso guidato ID {proposta['percorso']} del fascicolo ID {proposta['fascicolo']}",
                }],
            }])

        passo_id, codice, fascicolo = richiesta.groups()
        dati = make_response(get_percorso(codice, fascicolo_id=fascicolo)).get_json(silent=True) or {}
        if not dati.get("ok"):
            return risposta(dati.get("message") or "Il percorso guidato non è disponibile.")
    except LegalSkillsError as exc:
        return risposta(str(exc))
    percorso = dati["percorso"]
    passo = next((voce for voce in percorso["passi"] if voce["passo_id"] == passo_id), None)
    if passo is None:
        return risposta("Passo del percorso non trovato.")
    completato = testo.casefold().startswith("segna ")
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "contesto": contesto, "creato": time.time(), "percorso": codice, "passo": passo_id,
        "fascicolo": fascicolo, "completato": completato,
    })
    return risposta(f"Confermi se vuole {'completare' if completato else 'riaprire'} «{passo['nome']}» nel fascicolo {fascicolo}.", [{
        "type": "actions", "title": percorso["nome"], "items": [{
            "label": "Conferma aggiornamento", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma avanzamento percorso {nonce}",
        }],
    }])
