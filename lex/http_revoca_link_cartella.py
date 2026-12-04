"""Revoca confermata di un link temporaneo identificato nella cartella cliente."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "revoca_link_cartella"
_RICHIESTA = re.compile(
    r"revoca (?:il )?link temporaneo id ([a-z0-9_-]{1,100}) (?:della|per la) cartella cliente id "
    r"([a-z0-9_-]{1,100})[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma revoca link cartella ([a-f0-9]{24})[.!?]?", re.I)


def revoca_link_cartella_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.react_condivisioni_bridge import _link_payload

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Cartelle condivise IUSENTRA", "renderer_blocks": blocchi}
        return payload

    try:
        utente = g.get("utente_corrente")
        if not utente:
            return risposta("Accedi allo studio per gestire i link temporanei.")
        contesto = [str(utente.id), session.get("tenant_slug")]
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            cid, ident = dati["cliente"], dati["link"]["id"]
        else:
            ident, cid = proposta.groups()
        if not cliente_visibile(cid):
            return risposta("La cartella non è accessibile nello studio attivo.")
        runtime = current_app.extensions["core_runtime"]
        registro = runtime["get_condivisioni"]()

        def stato():
            esito = current_app.make_response(current_app.view_functions["api_condivisioni_cliente"](cid))
            dati_ui = esito.get_json() or {}
            if esito.status_code != 200 or not dati_ui.get("permissions", {}).get("canManage"):
                return None, None
            record = next((riga for riga in registro.link_attivi_per_cliente(cid) if riga.id == ident), None)
            return dati_ui["client"]["name"], _link_payload(record) if record is not None else None

        if conferma:
            lock = percorso_conferma("collaboratori_fascicolo", f"cartella-cliente-{cid}")
            with FileLock(str(lock)):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                cliente, link = stato()
                if not cliente or link != dati["link"] or cliente != dati["titolo"]:
                    return risposta("Il link o la cartella è cambiato oppure non è più accessibile.")
                if not registro.revoca_link_temporaneo(ident):
                    return risposta("Il link non è più disponibile.")
                percorso.unlink(missing_ok=True)
                runtime["audit"]("condivisione.link.revoca", "cliente", cid, dettagli=f"Link ID {ident}")
            return risposta("Link temporaneo revocato.", azioni=[
                {"label": "Apri Cartelle condivise", "href": "/cartelle-condivise"},
            ])

        cliente, link = stato()
        if not cliente or not link:
            return risposta("Non risulta un link attivo con questo ID che il profilo possa gestire.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "cliente": cid, "titolo": cliente, "link": link,
        })
        return risposta("Verifica i dati prima di confermare la revoca del link temporaneo.", [
            _scheda(cliente, [
                ("ID cartella", cid), ("ID link", ident), ("Ruolo", link["roleLabel"]),
                ("Scadenza", link["expiresLabel"]), ("Descrizione", link["description"]),
            ]),
        ], [{
            "label": "Conferma revoca link", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma revoca link cartella {nonce}",
        }])
    except Exception:
        current_app.logger.exception("Revoca Lex del link temporaneo non riuscita")
        return risposta("Operazione interrotta. Verifica lo stato del link prima di riprovare.")
