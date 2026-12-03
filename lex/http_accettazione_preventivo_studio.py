"""Registrazione confermata di un’accettazione già espressa in studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "accettazione_preventivo_studio"
_RICHIESTA = re.compile(
    r"(?:registra|annota)(?: in chat)? l[’']accettazione(?: in studio)? del preventivo id ([a-z0-9_-]{1,100})[.!?]?", re.I | re.ASCII,
)
_CONFERMA = re.compile(r"conferma accettazione in studio ([a-f0-9]{24})[.!?]?", re.I)


def accettazione_preventivo_studio_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import g, session
    from pct.formatting import format_euro_it
    from pct.preventivi_sql_writer import PreventiviConflict
    from pct.sync import FileLock
    from web.blueprints.preventivi import esegui_accettazione_studio
    from web.helpers import get_clienti, get_preventivi_readonly
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="accettazione_preventivo_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preventivi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fatturazione.leggi", "fatturazione.scrivi")):
        return risposta("Il profilo attivo non consente di registrare l’accettazione in studio.")
    contesto = [str(utente.id), session.get("tenant_slug")]

    def visibile(voce):
        return voce and voce.id_cliente and cliente_visibile(voce.id_cliente) and (
            not voce.id_fascicolo or (utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(voce.id_fascicolo))
        )

    def carica(id_preventivo):
        gestore = get_preventivi_readonly()
        voce = gestore.get_preventivo(id_preventivo)
        if not visibile(voce):
            return None, None
        return voce, get_clienti().get(voce.id_cliente)

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return risposta("La conferma non è più disponibile. Verifica lo stato del preventivo.")
        if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
            return risposta("La conferma non è più valida. Verifica lo stato del preventivo.")
        seriale = percorso_conferma("salvataggio_conferimento", "preventivo-" + dati["id"])
        seriale.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with FileLock(str(seriale)):
            voce, cliente = carica(dati["id"])
            if not cliente:
                return risposta("Il preventivo non è accessibile.")
            if voce.stato.value in {"ACCETTATO", "CONVERTITO"}:
                return risposta("Il preventivo risulta già accettato.")
            if voce.revisione != dati["revisione"] or cliente.nome_completo != dati["cliente"]:
                return risposta("I dati sono cambiati. Riapri la proposta.")
            try:
                esito = esegui_accettazione_studio(voce.id, revisione_attesa=dati["revisione"])
            except PreventiviConflict as exc:
                return risposta(str(exc))
            if esito is None:
                return risposta("Il preventivo non è più disponibile.")
            from web.blueprints.api_v1_react import _audit_event

            _audit_event("preventivi.workflow.accetta-studio", "preventivo", voce.id, "Azione confermata in Lex.")
            messaggi, destinazione = esito
            items = [{"label": "Apri l’esito nel gestionale", "href": destinazione}]
            collegamento = re.fullmatch(r"/preventivi/conferimento/([A-Za-z0-9_-]{1,100})", destinazione)
            if collegamento:
                incarico = get_preventivi_readonly().get_conferimento(collegamento[1])
                if (visibile(incarico) and incarico.id_preventivo == voce.id and incarico.id_cliente == voce.id_cliente
                        and not incarico.firma_cliente_eseguita):
                    items.append({
                        "label": "Registra una firma già apposta",
                        "prompt": f"Registra in chat la firma già apposta sul conferimento id {incarico.id}",
                    })
            return risposta(" ".join(testo for testo, _ in messaggi), [{
                "type": "actions", "title": "Accettazione in studio", "items": items,
            }])

    voce, cliente = carica(proposta[1])
    if not cliente:
        return risposta("Il preventivo non è accessibile.")
    if voce.stato.value in {"ACCETTATO", "CONVERTITO"}:
        return risposta("Il preventivo risulta già accettato.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce.id,
        "revisione": voce.revisione, "cliente": cliente.nome_completo,
    })
    return risposta(
        "Conferma solo se il cliente ha già accettato in studio. Il gestionale può predisporre il conferimento.",
        [{
            "type": "client_card", "title": f"Preventivo {voce.numero or voce.id}",
            "fields": [
                {"label": "Cliente", "value": cliente.nome_completo},
                {"label": "Oggetto", "value": voce.oggetto},
                {"label": "Totale preventivo", "value": format_euro_it(voce.totale)},
                {"label": "Stato attuale", "value": voce.stato.value},
            ],
        }, {
            "type": "actions", "items": [{
                "label": "Conferma accettazione in studio", "prompt": f"Conferma accettazione in studio {nonce}",
            }],
        }],
    )
