"""Lettura del piano operativo personale dalla schermata Oggi."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta
from functools import cache
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|consulta|riepiloga)\s+(?:(?:il\s+)?piano(?: operativo| del giorno)?"
    r"|(?:la\s+)?schermata\s+[“\"]?oggi[”\"]?)"
    r"(?:\s+(?:di\s+)?(oggi|domani|dopodomani)|\s+(?:del|per il)\s+(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_ANTEPRIMA = re.compile(
    r"(?:mostra(?:mi)?|calcola|consulta) (?:l['’])?anteprima del piano (?:del giorno )?"
    r"(?:(?:di )?(oggi|domani|dopodomani)|(?:del|per il) (\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}))"
    r"(?: pagina ([1-9]\d{0,4}))?[.!?]?", re.I,
)
_COPERTURA = re.compile(
    r"(?:mostra(?:mi)?|controlla|leggi) (?:la )?(?:copertura|stato) delle fonti (?:di oggi|del piano del giorno)"
    r"(?: (domani|dopodomani)| (?:del|per il) (\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}))?[.!?]?", re.I,
)
_LABEL_FONTI = {
    "agenda": "Agenda", "scadenziario": "Scadenziario", "pec": "PEC",
    "case_presidio": "Presidio fascicoli", "economic": "Economia", "deposit": "Depositi telematici",
    "notification": "Notifiche", "health": "Verifica delle fonti",
}
_PERMESSI_COPERTURA = {"agenda": "agenda.leggi", "scadenziario": "scadenziario.leggi"}
_STATI_FONTE = {
    "complete": "Disponibile", "stale": "Da aggiornare", "unavailable": "Non disponibile", "never": "Non ancora verificata",
}
_STATI_LETTURA = {"ok": "Riuscita", "error": "Errore", "never": "Non ancora eseguita"}

_PRIORITA = {"P0": "Immediata", "P1": "Entro il giorno", "P2": "Questa settimana", "P3": "Organizzativa"}
_STATI = {
    "proposed": "Proposta", "needs_review": "Da confermare", "accepted": "Accettata", "scheduled": "Pianificata",
    "in_progress": "In corso", "completed": "Completata", "delegated": "Delegata", "snoozed": "Rinviata",
    "rejected": "Rifiutata", "obsolete": "Superata",
}
_FONTI_PERMESSO = {
    "pec": "messaggi.leggi", "notification": "messaggi.leggi", "notifiche": "messaggi.leggi",
    "economic": "fatturazione.leggi", "economico": "fatturazione.leggi",
    "deposit": "telematico.leggi", "telematico": "telematico.leggi",
    "case_presidio": "fascicoli.leggi", "documenti": "fascicoli.leggi", "doppioni": "fascicoli.leggi",
}
_PER_PAGINA = 8


def _attivita_visibile(item, utente) -> bool:
    from .fascicolo_accesso import fascicolo_accessibile

    if not item or (item.assigned_user_id and item.assigned_user_id != str(utente.id)):
        return False
    if item.fascicolo_id and (not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(item.fascicolo_id)):
        return False
    tipi = [item.sector, *(prova.source_type for prova in item.evidence)]
    return all(utente.ha_permesso(_FONTI_PERMESSO[tipo]) for tipo in tipi if tipo in _FONTI_PERMESSO)


def _collegamento_interno(href: str) -> bool:
    return bool(re.fullmatch(r"/(?!/)[^\\\r\n]*", href))


def piano_giorno_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    copertura_richiesta = _COPERTURA.fullmatch(question.strip())
    anteprima = _ANTEPRIMA.fullmatch(question.strip())
    if not match and not copertura_richiesta and not anteprima:
        return None

    from flask import current_app, g
    from pct.daily_plan.clock import system_clock
    from pct.formatting import format_date_it, format_datetime_it
    from web.helpers import get_agenda, get_fascicoli
    from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_daily_plan_bridge import (
        ANTEPRIMA_GIORNI_MASSIMI, DAILY_PLAN_READ_PERMISSIONS, build_react_daily_plan_payload, daily_plan_coverage_payload,
    )

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="piano_giorno")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Oggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in DAILY_PLAN_READ_PERMISSIONS) or not getattr(utente, "id", None):
        return risposta("Il profilo attivo non consente di consultare il piano del giorno.")
    if not is_feature_enabled("lex.dailyPlan.enabled", current_app.config):
        return risposta("Il piano del giorno non è attivo per lo studio.")
    lettura = match or anteprima
    relativo, data_richiesta, pagina_raw = lettura.groups() if lettura else (*copertura_richiesta.groups(), None)
    oggi = system_clock().today()
    try:
        if data_richiesta:
            giorno = datetime.strptime(data_richiesta, "%d/%m/%Y").date() if "/" in data_richiesta else date.fromisoformat(data_richiesta)
        else:
            giorno = oggi + timedelta(days={"oggi": 0, "domani": 1, "dopodomani": 2}[(relativo or "oggi").lower()])
    except ValueError:
        return risposta("Indica una data valida per il piano del giorno.")
    if anteprima and not 0 <= (giorno - oggi).days <= ANTEPRIMA_GIORNI_MASSIMI:
        return risposta(f"L’anteprima è disponibile da oggi fino a {ANTEPRIMA_GIORNI_MASSIMI} giorni avanti.")
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri Oggi" if giorno >= oggi else "Apri la giornata corrente",
        "href": "/oggi" + ("?" + urlencode({"date": giorno.isoformat()}) if giorno > oggi else ""),
    }]}
    try:
        piano = build_react_daily_plan_payload(
            target_date=giorno.isoformat(), user_id=str(utente.id), anteprima=bool(anteprima),
        )
    except Exception:
        _LOG.exception("Lettura del piano del giorno non riuscita")
        return risposta("Oggi non ha restituito il piano del giorno.", [fonte])
    data_label = piano.get("data_label") or format_date_it(giorno)
    if copertura_richiesta:
        try:
            ultime_letture = daily_plan_coverage_payload()["fonti"]
        except Exception:
            _LOG.exception("Stato corrente delle fonti di Oggi non disponibile")
            ultime_letture = {}
        rilevate = {riga["source_type"]: riga for riga in piano.get("copertura", [])}
        schede = []
        for tipo, titolo in _LABEL_FONTI.items():
            permesso = _FONTI_PERMESSO.get(tipo) or _PERMESSI_COPERTURA.get(tipo)
            if permesso and not utente.ha_permesso(permesso):
                continue
            riga = rilevate.get(tipo)
            lettura = ultime_letture.get(tipo, {})
            if riga is None and not lettura:
                continue
            campi = [{"label": label, "value": valore} for label, valore in (
                ("Nel piano di questa data", _STATI_FONTE.get(riga["status"], "Stato non disponibile") if riga else ""),
                ("Ultimo esito nello studio", _STATI_LETTURA.get(lettura.get("stato"), "Stato non disponibile") if lettura else ""),
                ("Ultima lettura riuscita", format_datetime_it(lettura.get("ultimo_successo") or (riga or {}).get("last_success_at"))),
            ) if valore]
            schede.append({"type": "client_card", "title": titolo, "fields": campi})
        messaggio = (f"Il piano del {data_label} non è ancora disponibile. Mostro le ultime letture consultabili dello studio."
                     if piano["stato"] == "non_generato" else f"Copertura delle fonti del piano del {data_label}.")
        if not schede:
            messaggio += " Nessuna fonte consultabile dal profilo attivo."
        return risposta(messaggio, [*schede, fonte])
    if piano["stato"] == "non_generato":
        if 0 <= (giorno - oggi).days <= ANTEPRIMA_GIORNI_MASSIMI:
            fonte["items"].insert(0, {
                "label": "Mostra anteprima",
                "prompt": f"Mostra l’anteprima del piano del {giorno.isoformat()}",
            })
        return risposta(f"Il piano del {data_label} non è ancora disponibile.", [fonte])

    globale = accesso_globale_clienti()
    condivisi = set() if globale else clienti_condivisi_con_utente()

    @cache
    def fascicolo_visibile(fid: str) -> bool:
        if not utente.ha_permesso("fascicoli.leggi"):
            return False
        fascicolo = get_fascicoli().get(fid)
        return bool(fascicolo and (not fascicolo.id_cliente or globale or fascicolo.id_cliente in condivisi))

    provvisorio = piano["stato"] == "anteprima"
    blocchi = []
    for attivita in (item for gruppo in piano["sezioni"].values() for item in gruppo):
        permessi = {
            _FONTI_PERMESSO[tipo] for tipo in (attivita["settore"], attivita["fonte_tipo"]) if tipo in _FONTI_PERMESSO
        }
        if any(not utente.ha_permesso(permesso) for permesso in permessi):
            continue
        if attivita["fascicolo_id"] and not fascicolo_visibile(attivita["fascicolo_id"]):
            continue
        url = attivita["apri"]
        blocchi.append({
            "type": "client_card", "title": attivita["titolo"], "subtitle": _PRIORITA.get(attivita["priorita"], ""),
            "url": url if _collegamento_interno(url) else "",
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("ID attività", attivita["id"] if not provvisorio else ""), ("Stato", _STATI.get(attivita["stato"], "")), ("Motivo", attivita["motivo"]),
                ("Scadenza", attivita["scadenza_label"]), ("Fonte", attivita["fonte_label"]),
                ("Fascicolo", attivita["fascicolo"]),
            ) if valore],
            "actions": [] if provvisorio else [{
                "label": "Dettaglio e fonti",
                "prompt": f"Mostra il dettaglio dell’attività di oggi id {attivita['id']}",
            }],
        })
    for impegno in piano["agenda_oggi"]:
        cid = str(impegno.get("id_cliente") or "")
        if cid and not globale and cid not in condivisi:
            continue
        id_appuntamento = impegno.get("id", "")
        appuntamento = get_agenda().get(id_appuntamento) if id_appuntamento else None
        if not appuntamento or (appuntamento.id_cliente and not globale and appuntamento.id_cliente not in condivisi):
            continue
        if appuntamento.id_fascicolo and not fascicolo_visibile(appuntamento.id_fascicolo):
            continue
        blocchi.append({
            "type": "client_card", "title": impegno["titolo"], "subtitle": "Impegno in agenda",
            "url": f"/agenda/{quote(id_appuntamento, safe='')}",
            "fields": [{"label": label, "value": valore} for label, valore in (
                ("Orario", format_datetime_it(impegno.get("data_ora"))), ("Luogo", impegno.get("luogo")),
                ("Responsabile", impegno.get("avvocato")),
            ) if valore],
        })
    copertura = "" if piano["copertura_completa"] else " Alcune fonti del piano non sono disponibili o non sono aggiornate."
    intestazione = f"Anteprima del piano del {data_label}, non salvata." if provvisorio else f"Piano del {data_label}."
    if not blocchi:
        return risposta(f"{intestazione} Nessuna attività visibile.{copertura}", [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(blocchi) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Il piano è disponibile in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    testo = f"{intestazione} Pagina {pagina} di {totale}.{copertura}"
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    if not provvisorio:
        fonte["items"].insert(0, {
            "label": "Controlla la copertura delle fonti",
            "prompt": f"Mostra la copertura delle fonti del piano del giorno del {giorno.isoformat()}",
        })
        fonte["items"].insert(1, {
            "label": "Mostra le attività arretrate",
            "prompt": f"Mostra le attività arretrate del piano del giorno del {giorno.isoformat()}",
        })
    return risposta(testo, [*blocchi[primo:primo + _PER_PAGINA], fonte])



_DETTAGLIO_ATTIVITA = re.compile(
    r"""(?:mostra(?:mi)?|leggi|apri) (?:il dettaglio dell['’]attività|(?:le )?fonti dell['’]attività)"""
    r""" (?:di oggi|del piano del giorno) id ([a-z0-9_-]+)[.!?]?""", re.I,
)


def dettaglio_piano_giorno_http_payload(question: str) -> dict | None:
    match = _DETTAGLIO_ATTIVITA.fullmatch(question.strip())
    if not match:
        return None

    from urllib.parse import unquote
    from flask import current_app, g
    from pct.daily_plan.serializers import item_detail_payload
    from pct.formatting import format_date_it, format_datetime_it
    from web.helpers import get_fascicoli
    from web.services.daily_plan_runtime import repository_for_current_request
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_daily_plan_bridge import DAILY_PLAN_READ_PERMISSIONS, daily_plan_item_sources_payload
    from .fascicolo_accesso import fascicolo_accessibile

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="dettaglio_piano_giorno")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Oggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in DAILY_PLAN_READ_PERMISSIONS):
        return risposta("Il profilo attivo non consente di consultare il piano del giorno.")
    if not is_feature_enabled("lex.dailyPlan.enabled", current_app.config):
        return risposta("Il piano del giorno non è attivo per lo studio.")
    try:
        item = repository_for_current_request().get_item(match[1])
        if not _attivita_visibile(item, utente):
            return risposta("L’attività indicata non fa parte del tuo piano visibile.")
        dettaglio = item_detail_payload(item)
        fonti = daily_plan_item_sources_payload(item.id)
    except Exception:
        _LOG.exception("Dettaglio o fonti di Oggi non disponibili")
        return risposta("Il dettaglio dell’attività non è disponibile.")

    campi = [{"label": label, "value": valore} for label, valore in (
        ("Stato", _STATI.get(dettaglio["stato"])), ("Motivo", dettaglio["motivo"]),
        ("Regola di priorità", dettaglio["spiegazione_priorita"]), ("Scadenza", dettaglio["scadenza_label"]),
        ("Fascicolo", dettaglio["fascicolo"]), ("Assegnata a", dettaglio["assegnato_label"]),
        ("Ultimo aggiornamento", format_datetime_it(dettaglio["stato_aggiornato_il"])),
        ("Rinviata fino al", format_date_it(dettaglio["rinviata_fino_a"])),
        ("Nota", dettaglio["nota_stato"]),
    ) if valore]
    blocchi = [{"type": "client_card", "title": item.title, "subtitle": _PRIORITA.get(item.priority, ""), "fields": campi}]
    numero_fonti = 0
    for fonte in fonti["fonti"]:
        collegamenti = {}
        pdf = None
        for chiave in ("href", "apri_href"):
            href = fonte.get(chiave) or ""
            if not _collegamento_interno(href):
                continue
            caso = re.match(r"/fascicoli/([^/?#]+)", href)
            if caso and (not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(unquote(caso[1]))):
                continue
            documento = re.fullmatch(r"/fascicoli/([^/?#]+)/documenti/([^/?#]+)/visualizza", href)
            if documento:
                fascicolo = get_fascicoli().get(unquote(documento[1]))
                originale = next((doc for doc in fascicolo.documenti if doc.id == unquote(documento[2])
                                  and not doc.eliminato_il), None) if fascicolo else None
                if originale is None:
                    continue
                if (chiave == "href" and fonte.get("verificata") and originale.nome.casefold().endswith(".pdf")
                        and re.fullmatch(r"[a-zA-Z0-9_-]+", documento[1]) and re.fullmatch(r"[a-zA-Z0-9_-]+", documento[2])):
                    pdf = {"type": "sentenza_pdf", "title": originale.nome, "href": href}
            collegamenti[chiave] = href
        if not collegamenti and any(fonte.get(k) for k in ("href", "apri_href")):
            continue
        numero_fonti += 1
        dati_fonte = [{"label": voce["etichetta"], "value": voce["valore"]} for voce in fonte.get("dettagli", [])]
        if fonte.get("rilevata_il"):
            dati_fonte.append({"label": "Rilevata il", "value": format_datetime_it(fonte["rilevata_il"])})
        if fonte.get("nota"):
            dati_fonte.append({"label": "Nota", "value": fonte["nota"]})
        href = collegamenti.get("href", "")
        azioni = [{"label": "Apri la fonte", "href": href}] if href else []
        if apri := collegamenti.get("apri_href"):
            if apri != href:
                azioni.append({"label": "Apri la scheda collegata", "href": apri})
        blocchi.append({
            "type": "client_card", "title": fonte["etichetta"], "subtitle": "Fonte",
            "fields": dati_fonte, "actions": azioni,
        })
        if pdf:
            blocchi.append(pdf)
    if not numero_fonti:
        return risposta("Per questa attività non risulta una fonte consultabile dal profilo attivo.", blocchi)
    return risposta(f"Fonti disponibili per l’attività selezionata: {numero_fonti}.", blocchi)


_AZIONE = re.compile(
    r"""(accetta|avvia|completa|rifiuta|rinvia|delega) (?:l['’])?attività (?:di oggi|del piano del giorno) id ([a-z0-9_-]+)"""
    r"""(?:\s+fino al (\d{4}-\d{2}-\d{2})|\s+all['’]utente id ([a-z0-9_-]+)|\s+motivo ["«“]([^"»”\n]+)["»”])?[.!?]?""",
    re.I,
)
_PROPOSTA = re.compile(
    r"""proponi (?:un[ao]? )?(compito|scadenza|appuntamento|bozza PEC) (?:per|da) (?:l['’])?attività (?:di oggi|del piano del giorno) id ([a-z0-9_-]+)"""
    r"""(?:\s+il (\d{4}-\d{2}-\d{2})(?: alle (\d{2}:\d{2}))?)?(?:\s+titolo ["«“]([^"»”\n]+)["»”])?(?:\s+descrizione ["«“]([^"»”\n]+)["»”])?[.!?]?""",
    re.I,
)
_PROPOSTE = {
    "compito": "create_task", "scadenza": "create_deadline",
    "appuntamento": "create_calendar_proposal", "bozza pec": "create_pec_draft",
}
_ETICHETTE_PROPOSTA = {
    "create_task": "Compito", "create_deadline": "Scadenza",
    "create_calendar_proposal": "Proposta di agenda", "create_pec_draft": "Bozza PEC",
}
_CONFERMA = re.compile(r"conferma stato attività oggi ([a-f0-9]{24})", re.I)
_COMANDI = {"accetta": "accept", "avvia": "start", "completa": "complete",
            "rifiuta": "reject", "rinvia": "snooze", "delega": "delegate"}
_AMBITO = "stato_attivita_piano_giorno"


def azione_piano_giorno_http_payload(question: str) -> dict | None:
    testo = question.strip()
    comando, conferma = _AZIONE.fullmatch(testo), _CONFERMA.fullmatch(testo)
    richiesta_proposta = _PROPOSTA.fullmatch(testo)
    if not comando and not conferma and not richiesta_proposta:
        return None

    from flask import current_app, g, session
    from pct.daily_plan.clock import system_clock
    from pct.daily_plan.repository import InvalidStatusTransition
    from web.blueprints.api_v1_daily_plan import WRITE_PERMISSIONS, _actor_label, _audit
    from web.helpers import get_utenti
    from web.services.daily_plan_runtime import repository_for_current_request
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_daily_plan_bridge import (
        STATUS_ACTIONS, apply_daily_plan_status_action, create_daily_plan_domain_proposal,
    )

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="azione_piano_giorno")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Oggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in WRITE_PERMISSIONS):
        return risposta("Il profilo attivo non consente di aggiornare le attività del piano.")
    if not is_feature_enabled("lex.dailyPlan.enabled", current_app.config):
        return risposta("Il piano del giorno non è attivo per lo studio.")
    identita = {"studio": session.get("tenant_slug"), "utente": str(utente.id)}
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri l’attività.")
            item_id, azione, params = proposta["id"], proposta["azione"], proposta["params"]
        elif richiesta_proposta:
            tipo, item_id, giorno, ora, titolo, descrizione = richiesta_proposta.groups()
            azione = _PROPOSTE[tipo.casefold()]
            params = {}
            if titolo and titolo.strip():
                params["titolo"] = titolo.strip()
            if descrizione and descrizione.strip():
                params["descrizione"] = descrizione.strip()
            if giorno:
                try:
                    date.fromisoformat(giorno)
                    if azione == "create_calendar_proposal" and ora:
                        datetime.strptime(ora, "%H:%M")
                        params["data_ora"] = f"{giorno}T{ora}:00"
                    elif azione == "create_deadline" and not ora:
                        params["data_scadenza"] = giorno
                    else:
                        return risposta("Per la scadenza indica la data. Per l’appuntamento indica data e ora. Compiti e bozze PEC non richiedono una data.")
                except ValueError:
                    return risposta("Indica una data e un orario validi.")
        else:
            verbo, item_id, data, delegato, nota = comando.groups()
            azione = _COMANDI[verbo.casefold()]
            params = {}
            if bool(data) != (azione == "snooze") or bool(delegato) != (azione == "delegate") or (nota and azione != "reject"):
                return risposta("Indica la data per il rinvio, l’ID dell’utente per la delega o il motivo facoltativo per il rifiuto.")
            if data:
                try:
                    if date.fromisoformat(data) <= system_clock().today():
                        return risposta("Indica una data futura per rinviare l’attività.")
                except ValueError:
                    return risposta("Indica una data valida per rinviare l’attività.")
                params["fino_a"] = data
            if delegato:
                params["user_id"] = delegato
            if nota:
                params["motivo"] = nota.strip()

        applicativa = azione in _ETICHETTE_PROPOSTA
        if applicativa and not all(is_feature_enabled(flag, current_app.config) for flag in (
            "lex.dailyPlan.writeProposals", "lex.workflowAgents.enabled",
        )):
            return risposta("Le proposte applicative dal piano del giorno non sono attive nello studio.")
        item = repository_for_current_request().get_item(item_id)
        if not _attivita_visibile(item, utente):
            return risposta("L’attività indicata non fa parte del tuo piano visibile.")
        if "user_id" in params:
            destinatario = get_utenti().get(params["user_id"])
            if not destinatario or not destinatario.attivo:
                return risposta("L’utente indicato non è attivo nello studio.")

        if azione == "create_deadline":
            valore = params.get("data_scadenza") or str(item.due_at or "")[:10]
            try:
                params["data_scadenza"] = date.fromisoformat(valore).isoformat()
            except ValueError:
                return risposta("Indica la data della scadenza nel formato AAAA-MM-GG.")
        if azione == "create_calendar_proposal":
            valore = params.get("data_ora") or str(item.scheduled_start or "")
            try:
                inizio = datetime.fromisoformat(valore)
                if "T" not in valore and " " not in valore:
                    raise ValueError
                params["data_ora"] = inizio.isoformat()
            except ValueError:
                return risposta("Indica data e ora dell’appuntamento, per esempio «il 2027-01-15 alle 10:30».")
        revisione = [item.status, item.status_updated_at, item.updated_at, item.assigned_user_id]
        if conferma:
            if proposta["revisione"] != revisione:
                return risposta("L’attività è cambiata. Riapri la proposta.")
            percorso.unlink()
            if applicativa:
                result = create_daily_plan_domain_proposal(item_id=item_id, action=azione, params=params, actor=_actor_label())
                _audit(f"daily_plan.proposta.{azione}", item_id, result["proposal_id"])
                return risposta("Proposta registrata e in attesa di approvazione.", [
                    {"type": "client_card", "title": _ETICHETTE_PROPOSTA[azione], "fields": [
                        {"label": "ID proposta", "value": result["proposal_id"]},
                    ]},
                    {"type": "actions", "title": "Workflow Agents", "items": [
                        {"label": "Apri la coda approvazioni", "href": "/workflow-agents/approvals"},
                    ]},
                ])
            result = apply_daily_plan_status_action(
                item_id=item_id, action=azione, params=params, actor=_actor_label(),
                idempotency_key=f"lex-azione-oggi-{conferma[1].casefold()}", revisione_attesa=revisione,
            )
            _audit(f"daily_plan.{azione}", item_id)
            return risposta(f"Stato registrato nel piano del giorno: {_STATI[result['attivita']['stato']]}.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            **identita, "creato": time.time(), "id": item_id, "azione": azione, "params": params, "revisione": revisione,
        })
        campi = [{"label": "Proposta", "value": _ETICHETTE_PROPOSTA[azione]}] if applicativa else [
            {"label": "Stato proposto", "value": _STATI[STATUS_ACTIONS[azione]]},
        ]
        campi.extend({"label": label, "value": params[chiave]} for chiave, label in (
            ("fino_a", "Rinviata fino al"), ("user_id", "ID delegato"), ("motivo", "Motivo"),
            ("data_scadenza", "Data scadenza"), ("data_ora", "Data e ora"),
            ("titolo", "Titolo della proposta"), ("descrizione", "Descrizione"),
        ) if chiave in params)
        messaggio = ("Controlla i dati e conferma l’inserimento nella coda approvazioni." if applicativa
                     else "Controlla i dati e conferma l’aggiornamento dell’attività del piano.")
        return risposta(messaggio, [
            {"type": "client_card", "title": item.title, "fields": campi},
            {"type": "actions", "title": "Oggi", "items": [{
                "label": "Conferma invio in approvazione" if applicativa else "Conferma stato attività",
                "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma stato attività oggi {nonce}",
            }]},
        ])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri l’attività.")
    except InvalidStatusTransition as exc:
        return risposta(str(exc))
    except Exception:
        _LOG.exception("Aggiornamento attività Oggi tramite Lex non riuscito")
        return risposta("L’aggiornamento non è stato confermato. Controlla la pagina Oggi.")

_AGGIORNA_PIANO = re.compile(
    r"(aggiorna|ricostruisci) (?:il )?piano (?:del giorno|di oggi)"
    r"(?: (domani|dopodomani)| (?:del|per il) (\d{4}-\d{2}-\d{2}))?[.!?]?", re.I,
)
_STATO_AGGIORNAMENTO = re.compile(
    r"(?:mostra(?:mi)?|controlla|leggi) (?:lo )?stato dell[’']aggiornamento (?:di oggi|del piano del giorno) id ([a-z0-9_-]+)[.!?]?", re.I,
)


def aggiornamento_piano_giorno_http_payload(question: str) -> dict | None:
    testo = question.strip()
    aggiorna = _AGGIORNA_PIANO.fullmatch(testo)
    stato = _STATO_AGGIORNAMENTO.fullmatch(testo)
    if not aggiorna and not stato:
        return None

    from flask import current_app, g
    from pct.daily_plan.clock import system_clock
    from pct.formatting import format_date_it, format_datetime_it
    from web.blueprints.api_v1_daily_plan import ADMIN_PERMISSION, WRITE_PERMISSIONS, richiedi_aggiornamento_piano
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_daily_plan_bridge import (
        DAILY_PLAN_READ_PERMISSIONS, DailyPlanRefreshJobNotFound, daily_plan_refresh_status_payload,
    )

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="aggiornamento_piano_giorno")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Oggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    permessi = WRITE_PERMISSIONS if aggiorna else DAILY_PLAN_READ_PERMISSIONS
    if not utente or not all(utente.ha_permesso(p) for p in permessi):
        return risposta("Il profilo attivo non consente questa operazione sul piano del giorno.")
    if not is_feature_enabled("lex.dailyPlan.enabled", current_app.config):
        return risposta("Il piano del giorno non è attivo per lo studio.")
    try:
        if aggiorna:
            verbo, relativo, data = aggiorna.groups()
            modo = "full" if verbo.casefold() == "ricostruisci" else "incremental"
            if modo == "full" and not utente.ha_permesso(ADMIN_PERMISSION):
                return risposta("La ricostruzione completa richiede un profilo di amministrazione dello studio.")
            oggi = system_clock().today()
            try:
                giorno = date.fromisoformat(data) if data else oggi + timedelta(days={None: 0, "domani": 1, "dopodomani": 2}[relativo.casefold() if relativo else None])
            except ValueError:
                return risposta("Indica una data valida per il piano.")
            if giorno < oggi:
                return risposta("La data del piano non può essere precedente a oggi.")
            esito = richiedi_aggiornamento_piano(mode=modo, target_date=giorno.isoformat())
        else:
            esito = daily_plan_refresh_status_payload(stato[1])
    except DailyPlanRefreshJobNotFound:
        return risposta("Aggiornamento non trovato nello studio corrente.")
    except Exception:
        _LOG.exception("Aggiornamento del piano tramite Lex non riuscito")
        return risposta("L’operazione non è stata confermata. Controlla la pagina Oggi.")

    job_id = esito.get("job_id", "")
    campi = [{"label": label, "value": valore} for label, valore in (
        ("ID aggiornamento", job_id), ("Data del piano", format_date_it(esito.get("data"))),
        ("Avviato il", format_datetime_it(esito.get("iniziato_il"))),
        ("Concluso il", format_datetime_it(esito.get("concluso_il"))),
        ("Attività registrate", (esito.get("report") or {}).get("items_written")),
    ) if valore is not None and valore != ""]
    azioni = [{"label": "Apri Oggi", "href": "/oggi" + ("?" + urlencode({"date": esito["data"]}) if esito.get("data") else "")}]
    if job_id and esito.get("stato") not in {"done", "failed"}:
        azioni.insert(0, {"label": "Controlla aggiornamento",
                         "prompt": f"Mostra lo stato dell’aggiornamento di oggi id {job_id}"})
    if aggiorna and job_id and esito.get("stato") == "failed":
        azioni.insert(0, {"label": "Mostra l’esito registrato",
                         "prompt": f"Mostra lo stato dell’aggiornamento di oggi id {job_id}"})
    return risposta(esito["messaggio"], [
        {"type": "client_card", "title": "Aggiornamento del piano", "fields": campi},
        {"type": "actions", "title": "Oggi", "items": azioni},
    ])

_ARRETRATO = re.compile(
    r"(?:mostra(?:mi)?|elenca(?:mi)?|leggi|consulta) (?:le )?(?:attività arretrate|l['’]arretrato|arretrato)"
    r" (?:di oggi|del piano del giorno)(?: del (\d{4}-\d{2}-\d{2}))?"
    r"(?: da ([Pp][0-3]:\d+:[a-zA-Z0-9_-]+))?[.!?]?", re.I,
)


def arretrato_piano_giorno_http_payload(question: str) -> dict | None:
    match = _ARRETRATO.fullmatch(question.strip())
    if not match:
        return None

    from flask import current_app, g
    from pct.daily_plan.clock import system_clock
    from pct.formatting import format_date_it
    from web.services.daily_plan_runtime import repository_for_current_request
    from web.services.feature_flags import is_feature_enabled
    from web.services.react_daily_plan_bridge import DAILY_PLAN_READ_PERMISSIONS

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="arretrato_piano_giorno")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Oggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not getattr(utente, "id", None) or not all(utente.ha_permesso(p) for p in DAILY_PLAN_READ_PERMISSIONS):
        return risposta("Il profilo attivo non consente di consultare l’arretrato del piano.")
    if not is_feature_enabled("lex.dailyPlan.enabled", current_app.config):
        return risposta("Il piano del giorno non è attivo per lo studio.")
    try:
        giorno = date.fromisoformat(match[1]) if match[1] else system_clock().today()
    except ValueError:
        return risposta("Indica una data valida per l’arretrato.")
    target = giorno.isoformat()
    cursore = match[2] or ""
    if cursore:
        cursore = cursore[:2].upper() + cursore[2:]
    try:
        pagina = repository_for_current_request().list_backlog_page(
            target, assigned_user_id=str(utente.id), cursor=cursore, limit=_PER_PAGINA,
        )
        visibili = [voce for voce in pagina["items"] if _attivita_visibile(voce, utente)]
    except Exception:
        _LOG.exception("Lettura arretrato del piano non riuscita")
        return risposta("L’arretrato del piano non è disponibile.")
    blocchi = []
    for voce in visibili:
        campi = [{"label": label, "value": valore} for label, valore in (
            ("ID attività", voce.id), ("Stato", _STATI.get(voce.status)),
            ("Motivo", voce.reason), ("Scadenza", format_date_it(voce.due_at)),
            ("Fascicolo", voce.fascicolo_label),
        ) if valore]
        blocchi.append({
            "type": "client_card", "title": voce.title, "subtitle": _PRIORITA.get(voce.priority, ""),
            "fields": campi, "actions": [{
                "label": "Dettaglio e fonti",
                "prompt": f"Mostra il dettaglio dell’attività del piano del giorno id {voce.id}",
            }],
        })
    azioni = [{"label": "Apri Oggi", "href": "/oggi?" + urlencode({"date": target})}]
    if prossimo := pagina.get("next_cursor"):
        azioni.insert(0, {"label": "Altre attività arretrate",
                         "prompt": f"Mostra le attività arretrate del piano del giorno del {target} da {prossimo}"})
    blocchi.append({"type": "actions", "title": "Arretrato", "items": azioni})
    messaggio = f"Attività arretrate del piano del {format_date_it(giorno)}."
    if not visibili:
        messaggio += " Nessuna attività consultabile in questa pagina."
    return risposta(messaggio, blocchi)
