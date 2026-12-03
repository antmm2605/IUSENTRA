"""Aggiornamento confermato del legale rappresentante nell'anagrafica cliente."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "rappresentante_cliente"
_RICHIESTA = re.compile(
    r'(?:imposta|aggiorna|modifica) (?:il )?(?:legale rappresentante|rappresentante legale)'
    r' del cliente (?P<cliente>[^\r\n]{1,250}?) (?:a|in) '
    r'(?:"([^"\r\n]{1,180})"|“([^”\r\n]{1,180})”|«([^»\r\n]{1,180})»)'
    r'(?: con (?:codice fiscale|cf) (?P<cf>[a-z0-9]{1,40}))?', re.I,
)
_CONFERMA = re.compile(r"conferma aggiornamento rappresentante ([a-f0-9]{24})", re.I)


def rappresentante_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from pct.clienti import TipoCliente
    from pct.condivisione import RuoloCondivisione
    from pct.identificativi_fiscali import controllo_codice_fiscale
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo_risposta: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, testo_risposta, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Anagrafica IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per aggiornare l’anagrafica.")
    runtime = current_app.extensions.get("core_runtime") or {}
    accessibile = runtime.get("cliente_accessibile")
    tenant = session.get("tenant_slug")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != tenant
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
        gestore = get_clienti()
        if conferma:
            cliente = gestore.get(proposta["cliente"])
        else:
            riferimento = richiesta["cliente"].strip()
            id_esplicito = re.fullmatch(r"id\s+([a-z0-9_-]{1,80})", riferimento, re.I)
            if id_esplicito and (esatto := gestore.get(id_esplicito[1])):
                candidati = [esatto]
            else:
                visibili = loader_clienti_visibili(lambda: gestore)().tutti(stato=None)
                if id_esplicito:
                    candidati = [voce for voce in visibili if voce.id.casefold() == id_esplicito[1].casefold()]
                else:
                    candidati = clienti_per_riferimento(visibili, normalize_text(riferimento))
            if len(candidati) > 1:
                return risposta("Più schede cliente corrispondono. Indica l’ID oppure denominazione e partita IVA o codice fiscale.")
            cliente = candidati[0] if candidati else None
        if not cliente or not callable(accessibile) or not accessibile(cliente.id, RuoloCondivisione.SCRITTURA):
            return risposta("La scheda cliente non è accessibile in scrittura.")
        if cliente.tipo != TipoCliente.PERSONA_GIURIDICA:
            return risposta("Il campo legale rappresentante è disponibile per le persone giuridiche.")
        revisione = [cliente.modificato_il, cliente.rappresentante_legale, cliente.cf_rappresentante]
        if conferma:
            if proposta["revisione"] != revisione:
                return risposta("L’anagrafica è cambiata. Riapri la proposta.")
            percorso.unlink()
            gestore.aggiorna(cliente.id, rappresentante_legale=proposta["nome"], cf_rappresentante=proposta["cf"])
            if callable(sync := runtime.get("sync_pubblica")):
                sync("modifica", "clienti", cliente.id)
            return risposta(f"Legale rappresentante aggiornato per «{cliente.nome_completo}».")

        nome = " ".join((richiesta[2] or richiesta[3] or richiesta[4]).split())
        if not nome:
            return risposta("Indica il nome del legale rappresentante.")
        cf = (richiesta["cf"] or "").upper()
        if cf and (len(cf) != 16 or not controllo_codice_fiscale(cf)):
            return risposta("Il codice fiscale del rappresentante non è valido.")
        if not cf and nome.casefold() == cliente.rappresentante_legale.casefold():
            cf = cliente.cf_rappresentante
        if (nome, cf) == (cliente.rappresentante_legale, cliente.cf_rappresentante):
            return risposta("Il rappresentante indicato è già registrato.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": tenant, "creato": time.time(),
            "cliente": cliente.id, "revisione": revisione, "nome": nome, "cf": cf,
        })
        scheda = _scheda(cliente.nome_completo, [
            ("ID cliente", cliente.id), ("Partita IVA", cliente.partita_iva),
            ("Rappresentante registrato", cliente.rappresentante_legale or "Assente"),
            ("Nuovo rappresentante", nome), ("Nuovo codice fiscale", cf or "Assente"),
        ])
        scheda["actions"] = [{
            "label": "Conferma aggiornamento rappresentante", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma aggiornamento rappresentante {nonce}",
        }]
        avviso = " Il precedente codice fiscale verrà rimosso." if not cf and cliente.cf_rappresentante else ""
        return risposta("Verifica i dati prima di aggiornare l’anagrafica." + avviso, scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except ValueError as exc:
        return risposta(str(exc))
