"""Lettura e registrazione confermata dell'esito nella preparazione dell'udienza."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import date, datetime
from urllib.parse import quote
from uuid import uuid4

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "esito_udienza"
_RICHIESTA = re.compile(
    r"(registra|mostra(?:mi)?|leggi) (?:l['’])?esito (?:dell['’])?udienza "
    r"(?:preparazione )?ID ([a-z0-9_-]+)(?: (?:del fascicolo|della pratica) (.+))?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma esito udienza ([a-f0-9]{24})", re.I)
_DATA = r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
_TERMINE = re.compile(rf'termine [«“"]([^»”"]+)[»”"] (?:al|il) ({_DATA})(?: (perentorio))?', re.I)
_RINVIO = re.compile(rf"rinvio (?:al |il )?({_DATA})(?:[ T](\d{{2}}:\d{{2}}))?", re.I)


def _giorno(testo: str) -> str:
    return (datetime.strptime(testo, "%d/%m/%Y").date() if "/" in testo else date.fromisoformat(testo)).isoformat()


def _intento(parti, oggi):
    from pct.template_atti_lex_service import normalize_text
    from pct.udienze.delivery import _validated_intent
    from pct.udienze.preparazione import ESITI

    dati = {"termini": []}
    for parte in parti:
        if termine := _TERMINE.fullmatch(parte):
            dati["termini"].append({"descrizione": termine[1], "data": _giorno(termine[2]), "perentorio": bool(termine[3])})
            continue
        if rinvio := _RINVIO.fullmatch(parte):
            if "rinvioData" in dati:
                raise ValueError("Indica una sola data di rinvio.")
            dati.update(rinvioData=_giorno(rinvio[1]), rinvioOra=rinvio[2] or "09:00")
            continue
        campo, _, valore = parte.partition(" ")
        chiave = {"esito": "esito", "note": "noteVerbale", "azioni": "azioni"}.get(campo.casefold())
        if not chiave or chiave in dati or not valore.strip():
            raise ValueError("Indica un esito, un eventuale rinvio, note, azioni e i termini separati da punto e virgola.")
        dati[chiave] = valore.strip()
    esito = normalize_text(dati.get("esito"))
    dati["esito"] = next((k for k, label in ESITI.items() if esito in {k, normalize_text(label)}), "")
    if not dati["esito"]:
        raise ValueError("Indica un esito della preparazione, ad esempio rinvio, riserva o trattenuta in decisione.")
    dati = _validated_intent(dati)
    if dati["esito"] == "rinvio" and date.fromisoformat(dati["rinvioData"]) <= oggi:
        raise ValueError("La data di rinvio deve essere futura.")
    if dati["esito"] != "rinvio" and dati.get("rinvioData"):
        raise ValueError("La data di rinvio richiede l’esito «rinvio».")
    chiavi = {(normalize_text(t["descrizione"]), t["data"]) for t in dati["termini"]}
    if len(chiavi) != len(dati["termini"]):
        raise ValueError("Lo stesso termine compare due volte nell’esito.")
    return dati


def esito_udienza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    comando, *parti = re.split(r"\s*;\s*", testo)
    domanda = _RICHIESTA.fullmatch(comando)
    if not (conferma or domanda):
        return None

    from flask import current_app, g, session
    from pct.ora_italiana import oggi_roma
    from pct.udienze.preparazione import ESITI
    from pct.udienze.repository import PreparazioneConflict, PreparazioneRejected
    from web.helpers import get_agenda, get_fascicoli, get_scadenziario, get_wizard_pro
    from web.services.preparazione_udienza_associazione import verifica_collegamento_esplicito
    from web.services.preparazione_udienza_http_commands import persistent
    from web.services.preparazione_udienza_runtime import registra_esito
    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="esito_udienza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preparazione udienza IUSENTRA", "renderer_blocks": blocchi}
        return payload

    scrive = bool(conferma or domanda[1].casefold() == "registra")
    permessi = ("agenda.leggi", "fascicoli.leggi")
    if scrive:
        permessi += ("agenda.scrivi", "fascicoli.scrivi", "scadenziario.scrivi")
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente questa operazione sulla preparazione dell’udienza.")
    studio, oggi = session.get("tenant_slug"), oggi_roma()
    manager = get_wizard_pro()
    fascicoli = get_fascicoli()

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
        sid = proposta["sid"]
    else:
        sid = domanda[2]

    scheda = manager.carica(sid)
    riferimento = (proposta["fascicolo"] if conferma else (domanda[3] or "").strip(' «»“”"'))
    contestuale = fascicolo_id if not conferma else ""
    if not riferimento and not contestuale and scheda:
        riferimento = f"ID {scheda.id_fascicolo}"
    candidati = fascicoli_per_riferimento(fascicoli, riferimento, contestuale)
    if not scheda or len(candidati) != 1 or candidati[0].id != scheda.id_fascicolo:
        return risposta("La preparazione non è visibile con questo fascicolo e ufficio giudiziario.")
    pratica = candidati[0]
    if getattr(scheda, "reference_issue", ""):
        return risposta(scheda.reference_issue)
    agenda = get_agenda()
    app = agenda.get(scheda.id_appuntamento) if scheda.id_appuntamento else None
    if scrive and app is None:
        return risposta("Collega la preparazione all’udienza in Agenda prima di registrare l’esito.")
    try:
        if app:
            verifica_collegamento_esplicito(app, pratica)
    except ValueError as exc:
        return risposta(str(exc))
    url_scheda = f"/fascicoli/{quote(str(pratica.id), safe='')}?tab=agenda"
    azioni = [{"label": "Apri il fascicolo", "href": url_scheda}]
    if scheda.id_appuntamento_rinvio:
        azioni.append({"label": "Apri il rinvio in Agenda", "href":
                       f"/agenda/{quote(str(scheda.id_appuntamento_rinvio), safe='')}/modifica"})

    if not scrive:
        campi = [("Esito", ESITI.get(scheda.esito, "Da registrare")), ("R.G.", pratica.rg_completo),
                 ("Ufficio giudiziario", pratica.tribunale), ("Nota del verbale", scheda.esito_note_verbale),
                 ("Azioni", scheda.esito_azioni), ("Rinvio", scheda.esito_rinvio_data)]
        campi.extend(("Termine assegnato", f"{t['descrizione']} · {t['data']}") for t in scheda.termini_assegnati)
        return risposta("Esito della preparazione dell’udienza.", [
            {"type": "client_card", "title": scheda.titolo, "fields": [
                {"label": label, "value": valore} for label, valore in campi if valore]},
            {"type": "actions", "title": "Preparazione udienza", "items": azioni},
        ])

    if scheda.stato in {"completato", "archiviato"}:
        return risposta("La preparazione è già chiusa. Consulta l’esito registrato.")
    revisione = getattr(scheda, "sql_revision", None)
    stato = hashlib.sha256(json.dumps(
        [scheda.to_dict(), revisione, _identita_fascicolo(pratica), app.to_dict()],
        sort_keys=True, ensure_ascii=False,
    ).encode()).hexdigest()

    if conferma:
        if stato != proposta["stato"]:
            return risposta("La preparazione, l’udienza o il fascicolo è cambiato. Riapri la proposta.")
        try:
            if persistent(manager):
                risultato = manager.execute(sid, "esito", proposta["dati"], command_key=proposta["comando"],
                                            expected_revision=revisione, today=oggi)
                effetti = risultato.get("effects", {})
                creati = effetti.get("created", [])
                rinvio_id = effetti.get("rinvio_id")
            else:
                creati = registra_esito(scheda, proposta["dati"], agenda=agenda, fascicoli=fascicoli,
                                        scadenziario=get_scadenziario(), utente=str(utente.id), oggi=oggi)
                manager.salva(scheda)
                current_app.extensions["core_runtime"]["audit"](
                    "udienza.esito", "fascicolo", pratica.id, dettagli=f"{sid}: {scheda.esito}",
                )
                rinvio_id = scheda.id_appuntamento_rinvio
        except (ValueError, PreparazioneConflict, PreparazioneRejected) as exc:
            return risposta(str(exc))
        if rinvio_id:
            azioni.append({"label": "Apri il rinvio in Agenda", "href": f"/agenda/{quote(str(rinvio_id), safe='')}/modifica"})
        esito = "Esito dell’udienza registrato." + (" Seguiti registrati: " + ", ".join(creati) + "." if creati else "")
        return risposta(esito, [{"type": "actions", "title": "Preparazione udienza", "items": azioni}])

    try:
        dati = _intento(parti, oggi)
    except ValueError as exc:
        return risposta(str(exc))
    campi = [("R.G.", pratica.rg_completo), ("Ufficio giudiziario", pratica.tribunale),
             ("Udienza", app.data_ora), ("Esito", ESITI[dati["esito"]]),
             ("Rinvio", " ".join(dati.get(k, "") for k in ("rinvioData", "rinvioOra")).strip()),
             ("Nota del verbale", dati.get("noteVerbale")), ("Azioni", dati.get("azioni"))]
    campi.extend(("Termine assegnato", f"{t['descrizione']} · {t['data']}" + (" · perentorio" if t["perentorio"] else ""))
                 for t in dati["termini"])
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "sid": sid, "stato": stato, "fascicolo": f"ID {pratica.id}", "dati": dati, "comando": str(uuid4()),
    })
    azioni.append({"label": "Conferma esito udienza", "kind": "mutation", "requires_confirmation": True,
                   "prompt": f"Conferma esito udienza {nonce}"})
    return risposta("Verifica l’esito e i seguiti prima di registrarli.", [
        {"type": "client_card", "title": scheda.titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Preparazione udienza", "items": azioni},
    ])
