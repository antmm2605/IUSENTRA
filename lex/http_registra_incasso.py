"""Registrazione confermata di un incasso sul registro nativo di Prima nota."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from urllib.parse import urlencode
from uuid import uuid4

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_AMBITO = "registro_incassi"
_RICHIESTA = re.compile(
    r"registra (?:un |l['’])?incasso (?:per )?(?:la )?parcella id (?P<id>[a-z0-9_-]{1,100})"
    r"\s+di\s+(?:€\s*)?(?P<importo>\d{1,12}(?:[.,]\d{1,2})?)\s*(?:euro\s*)?"
    r"(?:del|in data)\s+(?P<data>\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})"
    r"\s+(?:con|tramite)\s+(?P<metodo>banca|cassa|pos|altro|bonifico|contanti)[.!?]?", re.I | re.ASCII,
)
_STORNO = re.compile(
    r"storna (?:il )?movimento id (?P<movimento>[a-z0-9_-]{1,100}) (?:della |per la )?parcella id "
    r"(?P<id>[a-z0-9_-]{1,100}) (?:del|in data) (?P<data>\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})"
    r"\s+motivo\s+(?P<motivo>[^\r\n]{1,2000})", re.I | re.ASCII,
)
_MOVIMENTI = re.compile(
    r"(?:elenca|mostra(?:mi)?|leggi) (?:gli )?incassi della parcella id (?P<id>[a-z0-9_-]{1,100})"
    r"(?: pagina (?P<pagina>[1-9][0-9]{0,5}))?[.!?]?",
    re.I | re.ASCII,
)
_CONFERMA = re.compile(r"conferma (?P<azione>registrazione incasso|storno incasso) (?P<nonce>[a-f0-9]{24})[.!?]?", re.I)


def registra_incasso_http_payload(question: str) -> dict | None:
    conferma = _CONFERMA.fullmatch(question.strip())
    richiesta = _RICHIESTA.fullmatch(question.strip())
    storno = _STORNO.fullmatch(question.strip())
    movimenti = _MOVIMENTI.fullmatch(question.strip())
    if not (richiesta or conferma or storno or movimenti):
        return None

    from decimal import Decimal
    from flask import g
    from pct.formatting import format_date_it, format_euro_it
    from pct.parcella_incassi_repository import ParcellaIncassoCommandConflict, ParcellaIncassoConflict
    from web.helpers import get_fatturazione
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.fascicolo_bonifico_ricevuto import _data_iso
    from web.services.invoice_receipts_runtime import (
        RECEIPT_METHOD_LABELS, current_invoice_receipts, receipt_command_scope,
    )

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="registrazione_incasso")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    permessi = ("fatturazione.leggi",) if movimenti else ("fatturazione.leggi", "fatturazione.scrivi")
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente l’operazione richiesta sugli incassi.")

    try:
        if conferma:
            nonce = conferma["nonce"].casefold()
            try:
                proposta = json.loads(percorso_conferma(_AMBITO, nonce).read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile. Verifica prima il registro degli incassi.")
            if time.time() - proposta["creato"] > TTL:
                return risposta("La conferma è scaduta. Verifica prima il registro degli incassi.")
            azione = proposta.get("azione", "registrazione incasso")
            if azione != conferma["azione"].casefold():
                return risposta("La conferma non corrisponde all’operazione proposta.")
            id_parcella = proposta["invoice_id"]
        else:
            id_parcella = (richiesta or storno or movimenti)["id"]
        repo = current_invoice_receipts(readonly=not conferma)
        scope = receipt_command_scope(repo, id_parcella)
        if conferma and proposta["scope"] != scope:
            return risposta("Il contesto della conferma è cambiato.")

        parcella = get_fatturazione().get(id_parcella)
        if (not parcella or (parcella.id_cliente and not cliente_visibile(parcella.id_cliente))
                or (parcella.id_fascicolo and (
                    not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(parcella.id_fascicolo)
                ))):
            return risposta("La parcella non è accessibile.")

        if conferma:
            comuni = ("invoice_id", "paid_on", "command_key", "expected_revision")
            if azione == "storno incasso":
                risultato = repo.reverse(**{
                    chiave: proposta[chiave] for chiave in (*comuni, "movement_id", "reason")
                })
                if risultato["already_present"]:
                    return risposta("Storno già registrato. È stato recuperato il movimento di storno.")
                return risposta("Storno registrato in Prima nota.")
            risultato = repo.register(**{
                chiave: proposta[chiave] for chiave in (*comuni, "amount_cents", "method", "note")
            })
            if risultato["already_present"]:
                return risposta("Incasso già registrato. È stato recuperato il movimento originale.")
            return risposta("Incasso registrato in Prima nota.")

        saldo = repo.summary(id_parcella)
        if movimenti:
            stati = {
                "OPEN": "Da incassare", "PARTIAL": "Incasso parziale", "PAID": "Saldo incassato",
                "REVIEW": "Da riscontrare", "CANCELLED": "Documento annullato", "DRAFT": "Bozza non emessa",
            }
            campi = [
                {"label": "ID documento", "value": id_parcella},
                {"label": "Stato", "value": stati.get(saldo["status"], "Da riscontrare")},
            ]
            for etichetta, chiave in (
                ("Netto di riferimento", "due_cents"), ("Incassato", "paid_cents"), ("Residuo", "residual_cents"),
            ):
                centesimi = saldo.get(chiave)
                campi.append({"label": etichetta, "value": "Da riscontrare" if centesimi is None else format_euro_it(centesimi / 100)})
            if saldo.get("reason"):
                campi.append({"label": "Dettaglio", "value": saldo["reason"]})
            blocchi = [{"type": "client_card", "title": f"Saldo parcella {parcella.numero or id_parcella}", "fields": campi}]
            righe = saldo["receipts"]
            dimensione = 8
            pagina = int(movimenti["pagina"] or 1)
            pagine = max(1, (len(righe) + dimensione - 1) // dimensione)
            if pagina > pagine:
                return risposta(f"I movimenti della parcella sono disponibili in {pagine} pagine.", blocchi)
            inizio = (pagina - 1) * dimensione
            for movimento in righe[inizio:inizio + dimensione]:
                blocchi.append({
                    "type": "client_card",
                    "title": "Incasso" if movimento["direction"] == 1 else "Storno",
                    "actions": [{
                        "label": "Leggi il movimento in Prima nota",
                        "prompt": f"Leggi il movimento di Prima nota ID {movimento['movement_id']}",
                    }],
                    "fields": [{"label": k, "value": v} for k, v in (
                        ("ID movimento", movimento["movement_id"]),
                        ("Data", format_date_it(movimento["paid_on"])),
                        ("Importo", format_euro_it(movimento["amount_cents"] / 100)),
                        ("Metodo", RECEIPT_METHOD_LABELS.get(movimento.get("method"), "")),
                        ("Riferimento allo storno", movimento.get("reverses_movement_id")),
                        ("Stato", "Stornato" if movimento["reversed"] else ""),
                        ("Nota", movimento.get("note")),
                    ) if v],
                })
            azioni = [{
                "label": "Apri Incassi in Fatturazione",
                "href": "/fatturazione?" + urlencode({"id_documento": id_parcella, "tab": "incassi"}),
            }]
            azioni.extend({
                "label": label,
                "prompt": f"Mostra gli incassi della parcella ID {id_parcella} pagina {numero}",
            } for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
              if 1 <= numero <= pagine)
            blocchi.append({"type": "actions", "title": "Incassi", "items": azioni})
            testo = f"Movimenti registrati {len(righe)}. Pagina {pagina} di {pagine}."
            return risposta(testo, blocchi)

        data, errore = _data_iso((richiesta or storno)["data"])
        if errore:
            return risposta(errore)
        if storno:
            movimento = next((r for r in saldo["receipts"] if r["movement_id"] == storno["movimento"]), None)
            if (not movimento or movimento["direction"] != 1 or movimento["reversed"]
                    or movimento.get("provider_confirmed") or saldo["status"] == "REVIEW"):
                return risposta("Il movimento non è disponibile per lo storno su questa parcella.")
            motivo = storno["motivo"].strip()
            if not motivo:
                return risposta("Indica il motivo dello storno.")
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO, nonce, {
                "creato": time.time(), "scope": scope, "invoice_id": id_parcella, "azione": "storno incasso",
                "paid_on": data, "movement_id": movimento["movement_id"], "reason": motivo,
                "command_key": str(uuid4()), "expected_revision": saldo["revision"],
            })
            return risposta("Verifica il movimento e il motivo prima di confermare lo storno.", [{
                "type": "client_card", "title": f"Storno per parcella {parcella.numero or id_parcella}",
                "fields": [{"label": k, "value": v} for k, v in (
                    ("ID movimento", movimento["movement_id"]), ("Data incasso", format_date_it(movimento["paid_on"])),
                    ("Importo da stornare", format_euro_it(movimento["amount_cents"] / 100)),
                    ("Data storno", format_date_it(data)), ("Motivo", motivo),
                )],
            }, {
                "type": "actions", "title": "Storno in Prima nota",
                "items": [{"label": "Conferma storno incasso", "kind": "mutation", "requires_confirmation": True, "prompt": f"Conferma storno incasso {nonce}"}],
            }])

        importo = int(Decimal(richiesta["importo"].replace(",", ".")) * 100)
        metodo = richiesta["metodo"].casefold()
        metodo = {"bonifico": "banca", "contanti": "cassa"}.get(metodo, metodo)
        residuo = saldo.get("residual_cents")
        if saldo["status"] not in {"DRAFT", "OPEN", "PARTIAL"} or not residuo:
            return risposta("La parcella non ha un residuo registrabile. Verifica il registro degli incassi.")
        if not 0 < importo <= residuo:
            return risposta(f"Indica un importo positivo entro il residuo di {format_euro_it(residuo / 100)}.")

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "scope": scope, "invoice_id": id_parcella, "amount_cents": importo,
            "paid_on": data, "method": metodo, "note": "", "command_key": str(uuid4()),
            "expected_revision": saldo["revision"],
        })
        return risposta("Verifica i dati dell’incasso e conferma la registrazione.", [{
            "type": "client_card", "title": f"Parcella {parcella.numero or id_parcella}",
            "fields": [{"label": k, "value": v} for k, v in (
                ("ID parcella", id_parcella), ("Importo", format_euro_it(importo / 100)),
                ("Residuo attuale", format_euro_it(residuo / 100)), ("Data", format_date_it(data)),
                ("Metodo", RECEIPT_METHOD_LABELS[metodo]),
            )],
        }, {
            "type": "actions", "title": "Registrazione in Prima nota",
            "items": [{"label": "Conferma registrazione incasso", "prompt": f"Conferma registrazione incasso {nonce}"}],
        }])
    except (ParcellaIncassoConflict, ParcellaIncassoCommandConflict) as exc:
        return risposta(str(exc))
    except Exception:
        _LOG.exception("Esito del comando di incasso non disponibile")
        if conferma:
            return risposta("Esito da verificare. Ripeti la stessa conferma per recuperare il movimento.")
        return risposta("Il registro degli incassi non è disponibile.")
