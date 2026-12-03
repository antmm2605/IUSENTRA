"""Registrazione confermata dei dati verificati di un atto."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_ID = r"([a-z0-9][a-z0-9_-]{0,127})"
_RICHIESTA = re.compile(
    rf"registra i dati verificati delle notifiche del fascicolo id {_ID} atto id {_ID} fonte id {_ID}(.*)", re.I,
)
_LETTURA = re.compile(
    rf"(?:mostra(?:mi)?|leggi) i dati verificati delle notifiche del fascicolo id {_ID} atto id {_ID}", re.I,
)
_CONFERMA = re.compile(r"conferma dati verificati notifiche ([a-f0-9]{24})", re.I)
_AMBITO = "dati_verificati_notifiche"
_CONDIZIONI = {
    "notifica estero": "notifica_estero", "sospensione feriale": "sospensione_feriale",
    "atto studio": "atto_studio", "regime corrente": "regime_corrente",
}
_DATE = {"udienza": "udienza", "pronuncia decreto": "pronuncia_decreto",
         "pubblicazione": "pubblicazione", "conoscenza": "conoscenza"}


def salva_verifica_notifiche_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".!?")
    domanda = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    lettura = _LETTURA.fullmatch(testo)
    if not (domanda or conferma or lettura):
        return None

    from flask import current_app, g, session
    from web.helpers import get_fascicoli
    from web.services.verifica_notifiche_contesto import repository, valida

    def risposta(messaggio, blocchi=()):
        payload = direct_answer_payload(question, messaggio, query_type="salva_verifica_notifiche")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Verifica notifiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    permessi = ("fascicoli.leggi", "messaggi.leggi") if lettura else ("fascicoli.leggi", "fascicoli.scrivi", "messaggi.leggi")
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente questa operazione sulla verifica delle notifiche.")
    studio = session.get("tenant_slug")

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la verifica.")
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la verifica.")
        fid, did, valori = proposta["fid"], proposta["did"], proposta["valori"]
    elif lettura:
        fid, did = lettura.groups()
    else:
        fid, did, fonte, suffisso = domanda.groups()
        valori = {"fonte_documento_id": fonte, "dati_verificati": True}
        segmenti = suffisso.strip().split(";")
        if segmenti[0]:
            return risposta("Indica le condizioni dopo il punto e virgola.")
        for segmento in segmenti[1:]:
            nome, separatore, valore = segmento.strip().partition("=")
            nome, valore = nome.strip().casefold(), valore.strip().casefold()
            chiave = (_CONDIZIONI | _DATE).get(nome)
            if not separatore or not chiave or chiave in valori:
                return risposta("Indica ciascun dato una sola volta nel formato campo=valore.")
            if nome in _CONDIZIONI:
                if valore not in {"sì", "si", "no"}:
                    return risposta("Per le condizioni indica sì o no.")
                valori[chiave] = valore != "no"
            else:
                valori[chiave] = valore
        if not all(chiave in valori for chiave in _CONDIZIONI.values()):
            return risposta("Indica notifica estero, sospensione feriale, atto studio e regime corrente con sì o no.")

    candidati = fascicoli_per_riferimento(get_fascicoli(), f"id {fid}")
    if len(candidati) != 1:
        return risposta("Il fascicolo richiesto non è disponibile.")
    fascicolo = candidati[0]
    if lettura:
        from pct.archivio_letture.verifiche_atti import impronta_documento

        try:
            dati = repository().elenco(fid).get(did)
        except RuntimeError as exc:
            return risposta(str(exc))
        if not dati:
            return risposta("Non risultano dati verificati salvati per l’atto indicato.")
        documenti = {str(doc.id): doc for doc in fascicolo.documenti}
        fonte_id = str(dati.get("fonte_documento_id") or "")
        atto, fonte = documenti.get(did), documenti.get(fonte_id)
        attuale = all(doc is not None and dati.get(campo) and impronta_documento(doc) == dati[campo]
                      for doc, campo in ((atto, "atto_sha256"), (fonte, "fonte_sha256")))
        campi = [
            {"label": "Atto", "value": atto.nome if atto else did},
            {"label": "Documento fonte", "value": fonte.nome if fonte else (fonte_id or "Da identificare")},
            {"label": "Revisione", "value": str(dati["revisione"])},
            {"label": "Riscontro con i documenti correnti", "value": "Impronte coincidenti" if attuale else "Da riesaminare"},
        ]
        for nome, chiave in _CONDIZIONI.items():
            valore = dati.get(chiave)
            if isinstance(valore, bool):
                campi.append({"label": nome.capitalize(), "value": "Sì" if valore else "No"})
        campi.extend({"label": nome.capitalize(), "value": dati[chiave]} for nome, chiave in _DATE.items() if dati.get(chiave))
        href = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(fonte_id, safe='')}/visualizza" if fonte else ""
        return risposta("Ho consultato i dati verificati salvati per l’atto.", [
            {"type": "client_card", "title": fascicolo.titolo, "fields": campi, "url": href},
        ])
    try:
        dati = valida(fascicolo, did, valori)
        archivio = repository()
        if conferma:
            if dati != proposta["dati"]:
                return risposta("L’atto o il documento fonte è cambiato. Riapri la verifica.")
            percorso.unlink()
            archivio.salva(fid, did, dati, attore=utente.username, revisione=proposta["revisione"])
        else:
            revisione = archivio.elenco(fid).get(did, {}).get("revisione", 0)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la verifica.")
    except (ValueError, RuntimeError) as exc:
        return risposta(str(exc))
    if conferma:
        audit = (current_app.extensions.get("core_runtime") or {}).get("audit")
        if audit:
            audit("notifiche.dati_verificati", "fascicolo", fid, dettagli=did)
        return risposta("Dati verificati salvati nel fascicolo.", [{
            "type": "actions", "title": "Verifica notifiche", "items": [{
                "label": "Leggi i dati salvati",
                "prompt": f"Leggi i dati verificati delle notifiche del fascicolo id {fid} atto id {did}",
            }],
        }])

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {"fid": fid, "did": did, "valori": valori, "dati": dati,
                                   "revisione": revisione, "utente": str(utente.id), "studio": studio,
                                   "creato": time.time()})
    documenti = {str(doc.id): doc.nome for doc in fascicolo.documenti}
    campi = [{"label": "Atto", "value": documenti[did]}, {"label": "Documento fonte", "value": documenti[fonte]}]
    campi.extend({"label": nome.capitalize(), "value": "Sì" if dati[chiave] else "No"}
                 for nome, chiave in _CONDIZIONI.items())
    campi.extend({"label": nome.capitalize(), "value": dati[chiave]} for nome, chiave in _DATE.items() if dati[chiave])
    href = f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(fonte, safe='')}/visualizza"
    return risposta("Controlla i dati sul documento fonte prima di confermare.", [
        {"type": "client_card", "title": fascicolo.titolo, "fields": campi, "url": href},
        {"type": "actions", "title": "Verifica notifiche", "items": [
            {"label": "Conferma i dati verificati", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma dati verificati notifiche {nonce}"},
        ]},
    ])
