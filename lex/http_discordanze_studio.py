"""Lettura e presa visione delle verifiche del Controllo Studio."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|elenca(?:mi)?|leggi) (?:le )?discordanze (?:dello studio|in priorità dello studio)"
    r"(?: pagina ([1-9]\d{0,3}|10000))?", re.I,
)
_CONFERMA = re.compile(r"conferma presa visione discordanze ([a-f0-9]{24})", re.I)
_IDENTITA = ("fascicoloId", "codice", "chiave", "revisione")
_AMBITO = "discordanze_studio"


def discordanze_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    lettura = _LEGGI.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (lettura or conferma):
        return None

    from flask import current_app, g, session
    from web.services.controllo_studio_letture import repository
    from web.services.discordanze_letture_runtime import riepilogo_discordanze
    from web.services.registro_letture_runtime import utente_corrente_id

    def risposta(messaggio, blocchi=()):
        payload = direct_answer_payload(question, messaggio, query_type="discordanze_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Priorità dello studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "clienti.leggi")):
        return risposta("Il profilo attivo non consente di consultare le discordanze dello studio.")
    identita_utente = utente_corrente_id()
    studio = session.get("tenant_slug")

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != identita_utente or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Rileggi le verifiche.")
            voci = proposta["voci"]
            if not all(fascicolo_accessibile(voce["fascicoloId"]) for voce in voci):
                return risposta("La selezione comprende verifiche non più visibili.")
            percorso.unlink()
            quantita = repository().conferma(identita_utente, voci)
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Rileggi le verifiche.")
        except ValueError as exc:
            return risposta(str(exc))
        audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
        if audit:
            audit("controllo_studio.discordanze_lette", "letture", "", dettagli=json.dumps(voci, ensure_ascii=False))
        return risposta(f"Presa visione salvata per {quantita} verifiche.")

    pagina = int(lettura[1] or 1)
    try:
        quadro = riepilogo_discordanze(pagina)
    except RuntimeError:
        return risposta("Il riepilogo delle discordanze non è disponibile per lo studio attivo.")
    visibili = [voce for voce in quadro["voci"] if fascicolo_accessibile(voce["fascicoloId"])]
    blocchi = []
    azioni = [{"label": "Apri Priorità dello studio", "href": "/workspace-intelligente"}]
    for voce in visibili:
        campi = [
            ("Fascicolo", voce.get("fascicolo")), ("R.G.", voce.get("rg")),
            ("Valore in anagrafica", voce.get("valoreAnagrafica")),
            ("Valori letti negli atti", ", ".join(voce.get("valoriAtto") or [])), ("Nota", voce.get("nota")),
            ("Presa visione", "Registrata" if voce.get("giaLetta") else "Da registrare"),
        ]
        id_fascicolo = re.escape(quote(str(voce["fascicoloId"]), safe=""))
        percorso_documento = rf"/fascicoli/{id_fascicolo}/documenti/[^/\\]+/visualizza"
        fonti = [{"label": fonte.get("label") or "Apri il documento", "href": fonte["href"]}
                 for fonte in voce.get("fonti", ())
                 if re.fullmatch(percorso_documento, fonte.get("href", ""))]
        blocchi.append({
            "type": "client_card", "title": voce["titolo"],
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
            "actions": fonti,
        })
    selezionate = [{chiave: voce[chiave] for chiave in _IDENTITA} for voce in visibili if not voce.get("giaLetta")]
    if selezionate:
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"utente": identita_utente, "studio": studio, "creato": time.time(),
                                       "voci": selezionate})
        azioni.append({"label": "Conferma la presa visione di questa pagina", "kind": "mutation",
                       "requires_confirmation": True, "prompt": f"Conferma presa visione discordanze {nonce}"})
    if quadro.get("altre") and pagina < 10000:
        azioni.append({"label": "Pagina successiva", "prompt": f"Mostra le discordanze dello studio pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "title": "Verifiche dello studio", "items": azioni})
    return risposta(f"Pagina {pagina}. Verifiche visibili: {len(visibili)}.", blocchi)
