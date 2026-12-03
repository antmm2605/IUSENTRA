"""Lettura dei valori effettivi della sezione Fatturazione."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta|quali sono|qual [èe]) (?:(?:le|i|la|il) |l[’'])?"
    r"(?P<tipo>impostazioni|regole|valori predefiniti|regime fiscale|aliquota iva|"
    r"metodo di pagamento|scadenza predefinita|proforme aggiornabili)"
    r"(?: (?:di|della|per la) fatturazione| delle fatture| dello studio)?",
    re.I,
)
_REGIMI = {"RF01": "Ordinario", "RF19": "Forfettario", "RF02": "Contribuenti minimi"}


def _percentuale(valore: float) -> str:
    return f"{valore:g}".replace(".", ",") + "%"


def impostazioni_fatturazione_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    if not richiesta:
        return None
    tipo = richiesta["tipo"].casefold()
    if tipo in {"impostazioni", "regole", "valori predefiniti", "scadenza predefinita"} and not (
        "fatturazione" in testo.casefold() or "fatture" in testo.casefold()
    ):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="impostazioni_fatturazione")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not g.get("utente_corrente"):
        return risposta("Accedi allo studio per consultare le impostazioni di fatturazione.")

    from web.services.react_impostazioni_bridge import leggi_impostazioni_fatturazione

    try:
        dati, proforme = leggi_impostazioni_fatturazione()
    except Exception:
        current_app.logger.exception("Lettura delle impostazioni di fatturazione da Lex non riuscita")
        return risposta("Non riesco a leggere le impostazioni di fatturazione in questa richiesta.")

    regime = dati["regime_fiscale"]
    valori = {
        "regime fiscale": ("Regime fiscale", f"{_REGIMI.get(regime, regime)} ({regime})"),
        "aliquota iva": ("Aliquota IVA", _percentuale(dati["aliquota_iva"]) if dati["applica_iva"] else "Non applicata"),
        "metodo di pagamento": ("Metodo di pagamento", dati["metodo_pagamento"]),
        "scadenza predefinita": ("Scadenza predefinita", f'{dati["giorni_scadenza"]} giorni'),
    }
    sintesi_proforme = _scheda("Proforme esistenti", [
        ("Aggiornabili", proforme["aggiornabili"]), ("Escluse", proforme["escluse"]),
        ("Totale", proforme["totali"]),
    ])
    if tipo == "proforme aggiornabili":
        schede = [sintesi_proforme]
    elif tipo in valori:
        schede = [_scheda("Fatturazione", [valori[tipo]])]
    else:
        campi = list(valori.values())
        campi.extend([
            ("Spese generali", _percentuale(dati["percentuale_spese_generali"])),
            ("Cassa Forense", "Sì" if dati["applica_cassa"] else "No"),
            ("Ritenuta d’acconto", "Sì" if dati["applica_ritenuta"] else "No"),
            ("Bollo", "Sì" if dati["applica_bollo"] else "No"),
        ])
        schede = [_scheda("Valori predefiniti di fatturazione", campi), sintesi_proforme]
    schede.append({"type": "actions", "title": "Impostazioni", "items": [
        {"label": "Apri Impostazioni", "href": "/impostazioni"},
    ]})
    return risposta("Valori effettivi registrati nelle impostazioni di fatturazione dello studio.", schede)


_CAMPI = {
    "regime fiscale": "regime_fiscale",
    "aliquota iva": "aliquota_iva",
    "spese generali": "percentuale_spese_generali",
    "scadenza predefinita": "giorni_scadenza",
    "metodo di pagamento": "metodo_pagamento",
    "iva": "applica_iva",
    "cassa forense": "applica_cassa",
    "ritenuta d’acconto": "applica_ritenuta",
    "bollo": "applica_bollo",
}
_MODIFICA = re.compile(
    r"""(?:imposta|aggiorna|modifica) (?:(?:il|la|le) |l[’'])?"""
    r"(?P<campo>.+?) (?:di fatturazione |delle proforme )?(?:a|in|su) "
    r'(?P<valore>"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_CONFERMA = re.compile(r"conferma modifica fatturazione ([a-f0-9]{24})", re.I)
_AMBITO_MODIFICA = "modifica_fatturazione"


def modifica_fatturazione_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    etichetta = richiesta["campo"].casefold().replace("'", "’") if richiesta else ""
    campo = _CAMPI.get(etichetta)
    if not (campo or conferma):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_MODIFICA)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Impostazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare le impostazioni di fatturazione.")

    from web.services.react_impostazioni_bridge import fatturazione_per_modifica, update_react_impostazioni_section

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO_MODIFICA, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            campo = proposta["campo"]
            esito = update_react_impostazioni_section(
                "fatturazione", {campo: proposta["valore"]}, revisione_attesa=proposta["revisione"],
            )
            if not esito["ok"]:
                errore = next(iter(esito.get("errors", {}).values()), "")
                return risposta(" ".join(filter(None, (esito["message"], errore))))
            configurato = esito["fatturazione"][campo]
            valore = ("Sì" if configurato else "No") if isinstance(configurato, bool) else configurato
            return risposta(esito["message"], _scheda("Fatturazione", [(proposta["etichetta"], valore)]))

        valore = richiesta["valore"][1:-1].strip()
        if not valore or len(valore) > 60:
            return risposta("Indica un valore da uno a 60 caratteri.")
        if campo.startswith("applica_"):
            scelte = {"sì": True, "si": True, "no": False}
            if valore.casefold() not in scelte:
                return risposta("Indica «sì» o «no».")
            valore = scelte[valore.casefold()]
        elif campo == "regime_fiscale":
            valore = next((codice for codice, nome in _REGIMI.items() if nome.casefold() == valore.casefold()), valore)
        elif campo in {"aliquota_iva", "percentuale_spese_generali"}:
            valore = valore.removesuffix("%").strip()
        elif campo == "metodo_pagamento":
            metodi = ("Bonifico", "Contanti", "Assegno", "Carta di credito", "PayPal")
            valore = next((metodo for metodo in metodi if metodo.casefold() == valore.casefold()), valore)

        attuali, revisione = fatturazione_per_modifica()
        if campo == "applica_iva" and valore and attuali["regime_fiscale"] in {"RF02", "RF19"}:
            return risposta("IUSENTRA disattiva l’IVA per il regime attuale. Verifica prima il regime fiscale configurato.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_MODIFICA, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "etichetta": etichetta, "campo": campo, "valore": valore, "revisione": revisione,
        })
        scheda = _scheda(etichetta.capitalize(), [
            ("Valore configurato", ("Sì" if attuali[campo] else "No") if campo.startswith("applica_") else attuali[campo]),
            ("Nuovo valore", ("Sì" if valore else "No") if campo.startswith("applica_") else valore),
        ])
        scheda["actions"] = [
            {"label": "Conferma modifica fatturazione", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica fatturazione {nonce}"},
        ]
        return risposta("Verifica il nuovo valore predefinito prima di salvare.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Modifica delle impostazioni di fatturazione da Lex non riuscita")
        return risposta("Il gestionale non ha completato la modifica delle impostazioni di fatturazione.")
