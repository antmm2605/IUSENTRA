"""Lettura e aggiornamento confermato dei passi della preparazione."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from urllib.parse import quote
from uuid import uuid4

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "passi_udienza"
_RICHIESTA = re.compile(
    r"(mostra|leggi|aggiorna|modifica|archivia|elimina) (?:la )?preparazione (?:dell['’])?udienza ID ([a-z0-9_-]+)"
    r"(?: del fascicolo (.+?))?[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma aggiornamento preparazione udienza ([a-f0-9]{24})", re.I)
_CAMPI = {
    "nota quadro": ("step1_note", "Nota del quadro"), "tipo": ("tipo_udienza", "Tipo udienza"),
    "note strategia": ("note_preparazione", "Note strategia"), "argomenti": ("argomenti_principali", "Argomenti"),
    "richieste": ("richieste_giudice", "Richieste al giudice"), "eccezioni": ("eccezioni_da_sollevare", "Eccezioni"),
    "verbale preparazione": ("verbale_preparazione", "Verbale di preparazione"),
    "firma pronta": ("precheck_firma_ok", "Firma pronta"), "documenti pronti": ("precheck_docs_pronti", "Documenti pronti"),
    "cliente avvisato": ("precheck_cliente_notificato", "Cliente avvisato"),
    "trasporto pronto": ("precheck_trasporto_ok", "Trasporto o collegamento pronto"),
    "note partenza": ("precheck_note", "Note prima di uscire"),
}


def _si_no(valore):
    from pct.template_atti_lex_service import normalize_text
    chiave = normalize_text(valore)
    if chiave not in {"si", "no"}:
        raise ValueError("Indica «sì» o «no» per la verifica.")
    return chiave == "si"


def _intento(parti, scheda):
    from pct.template_atti_lex_service import normalize_text
    from pct.udienze.preparazione import STATI_DOCUMENTO
    from pct.udienze.tipi import TIPI

    primo = parti[0] if parti else ""
    if primo.casefold().startswith("aggiungi documento ") and len(parti) == 1:
        nome = primo[len("aggiungi documento "):].strip(' «»“”"')
        return "documento-extra", {"etichetta": nome}, [("Documento da aggiungere", nome)]
    if documento := re.fullmatch(r"documento ([1-9]\d*) (.+)", primo, re.I):
        if len(parti) != 1 or int(documento[1]) > len(scheda.checklist_documenti):
            raise ValueError("Indica il numero di un solo documento nella checklist.")
        stato = normalize_text(documento[2])
        codice = next((k for k, label in STATI_DOCUMENTO.items() if stato in {normalize_text(k), normalize_text(label)}), "")
        if not codice:
            raise ValueError("Indica «da preparare», «pronto» o «non serve».")
        indice = int(documento[1]) - 1
        return "documento", {"indice": indice, "stato": codice}, [
            ("Documento", scheda.checklist_documenti[indice].get("label")), ("Stato proposto", STATI_DOCUMENTO[codice]),
        ]
    if verifica := re.fullmatch(r"verifica (\S+) (.+)", primo, re.I):
        if len(parti) != 1:
            raise ValueError("Indica una sola verifica alla volta.")
        fatta = _si_no(verifica[2])
        return "verifica", {"id": verifica[1], "fatta": fatta}, [("Verifica", verifica[1]), ("Completata", "Sì" if fatta else "No")]
    passo = re.fullmatch(r"passo ([1-4])", primo, re.I)
    if not passo:
        raise ValueError("Indica un passo da 1 a 4, un documento della checklist o una verifica.")
    dati, descrizioni = {}, [("Passo", passo[1])]
    conferma = False
    campi_visti = set()
    for parte in parti[1:]:
        nome = next((chiave for chiave in (*_CAMPI, "conferma passo")
                     if parte.casefold().startswith(chiave + " ")), "")
        valore = parte[len(nome):].strip()
        if not nome or nome in campi_visti or not valore:
            raise ValueError("Indica ogni campo del passo una sola volta.")
        campi_visti.add(nome)
        if nome == "conferma passo":
            conferma = _si_no(valore)
            descrizioni.append(("Segna il passo come completato", "Sì" if conferma else "No"))
            continue
        campo, etichetta = _CAMPI[nome]
        if campo == "tipo_udienza":
            chiave = normalize_text(valore)
            valore = next((k for k, d in TIPI.items() if chiave in {normalize_text(k), normalize_text(d.get("etichetta"))}), "")
            if not valore:
                raise ValueError("Tipo di udienza non riconosciuto.")
        elif campo.startswith("precheck_") and campo != "precheck_note":
            valore = _si_no(valore)
        dati[campo] = valore
        descrizioni.append((etichetta, ("Sì" if valore else "No") if isinstance(valore, bool) else valore))
    if not dati and not conferma:
        raise ValueError("Indica un campo da salvare o aggiungi «conferma passo sì».")
    return "passo", {"passo": int(passo[1]), "campi": dati, "conferma": conferma}, descrizioni


def passi_udienza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    comando, *parti = re.split(r"\s*;\s*", testo)
    domanda = _RICHIESTA.fullmatch(comando)
    if not (conferma or domanda):
        return None

    from copy import deepcopy
    from flask import g, session
    from pct.ora_italiana import oggi_roma
    from pct.udienze.preparazione import STATI_DOCUMENTO, passi
    from pct.udienze.repository import PreparazioneRejected
    from pct.udienze.tipi import TIPI
    from web.helpers import get_fascicoli, get_wizard_pro
    from web.services.preparazione_udienza_commands import apply_command
    from web.services.preparazione_udienza_http_commands import persistent
    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="passi_udienza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preparazione udienza IUSENTRA", "renderer_blocks": blocchi}
        return payload

    scrive = bool(conferma or domanda[1].casefold() in {"aggiorna", "modifica", "archivia", "elimina"})
    utente = g.get("utente_corrente")
    permessi = ("agenda.leggi", "fascicoli.leggi") + (("agenda.scrivi",) if scrive else ())
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente questa operazione sulla preparazione dell’udienza.")
    studio = session.get("tenant_slug")
    manager, fascicoli = get_wizard_pro(), get_fascicoli()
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
        riferimento, contesto = f"ID {proposta['fascicolo']}", ""
    else:
        sid = domanda[2]
        riferimento, contesto = (domanda[3] or "").strip(' «»“”"'), fascicolo_id
    scheda = manager.carica(sid)
    if not scheda:
        return risposta("Non ho trovato una preparazione visibile con questo riferimento.")
    if not (riferimento or contesto):
        riferimento = f"ID {scheda.id_fascicolo}"
    candidati = fascicoli_per_riferimento(fascicoli, riferimento, contesto)
    if len(candidati) != 1 or candidati[0].id != scheda.id_fascicolo:
        return risposta("La preparazione non è visibile con questo fascicolo e ufficio giudiziario.")
    pratica = candidati[0]
    if getattr(scheda, "reference_issue", ""):
        return risposta(scheda.reference_issue)
    passo_corrente = 5 if scheda.stato == "completato" else max(1, min(int(scheda.step_corrente or 1), 5))
    azioni = [{"label": "Apri la preparazione", "href": f"/wizard-pro/{quote(sid, safe='')}/step/{passo_corrente}"}]
    campi = [("ID preparazione", sid), ("R.G.", pratica.rg_completo), ("Ufficio giudiziario", pratica.tribunale)]

    if not scrive:
        campi.extend((p["titolo"], "Completato" if p["fatto"] else "Da completare") for p in passi(scheda))
        campi.extend((label, ("Sì" if getattr(scheda, campo) else "No")
                      if isinstance(getattr(scheda, campo), bool) else getattr(scheda, campo))
                     for campo, label in _CAMPI.values())
        campi.extend((f"Documento {i}", f"{d.get('label', '')} · {STATI_DOCUMENTO.get(d.get('stato'), 'Da preparare')}")
                     for i, d in enumerate(scheda.checklist_documenti, 1))
        campi.extend((f"Verifica {v[0]}", "Completata" if (scheda.verifiche_tipo or {}).get(v[0]) else "Da completare")
                     for v in TIPI.get(scheda.tipo_udienza, {}).get("verifiche", []))
        messaggio = "Passi della preparazione dell’udienza."
    else:
        operazione_richiesta = proposta["operazione"] if conferma else domanda[1].casefold()
        if operazione_richiesta == "archivia" and scheda.stato == "archiviato":
            return risposta("La preparazione è già archiviata.")
        if operazione_richiesta not in {"archivia", "elimina"} and scheda.stato in {"archiviato", "completato"}:
            return risposta("La preparazione è già chiusa.")
        versione = getattr(scheda, "sql_revision", None)
        revisione = hashlib.sha256(json.dumps(
            [scheda.to_dict(), versione, _identita_fascicolo(pratica)], sort_keys=True, ensure_ascii=False,
        ).encode()).hexdigest()
        oggi = oggi_roma()
        if conferma:
            if revisione != proposta["revisione"]:
                return risposta("La preparazione o il fascicolo è cambiato. Riapri la proposta.")
            try:
                operazione, intento = proposta["operazione"], proposta["intento"]
                if persistent(manager):
                    risultato = manager.execute(sid, operazione, intento, command_key=proposta["comando"],
                                                expected_revision=versione, today=oggi)
                    prossimo = risultato["record"].get("step_corrente", passo_corrente)
                elif operazione == "elimina":
                    manager.elimina(sid)
                    prossimo = 1
                else:
                    apply_command(None, scheda, operazione, intento, tenant=studio, actor=str(utente.id), today=oggi)
                    manager.salva(scheda)
                    prossimo = scheda.step_corrente
            except (ValueError, PreparazioneRejected) as exc:
                return risposta(str(exc))
            if operazione in {"archivia", "elimina"}:
                messaggio = "Preparazione dell’udienza archiviata." if operazione == "archivia" else "Preparazione dell’udienza eliminata."
                return risposta(messaggio, [{"type": "actions", "title": "Preparazione udienza", "items": [{
                    "label": "Apri le preparazioni", "href": "/wizard-pro/",
                }]}])
            azioni[0]["href"] = f"/wizard-pro/{quote(sid, safe='')}/step/{max(1, min(int(prossimo or 1), 5))}"
            return risposta("Preparazione dell’udienza aggiornata.", [
                {"type": "actions", "title": "Preparazione udienza", "items": azioni},
            ])
        try:
            if operazione_richiesta in {"archivia", "elimina"}:
                if parti:
                    raise ValueError("Indica solo la preparazione da archiviare o eliminare.")
                operazione, intento = operazione_richiesta, {}
                variazioni = [("Operazione", "Archiviazione" if operazione == "archivia" else "Eliminazione"),
                              ("Stato registrato", scheda.stato)]
            else:
                operazione, intento, variazioni = _intento(parti, scheda)
            apply_command(None, deepcopy(scheda), operazione, intento, tenant=studio, actor=str(utente.id), today=oggi)
        except ValueError as exc:
            return risposta(str(exc))
        campi.extend(variazioni)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": time.time(),
            "sid": sid, "fascicolo": pratica.id, "revisione": revisione, "comando": str(uuid4()),
            "operazione": operazione, "intento": intento,
        })
        etichetta = {"archivia": "Conferma archiviazione", "elimina": "Conferma eliminazione"}.get(
            operazione, "Conferma aggiornamento preparazione udienza",
        )
        azioni.append({"label": etichetta, "kind": "mutation", "requires_confirmation": True,
                       "prompt": f"Conferma aggiornamento preparazione udienza {nonce}"})
        messaggio = {
            "archivia": "Verifica quale preparazione archiviare.",
            "elimina": "Verifica quale preparazione eliminare prima di confermare la rimozione.",
        }.get(operazione, "Verifica le modifiche alla preparazione prima di salvarle.")

    return risposta(messaggio, [
        {"type": "client_card", "title": scheda.titolo, "fields": [
            {"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Preparazione udienza", "items": azioni},
    ])


_ELENCO = re.compile(
    r"(?:elenca|mostra) (?:le )?preparazioni (?:d['’])?udienza"
    r"(?: (in corso|concluse|archiviate|tutte))?"
    r"(?: del fascicolo (?!pagina\b)(.+?))?(?: pagina ([1-9]\d{0,4}))?[.!?]?", re.I,
)


def elenco_preparazioni_udienza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _ELENCO.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import g
    from pct.udienze.preparazione import ESITI, stato_etichetta
    from web.helpers import get_agenda, get_fascicoli, get_wizard_pro
    from .fascicolo_accesso import fascicolo_accessibile

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="elenco_preparazioni_udienza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Preparazione udienza IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("agenda.leggi", "fascicoli.leggi")):
        return risposta("Il profilo attivo non consente di consultare le preparazioni d’udienza.")
    stato, riferimento, pagina = richiesta.groups()
    pagina = int(pagina or 1)
    stato = {"in corso": "in_corso", "concluse": "completato", "archiviate": "archiviato"}.get((stato or "").casefold())
    manager, fascicoli = get_wizard_pro(), get_fascicoli()
    if riferimento or fascicolo_id:
        candidati = fascicoli_per_riferimento(fascicoli, (riferimento or "").strip(' «»“”"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il R.G. con l’ufficio giudiziario.")
        fascicolo_id = candidati[0].id
    voci = manager.lista_per_fascicolo(fascicolo_id) if fascicolo_id else manager.lista()
    voci = [s for s in voci if (not stato or s.stato == stato)
            and not getattr(s, "reference_issue", "") and fascicolo_accessibile(s.id_fascicolo)]
    voci.sort(key=lambda s: (s.modificato_il or s.creato_il, s.id), reverse=True)
    if not voci:
        return risposta("Non risultano preparazioni d’udienza visibili con questi filtri.")
    per_pagina = 8
    pagine = (len(voci) + per_pagina - 1) // per_pagina
    if pagina > pagine:
        if pagine == 1:
            return risposta("Le preparazioni sono disponibili in una sola pagina.")
        return risposta(f"Le preparazioni sono disponibili in {pagine} pagine.")
    agenda = get_agenda()
    blocchi = []
    for scheda in voci[(pagina - 1) * per_pagina:pagina * per_pagina]:
        pratica = fascicoli.get(scheda.id_fascicolo)
        if not pratica:
            continue
        evento = agenda.get(scheda.id_appuntamento) if scheda.id_appuntamento else None
        passo = 5 if scheda.stato == "completato" else max(1, min(int(scheda.step_corrente or 1), 5))
        campi = [("ID preparazione", scheda.id), ("R.G.", pratica.rg_completo),
                 ("Ufficio giudiziario", pratica.tribunale), ("Fascicolo", pratica.titolo),
                 ("Udienza", getattr(evento, "data_ora", "")),
                 ("Stato", "Archiviata" if scheda.stato == "archiviato" else stato_etichetta(scheda)),
                 ("Esito", ESITI.get(scheda.esito, ""))]
        blocchi.append({
            "type": "client_card", "title": scheda.titolo,
            "url": f"/wizard-pro/{quote(str(scheda.id), safe='')}/step/{passo}",
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
        })
    conteggio = "1 preparazione visibile" if len(voci) == 1 else f"{len(voci)} preparazioni visibili"
    return risposta(f"{conteggio}. Pagina {pagina} di {pagine}.", blocchi)
