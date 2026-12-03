"""Avvio o riapertura di una preparazione udienza da un evento esatto."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import datetime
from urllib.parse import quote
from uuid import uuid4

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import agenda_visibile_del_fascicolo, fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_esito_udienza import _DATA, _giorno

_AMBITO = "avvio_udienza"
_RICHIESTA = re.compile(
    r"(?:avvia (?:la )?preparazione (?:dell['’])?udienza|prepara (?:l['’])?udienza) "
    rf"(?:ID ([a-z0-9_-]+)|del ({_DATA})(?:[ T](\d{{2}}:\d{{2}}))?)"
    r"(?: (?:del fascicolo|della pratica) (.+?))?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma preparazione udienza ([a-f0-9]{24})", re.I)


def avvia_udienza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    domanda = _RICHIESTA.fullmatch(testo)
    if not (conferma or domanda):
        return None

    from flask import current_app, g, session
    from pct.agenda import StatoAppuntamento, TipoAppuntamento
    from pct.udienze.repository import PreparazioneConflict, PreparazioneRejected
    from pct.wizard_pro import SessioneWizardPro
    from web.helpers import get_agenda, get_fascicoli, get_wizard_pro
    from web.services.preparazione_udienza_associazione import verifica_collegamento_esplicito
    from web.services.preparazione_udienza_elenco import avvia
    from web.services.preparazione_udienza_http_commands import persistent
    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="avvia_preparazione_udienza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preparazione udienza IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def aperta(scheda, messaggio: str) -> dict:
        passo = 5 if scheda.stato == "completato" else max(1, min(int(scheda.step_corrente or 1), 5))
        sid = str(scheda.id)
        return risposta(messaggio, [
            {"type": "client_card", "title": scheda.titolo, "fields": [
                {"label": "ID preparazione", "value": sid}, {"label": "Passo corrente", "value": str(passo)},
            ]},
            {"type": "actions", "title": "Preparazione udienza", "items": [{
                "label": "Apri la preparazione", "href": f"/wizard-pro/{quote(sid, safe='')}/step/{passo}",
            }]},
        ])

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("agenda.leggi", "agenda.scrivi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di avviare la preparazione dell’udienza.")
    studio = session.get("tenant_slug")
    fascicoli, agenda, manager = get_fascicoli(), get_agenda(), get_wizard_pro()
    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                raise FileNotFoundError
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        riferimento = f"ID {proposta['fascicolo']}"
        evento_id = proposta["appuntamento"]
        giorno, ora = "", ""
    else:
        evento_id, data, ora, riferimento = domanda.groups()
        riferimento = (riferimento or "").strip(' «»“”"')
        try:
            giorno = _giorno(data) if data else ""
            if ora:
                datetime.strptime(ora, "%H:%M")
        except ValueError:
            return risposta("Indica una data e un’ora valide per l’udienza.")
        if not (riferimento or fascicolo_id):
            return risposta("Indica il fascicolo dell’udienza, con R.G. e ufficio giudiziario oppure ID.")

    candidati = fascicoli_per_riferimento(fascicoli, riferimento, fascicolo_id if not conferma else "")
    if len(candidati) != 1:
        return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
    pratica = candidati[0]
    voci = agenda_visibile_del_fascicolo(pratica, utente) or []
    udienze = [voce for voce in voci if voce.tipo == TipoAppuntamento.UDIENZA
               and voce.stato not in {StatoAppuntamento.ANNULLATO, StatoAppuntamento.RINVIATO}
               and (voce.id == evento_id if evento_id else str(voce.data_ora)[:10] == giorno
                    and (not ora or str(voce.data_ora)[11:16] == ora))]
    if len(udienze) != 1:
        return risposta("Indica una sola udienza visibile del fascicolo, aggiungendo l’ora o l’ID dell’appuntamento.")
    evento = udienze[0]
    try:
        verifica_collegamento_esplicito(evento, pratica)
    except PreparazioneConflict as exc:
        return risposta(str(exc))
    esistenti = [s for s in manager.lista() if s.id_appuntamento == evento.id and s.stato != "archiviato"]
    if len(esistenti) > 1 or any(s.id_fascicolo != pratica.id for s in esistenti):
        return risposta("La preparazione già associata all’udienza richiede verifica del collegamento.")
    if esistenti:
        return aperta(esistenti[0], "Preparazione già disponibile per questa udienza.")

    revisione = hashlib.sha256(json.dumps(
        [_identita_fascicolo(pratica), evento.to_dict()], sort_keys=True, ensure_ascii=False,
    ).encode()).hexdigest()
    if conferma:
        if revisione != proposta["revisione"]:
            return risposta("L’udienza o il fascicolo è cambiato. Riapri la proposta.")
        avvocato = str(utente.nome_completo or utente.username)
        try:
            if persistent(manager):
                risultato = manager.start(fascicolo_id=pratica.id, appuntamento_id=evento.id,
                                         command_key=proposta["comando"], avvocato=avvocato)
                scheda = SessioneWizardPro.from_dict(risultato["record"])
            else:
                scheda = avvia(agenda=agenda, fascicoli=fascicoli, preparazioni=manager,
                               id_appuntamento=evento.id, id_fascicolo=pratica.id, avvocato=avvocato)
                current_app.extensions["core_runtime"]["audit"](
                    "udienza.preparazione_avviata", "fascicolo", pratica.id, dettagli=scheda.id,
                )
        except (ValueError, PreparazioneRejected) as exc:
            return risposta(str(exc))
        return aperta(scheda, "Preparazione dell’udienza avviata.")

    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "fascicolo": pratica.id, "appuntamento": evento.id, "revisione": revisione, "comando": str(uuid4()),
    })
    campi = [("Fascicolo", pratica.titolo), ("R.G.", pratica.rg_completo),
             ("Ufficio giudiziario", pratica.tribunale), ("Udienza", evento.data_ora), ("ID appuntamento", evento.id)]
    return risposta("Verifica l’udienza prima di avviare la preparazione.", [
        {"type": "client_card", "title": evento.titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Preparazione udienza", "items": [{
            "label": "Conferma preparazione udienza", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma preparazione udienza {nonce}",
        }]},
    ])
