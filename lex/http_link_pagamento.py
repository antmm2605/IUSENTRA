"""Lettura dei collegamenti di pagamento registrati nello studio."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"(?P<verbo>mostra(?:mi)?|elenca(?:mi)?|consulta|quali sono|esporta|scarica(?:mi)?)\s+(?:(?:il|i)\s+)?"
    r"(?:link|collegament[oi]) di pagamento"
    r"(?:\s+(?P<stato>attesi|aperti|pagati|falliti|scaduti|annullati)|\s+id\s+(?P<id>[a-z0-9_-]{1,80}))?"
    r"(?:\s+(?:del|per il) cliente\s+(?P<cliente>.+?))?(?:\s+pagina (?P<pagina>[1-9]\d{0,4}))?(?:\s+in csv)?",
    re.I,
)
_FALLITO = re.compile(
    r"(?:segna|registra)\s+(?:il\s+)?(?:link|collegamento) di pagamento\s+id\s+"
    r"(?P<id>[a-z0-9_-]{1,80})(?:\s+(?:del|per il) cliente\s+(?P<cliente>.+?))?\s+come fallito",
    re.I,
)
_CONFERMA_FALLITO = re.compile(r"conferma collegamento di pagamento fallito ([a-f0-9]{24})", re.I)
_AMBITO_FALLITO = "stato_collegamento_pagamento"
_STATI = {
    "attesi": ("ATTESO", "link_attesi"), "aperti": ("ATTESO", "link_attesi"),
    "pagati": ("PAGATO", "link_pagati"), "falliti": ("FALLITO", "link_falliti"),
    "scaduti": ("SCADUTO", "link_scaduti"), "annullati": ("ANNULLATO", "link_annullati"),
}
_PER_PAGINA = 8


def link_pagamento_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?").rstrip()
    fallito = _FALLITO.fullmatch(domanda)
    conferma = _CONFERMA_FALLITO.fullmatch(domanda)
    richiesta = fallito or _RICHIESTA.fullmatch(domanda)
    if not (richiesta or conferma):
        return None

    from flask import current_app, g, request, session
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_fatturazione, get_pagamenti, get_utenti
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_fatturazione_bridge import documenti_archivio_visibili
    from web.services.react_incassi_pagamenti_bridge import _payment_record, update_react_pagamento_status

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="link_pagamento")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Incassi e pagamenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare i collegamenti di pagamento.")
    if (fallito or conferma) and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare i collegamenti di pagamento.")
    scaduta = "La conferma non è più valida. Riapri la proposta."
    contesto = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        percorso = percorso_conferma(_AMBITO_FALLITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return risposta(scaduta)
        if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
            return risposta(scaduta)
        id_richiesto = proposta["id"].casefold()
        stato = ""
    else:
        stato, riepilogo = _STATI.get((richiesta.groupdict().get("stato") or "").casefold(), ("", "link_totali"))
        id_richiesto = (richiesta["id"] or "").casefold()
    try:
        clienti_ammessi = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        clienti = {cliente.id: cliente for cliente in clienti_ammessi}
        id_cliente = ""
        if richiesta and richiesta["cliente"]:
            riferimento = normalize_text(richiesta["cliente"].strip(' “„”«»"'))
            candidati = clienti_per_riferimento(clienti_ammessi, riferimento)
            if len(candidati) != 1:
                return risposta("Indica un solo cliente visibile, usando il nome completo, il codice fiscale o l’ID.")
            id_cliente = candidati[0].id
        carica_fascicolo = get_fascicoli().get if utente.ha_permesso("fascicoli.leggi") else None
        documenti, _ = documenti_archivio_visibili(
            get_fatturazione().tutte(), {}, clienti=clienti, carica_fascicolo=carica_fascicolo,
        )
        fatture = {documento.id: documento for documento in documenti}
        righe = []
        for link in get_pagamenti().tutti_link():
            if (id_richiesto and link.id.casefold() != id_richiesto) or (stato and link.stato != stato):
                continue
            if not link.id_cliente or link.id_cliente not in clienti or (id_cliente and link.id_cliente != id_cliente):
                continue
            fattura = fatture.get(link.id_parcella)
            if link.id_parcella and (not fattura or fattura.id_cliente != link.id_cliente):
                continue
            riga = _payment_record(link, fatture, clienti)
            if fallito or conferma:
                riga["identita"] = [link.revisione(), riga["invoiceRevision"], riga["customerName"]]
            righe.append(riga)
    except Exception:
        current_app.logger.exception("Lettura dei collegamenti di pagamento da Lex non riuscita")
        return risposta("L’archivio dei collegamenti di pagamento non è disponibile.")

    if not righe:
        return risposta("Non risultano collegamenti di pagamento visibili con questi filtri.")
    if conferma:
        if len(righe) != 1 or righe[0]["identita"] != proposta["identita"]:
            return risposta("Il collegamento è cambiato. Verifica lo stato aggiornato e riapri la proposta.")
        try:
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        esito, codice = update_react_pagamento_status(
            get_pagamenti=get_pagamenti, get_fatturazione=get_fatturazione, get_fascicoli=get_fascicoli,
            get_utenti=get_utenti, current_user=utente, payment_id=proposta["id"],
            payload={"stato": "FALLITO", "expected_state": "ATTESO"}, ip_address=request.remote_addr or "",
            expected_link_revision=proposta["identita"][0],
        )
        return risposta("Collegamento di pagamento segnato come fallito." if codice == 200 and esito["ok"] else esito["message"])
    if fallito:
        if len(righe) != 1:
            return risposta("Il riferimento corrisponde a più collegamenti. Verifica l’ID esatto nel registro.")
        riga = righe[0]
        if riga["state"] != "ATTESO":
            return risposta(f"Il collegamento risulta {riga['stateLabel'].lower()}. Si può segnare come fallito un link atteso.")
        query = urlencode({"id_pagamento": riga["id"], "lex_esito": "FALLITO", "stato_atteso": riga["state"]})
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_FALLITO, nonce, {
            "id": riga["id"], "contesto": contesto, "creato": time.time(), "identita": riga["identita"],
        })
        return risposta("Verifica il collegamento prima di segnarlo come fallito.", [
            {"type": "client_card", "title": f"Link di pagamento · {riga['invoiceNumber'] or riga['id']}", "fields": [
                {"label": "Cliente", "value": riga["customerName"]},
                {"label": "Importo", "value": riga["amountDisplay"]},
                {"label": "Stato attuale", "value": riga["stateLabel"]},
            ]},
            {"type": "actions", "title": "Collegamenti di pagamento", "items": [{
                "label": "Conferma collegamento fallito", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma collegamento di pagamento fallito {nonce}",
            }, {
                "label": "Apri il riscontro del pagamento", "href": "/incassi-pagamenti?" + query + "#pagamento-selezionato",
            }]},
        ])
    if richiesta["verbo"].casefold().startswith(("esporta", "scarica")):
        query = {"riepilogo": riepilogo}
        if id_cliente:
            query["id_cliente"] = id_cliente
        if id_richiesto:
            query["id_pagamento"] = righe[0]["id"]
        return risposta(f"Collegamenti di pagamento nel CSV {len(righe)}.", [{
            "type": "actions", "title": "Incassi e pagamenti", "items": [{
                "label": "Scarica il CSV dei collegamenti", "href": "/api/v1/ui/incassi-pagamenti/esporta?" + urlencode(query),
            }],
        }])
    pagina = int(richiesta["pagina"] or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"I collegamenti visibili sono disponibili in {pagine} pagine.")
    offset = (pagina - 1) * _PER_PAGINA
    blocchi = []
    collegamenti = [{"label": "Apri Incassi e pagamenti", "href": "/incassi-pagamenti?" + urlencode({"riepilogo": riepilogo})}]
    for riga in righe[offset:offset + _PER_PAGINA]:
        valori = (
            ("Cliente", riga["customerName"]), ("Stato registrato", riga["stateLabel"]),
            ("Importo", riga["amountDisplay"]), ("Creato", riga["createdAt"]),
            ("Scadenza", riga["dueAt"]), ("Pagamento", riga["paidAt"]),
            ("Canale", riga["providerLabel"]), ("ID collegamento", riga["id"]),
        )
        blocchi.append({
            "type": "client_card", "title": f"Link di pagamento · {riga['invoiceNumber'] or riga['id']}",
            "fields": [{"label": campo, "value": valore} for campo, valore in valori if valore],
        })
        collegamenti.append({
            "label": f"Apri il riscontro · {riga['invoiceNumber'] or riga['id']}",
            "href": "/incassi-pagamenti?" + urlencode({"id_pagamento": riga["id"]}) + "#pagamento-selezionato",
        })
    blocchi.append({"type": "actions", "title": "Collegamenti di pagamento", "items": collegamenti})
    testo = f"Collegamenti visibili {len(righe)}. Pagina {pagina} di {pagine}."
    if pagina < pagine:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, blocchi)
