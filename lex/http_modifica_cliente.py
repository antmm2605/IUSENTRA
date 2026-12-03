"""Rettifica confermata delle schede cliente con controllo di revisione."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from dataclasses import replace
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_crea_cliente import campi_cliente_da_testo
from .http_modifica_recapito import _prepara_indirizzo

_AMBITO = "modifica_anagrafica_cliente"
_MODIFICA = re.compile(
    r"(?:modifica|aggiorna) (?:la scheda del |l['’]anagrafica del )cliente\s+([^;\n]+)(?:[;\n](.*))?",
    re.I | re.S,
)
_CONFERMA = re.compile(r"conferma modifica anagrafica cliente ([a-f0-9]{24})", re.I)
_IDENTIFICATIVI = ("codice_fiscale", "partita_iva")
_INDIRIZZI = ("residenza", "domicilio", "sede_legale")
_RECAPITI = {"telefono", "cellulare", "email", "pec", "fax", "sito_web"}


def revisione_cliente(cliente) -> str:
    snapshot = json.dumps(cliente.to_dict(), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(snapshot.encode()).hexdigest()


def modifica_cliente_http_payload(question: str) -> dict | None:
    testo = question.strip()
    comando = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    if not (comando or conferma):
        return None

    from flask import current_app, g, session
    from pct.clienti import Indirizzo, TipoCliente, TipoDocumento
    from pct.condivisione import RuoloCondivisione
    from pct.identificativi_fiscali import controllo_codice_fiscale
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(messaggio: str, blocco: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Clienti e Anagrafiche IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di modificare anagrafiche clienti.")
    archivio = get_clienti()
    studio = session.get("tenant_slug")
    runtime = current_app.extensions.get("core_runtime") or {}
    scrivibile = runtime.get("cliente_accessibile")
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        cliente = archivio.get(proposta["cliente"])
        dati = proposta["dati"]
    else:
        formato = "Indica la scheda e i campi separati da un punto e virgola, ad esempio “Modifica la scheda del cliente ID ABC123” seguito da “Note Nuovo recapito da verificare”."
        try:
            dati = campi_cliente_da_testo(comando[2] or "")
        except ValueError:
            return risposta(formato)
        if not dati or "tipo" in dati:
            return risposta(formato)
        visibili = loader_clienti_visibili(lambda: archivio)().tutti(stato=None)
        candidati = clienti_per_riferimento(visibili, normalize_text(comando[1]))
        if len(candidati) != 1:
            return risposta("Indica una sola scheda cliente per ID, codice fiscale o denominazione e partita IVA.")
        cliente = candidati[0]
    if not cliente or not callable(scrivibile) or not scrivibile(cliente.id, RuoloCondivisione.SCRITTURA):
        return risposta("La scheda cliente non è accessibile in scrittura.")
    revisione = revisione_cliente(cliente)
    if conferma and revisione != proposta["revisione"]:
        return risposta("La scheda cliente è cambiata. Riapri la proposta.")

    if cliente.tipo == TipoCliente.PERSONA_FISICA and "ragione_sociale" in dati:
        return risposta("La ragione sociale si può modificare sulle schede delle persone giuridiche.")
    if cliente.tipo == TipoCliente.PERSONA_GIURIDICA and dati.keys() & {"nome", "cognome"}:
        return risposta("Nome e cognome si possono modificare sulle schede delle persone fisiche.")

    modifiche = {}
    recapiti = {}
    documento = {}
    for chiave, valore in dati.items():
        if chiave in _INDIRIZZI:
            indirizzo = _prepara_indirizzo(valore)
            if not indirizzo:
                return risposta("Per l’indirizzo indica via, civico e CAP con comune e provincia, oppure il paese estero.")
            modifiche[f"indirizzo_{chiave}"] = Indirizzo(**indirizzo)
        elif chiave in _RECAPITI:
            recapiti[chiave] = valore
        elif chiave.startswith("doc_"):
            documento[chiave[4:]] = valore
        else:
            modifiche[chiave] = valore.upper() if chiave in {"codice_fiscale", "cf_rappresentante"} else valore
    if recapiti:
        modifiche["recapiti"] = replace(cliente.recapiti, **recapiti)
    if documento:
        if "tipo" in documento:
            try:
                documento["tipo"] = TipoDocumento(normalize_text(documento["tipo"]).upper().replace(" ", "_"))
            except ValueError:
                return risposta("Il tipo di documento non corrisponde a un’opzione dell’anagrafica.")
        modifiche["documento"] = replace(cliente.documento, **documento)
    modifiche = {campo: valore for campo, valore in modifiche.items() if getattr(cliente, campo) != valore}
    if not modifiche:
        return risposta("I valori indicati sono già registrati nella scheda.")
    if cf := modifiche.get("cf_rappresentante"):
        if not controllo_codice_fiscale(cf):
            return risposta("Il codice fiscale del rappresentante non è valido.")
    for campo in _IDENTIFICATIVI:
        if modifiche.get(campo) and any(
            altra.id != cliente.id and getattr(altra, campo).casefold() == modifiche[campo].casefold()
            for altra in archivio.tutti()
        ):
            return risposta("L’identificativo fiscale indicato è già associato a una scheda cliente.")

    url = f"/clienti/{quote(str(cliente.id), safe='')}"
    if conferma:
        try:
            salvato = archivio.aggiorna(cliente.id, verifica_controllo=True, **modifiche)
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        runtime["audit"]("clienti.modifica", "cliente", salvato.id, dettagli=salvato.nome_completo)
        runtime["sync_pubblica"]("modifica", "clienti", salvato.id)
        return risposta(f"Anagrafica di «{salvato.nome_completo}» aggiornata.", {
            "type": "client_card", "title": salvato.nome_completo,
            "fields": [{"label": "ID cliente", "value": salvato.id}], "url": url,
        })

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "cliente": cliente.id, "revisione": revisione, "dati": dati,
    })
    return risposta("Verifica i nuovi valori prima di aggiornare l’anagrafica.", {
        "type": "client_card", "title": cliente.nome_completo, "url": url,
        "fields": [{"label": "ID cliente", "value": cliente.id}] + [
            {"label": campo.removeprefix("doc_").replace("_", " ").capitalize(), "value": valore}
            for campo, valore in dati.items()
        ],
        "actions": [{"label": "Conferma modifica anagrafica cliente", "kind": "mutation", "requires_confirmation": True,
                     "prompt": f"Conferma modifica anagrafica cliente {nonce}"}],
    })
