"""Collegamento confermato delle richieste di contatto del Sito Studio."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "collegamento_contatto_sito"
_RICHIESTA = re.compile(
    r"(?:collega (?:la )?richiesta(?: di contatto)?|crea (?:un )?cliente potenziale da(?:lla)? richiesta(?: di contatto)?) "
    r"(?:del|dal) sito(?: dello studio| studio)? id ([1-9][0-9]{0,17})(?: al cliente id ([a-z0-9_-]{1,100}))?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma collegamento contatto sito ([a-f0-9]{24})[.!?]?", re.I)


def collega_contatto_sito_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g
    from werkzeug.exceptions import Forbidden
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
    from web.services.react_sito_studio_bridge import contact_submission_revision, link_react_sito_contatto
    from web.services.studio_site_runtime import find_site_for_current_tenant, studio_site_repository

    def risposta(testo, scheda=None, azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = [scheda] if scheda else []
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Sito Studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    try:
        sito = find_site_for_current_tenant()
        if not sito:
            return risposta("Lo studio attivo non ha ancora un sito configurato.")
        site_id = int(sito["id"])
        utente = g.utente_corrente
        contesto = [str(utente.id), site_id]
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile. Consulta la richiesta.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            contatto_id, cliente_id = dati["id"], dati["cliente_id"]
        else:
            contatto_id, cliente_id = int(proposta[1]), proposta[2]
            collega = proposta[0].casefold().startswith("collega")
            if collega != bool(cliente_id):
                return risposta("Per collegare un cliente esistente indica «al cliente ID» seguito dal suo identificativo.")

        cliente = None
        if cliente_id:
            if cliente_visibile(cliente_id):
                cliente = get_clienti().get(cliente_id)
            if cliente is None:
                return risposta("Il cliente indicato non è accessibile nello studio attivo.")
        elif not utente.ha_permesso("clienti.scrivi"):
            return risposta("Il profilo attivo non consente di creare clienti.")

        if conferma:
            if cliente and cliente.nome_completo != dati.get("nome_cliente"):
                return risposta("I dati del cliente sono cambiati. Riapri la proposta.")
            argomenti = {"cliente_id": cliente_id} if cliente_id else {"mode": "create_lead"}
            esito = link_react_sito_contatto(
                str(contatto_id), argomenti, get_clienti=loader_clienti_visibili(get_clienti),
                expected_revision=dati["revisione"],
            )
            if not esito["ok"]:
                return risposta(esito["message"])
            percorso.unlink(missing_ok=True)
            azioni = [{"label": "Apri richieste dal sito", "href": "/sito-studio/contatti"}]
            collegato = (esito.get("item") or {}).get("leadClienteId") or ""
            if collegato and re.fullmatch(r"[a-zA-Z0-9_-]+", collegato) and cliente_visibile(collegato):
                azioni.append({"label": "Apri anagrafica cliente", "href": f"/clienti/{collegato}"})
            return risposta(esito["message"], azioni=azioni)

        voce = studio_site_repository().get_contact_submission(site_id, contatto_id)
        if voce is None:
            return risposta("La richiesta non è disponibile nel sito dello studio attivo.")
        if voce.get("lead_cliente_id"):
            return risposta("La richiesta risulta già collegata a un cliente.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": contatto_id,
            "cliente_id": cliente_id, "nome_cliente": cliente.nome_completo if cliente else "",
            "revisione": contact_submission_revision(voce),
        })
        scheda = _scheda(f"Richiesta ID {contatto_id}", [
            ("Richiedente", voce.get("full_name")), ("Oggetto", voce.get("subject")),
            ("Email", voce.get("email")), ("Telefono", voce.get("phone")),
            ("Cliente da collegare", cliente.nome_completo if cliente else None), ("ID cliente", cliente_id),
        ])
        return risposta(
            "Conferma il collegamento al cliente indicato." if cliente else "Conferma la creazione del cliente potenziale e il collegamento alla richiesta.",
            scheda, [{"label": "Conferma operazione", "prompt": f"Conferma collegamento contatto sito {nonce}"}],
        )
    except Forbidden:
        return risposta("Il profilo attivo non consente di gestire le richieste del Sito Studio.")
    except Exception:
        current_app.logger.exception("Collegamento Lex del contatto Sito Studio non riuscito")
        return risposta("Operazione interrotta. Consulta la richiesta prima di riprovare.")
