"""Registrazione confermata di una firma del cliente già apposta in studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "firma_conferimento_studio"
_RICHIESTA = re.compile(
    r"(?:registra|annota)(?: in chat)? la firma gi[àa] apposta (?:sul|del) conferimento id ([a-z0-9_-]{1,100})[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma firma già apposta ([a-f0-9]{24})[.!?]?", re.I)


def firma_conferimento_studio_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import g, session
    from pct.preventivi_sql_writer import PreventiviConflict
    from pct.sync import FileLock
    from web.blueprints.preventivi import esegui_firma_conferimento_studio
    from web.helpers import get_clienti, get_preventivi_readonly
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="firma_conferimento_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Conferimenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fatturazione.leggi", "fatturazione.scrivi")):
        return risposta("Il profilo attivo non consente di registrare la firma in studio.")
    contesto = [str(utente.id), session.get("tenant_slug")]

    def visibile(voce):
        return voce and voce.id_cliente and cliente_visibile(voce.id_cliente) and (
            not voce.id_fascicolo or (utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(voce.id_fascicolo))
        )

    def carica(id_conferimento):
        gestore = get_preventivi_readonly()
        voce = gestore.get_conferimento(id_conferimento)
        if not visibile(voce):
            return None, None
        if voce.id_preventivo:
            preventivo = gestore.get_preventivo(voce.id_preventivo)
            if not visibile(preventivo) or preventivo.id_cliente != voce.id_cliente:
                return None, None
        return voce, get_clienti().get(voce.id_cliente)

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return risposta("La conferma non è più disponibile. Verifica lo stato del conferimento.")
        if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
            return risposta("La conferma non è più valida. Verifica lo stato del conferimento.")
        with FileLock(str(percorso.with_name("conferimento-" + dati["id"]))):
            voce, cliente = carica(dati["id"])
            if not cliente:
                return risposta("Il conferimento non è accessibile.")
            if voce.firma_cliente_eseguita:
                return risposta("La firma del cliente risulta già registrata.")
            if voce.revisione != dati["revisione"] or cliente.nome_completo != dati["cliente"]:
                return risposta("I dati sono cambiati. Riapri la proposta.")
            try:
                esito = esegui_firma_conferimento_studio(voce.id, revisione_attesa=dati["revisione"])
            except PreventiviConflict as exc:
                return risposta(str(exc))
            if esito is None:
                return risposta("Il conferimento non è più disponibile.")
            messaggi, destinazione = esito
            return risposta(" ".join(testo for testo, _ in messaggi), [{
                "type": "actions", "items": [{"label": "Apri l’esito nel gestionale", "href": destinazione}],
            }])

    voce, cliente = carica(proposta[1])
    if not cliente:
        return risposta("Il conferimento non è accessibile.")
    if voce.firma_cliente_eseguita:
        return risposta("La firma del cliente risulta già registrata.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce.id,
        "revisione": voce.revisione, "cliente": cliente.nome_completo,
    })
    return risposta(
        "Conferma solo se il cliente ha già firmato in studio. La registrazione può aprire il fascicolo quando previsto.",
        [{
            "type": "client_card", "title": f"Conferimento {voce.numero or voce.id}",
            "fields": [{"label": "Cliente", "value": cliente.nome_completo}, {"label": "Oggetto", "value": voce.oggetto}],
        }, {
            "type": "actions", "items": [{
                "label": "Conferma firma già apposta", "prompt": f"Conferma firma già apposta {nonce}",
            }],
        }],
    )
