"""Preparazione dello spostamento o del cambio di stato di un appuntamento."""
from __future__ import annotations

import json
import re
import secrets
import time as orologio
from datetime import date, datetime, time
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:sposta|rinvia|riprogramma)\s+(?:(?:il\s+|l['’]))?appuntamento\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s+(?:al|alla data del)\s+"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?:\s+(?:alle|ore)\s+(\d{1,2}:\d{2}))?\s*[.!?]?\s*$",
    re.I,
)

_STATO = re.compile(
    r"\s*(conferma|annulla|completa|riapri|segna come rinviato)\s+(?:(?:il\s+|l['’]))?appuntamento\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s*[.!?]?\s*$", re.I,
)
_STATI = {
    "conferma": ("CONFERMATO", "Confermato"),
    "annulla": ("ANNULLATO", "Annullato"),
    "completa": ("COMPLETATO", "Completato"),
    "riapri": ("PROGRAMMATO", "Programmato"),
    "segna come rinviato": ("RINVIATO", "Rinviato"),
}


_MODIFICA = re.compile(
    r"\s*(?:modifica|aggiorna)\s+(?:il\s+|l['’])?appuntamento\s+"
    r"([^;]+?)(?:\s+(?:del fascicolo|della pratica)\s+([^;]+?))?\s*;\s*(.+)", re.I,
)
_ELIMINA = re.compile(
    r"\s*(?:elimina|cancella)\s+(?:il\s+|l['’])?appuntamento\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?[.!?]?", re.I,
)
_CAMPI_MODIFICA = {
    "titolo": ("titolo", "Titolo"), "luogo": ("luogo", "Luogo"), "durata": ("durata_minuti", "Durata"),
    "tipo": ("tipo", "Tipo"), "avvocato": ("avvocato", "Avvocato"), "note": ("note", "Note"),
    "promemoria": ("reminder_minuti", "Promemoria"),
}

_CONFERMA = re.compile(r"conferma (spostamento|stato|modifica|eliminazione) appuntamento ([a-f0-9]{24})", re.I)
_AMBITO = "aggiornamento_appuntamento"


def gestisci_appuntamento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    cambio = _STATO.fullmatch(question)
    conferma = _CONFERMA.fullmatch(question.strip().rstrip(".!?"))
    modifica = _MODIFICA.fullmatch(question)
    elimina = _ELIMINA.fullmatch(question)
    if not (match or cambio or conferma or modifica or elimina):
        return None

    from flask import current_app, g, session
    from pct.agenda import StatoAppuntamento, TipoAppuntamento, _dt_utc
    from pct.agenda_sql_writer import AgendaConflict
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_agenda, get_fascicoli
    from web.services.agenda_accesso import appuntamento_visibile
    from .http_completa_scadenza import _identita_fascicolo
    from .agenda_collegamenti import prepara_collegamenti, verifica_collegamenti

    azione = conferma[1].casefold() if conferma else (
        "stato" if cambio else "modifica" if modifica else "eliminazione" if elimina else "spostamento"
    )
    query_type = {"stato": "stato_appuntamento", "modifica": "modifica_appuntamento",
                  "eliminazione": "elimina_appuntamento", "spostamento": "sposta_appuntamento"}[azione]

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type=query_type)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Agenda IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    permessi = ("agenda.leggi", "agenda.elimina" if azione == "eliminazione" else "agenda.scrivi")
    if not utente or not all(utente.ha_permesso(permesso) for permesso in permessi):
        return risposta("Il profilo attivo non consente di modificare appuntamenti.")

    agenda = get_agenda()
    studio = session.get("tenant_slug")

    def prepara(appuntamento, pratica, valori, collegamenti=None):
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": orologio.time(),
            "id": appuntamento.id, "azione": azione, "revisione": agenda.revision_token(appuntamento.id),
            "fascicolo": _identita_fascicolo(pratica) if pratica else [], "valori": valori,
            "collegamenti": collegamenti,
        })
        return {"label": f"Conferma {azione} appuntamento", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma {azione} appuntamento {nonce}"}

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[2].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if (dati["utente"] != str(utente.id) or dati["studio"] != studio or dati["azione"] != azione
                    or orologio.time() - dati["creato"] > TTL):
                raise FileNotFoundError
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        appuntamento = agenda.get(dati["id"])
        if not appuntamento or not appuntamento_visibile(appuntamento):
            return risposta("L’appuntamento non è più accessibile.")
        if appuntamento.id_fascicolo:
            pratica = get_fascicoli().get(appuntamento.id_fascicolo)
            if not pratica or dati["fascicolo"] != _identita_fascicolo(pratica):
                return risposta("Il fascicolo è cambiato. Riapri la proposta.")
        if dati["revisione"] != agenda.revision_token(appuntamento.id):
            return risposta("L’appuntamento è cambiato. Riapri la proposta.")
        runtime = current_app.extensions["core_runtime"]
        allinea = current_app.extensions["allinea_agenda_scadenze"]
        valori = dati["valori"]
        try:
            if azione == "stato":
                stato = StatoAppuntamento(valori["stato"])
                agenda.cambia_stato(appuntamento.id, stato, expected_version=dati["revisione"])
                if stato == StatoAppuntamento.ANNULLATO:
                    allinea["eliminazione"](appuntamento.id, evento="annullato in agenda")
                audit = "agenda.stato"
                esito = f"Stato dell’appuntamento aggiornato a {valori['etichetta'].lower()}."
            elif azione == "eliminazione":
                agenda.elimina(appuntamento.id)
                allinea["eliminazione"](appuntamento.id)
                audit = "agenda.elimina"
                esito = "Appuntamento eliminato dall’Agenda."
            elif azione == "modifica":
                if dati.get("collegamenti"):
                    verifica_collegamenti(appuntamento, dati["collegamenti"], utente)
                if "tipo" in valori:
                    valori["tipo"] = TipoAppuntamento(valori["tipo"])
                if "durata_minuti" in valori and agenda._controlla_sovrapposizioni(
                    appuntamento.data_ora, valori["durata_minuti"], exclude_id=appuntamento.id,
                ):
                    return risposta("La durata proposta si sovrappone a un altro impegno in Agenda.")
                agenda.modifica(appuntamento.id, expected_version=dati["revisione"], **valori)
                audit = "agenda.modifica"
                esito = "Dati dell’appuntamento aggiornati."
            else:
                prima = str(appuntamento.data_ora or "")
                if agenda._controlla_sovrapposizioni(valori["data_ora"], appuntamento.durata_minuti, exclude_id=appuntamento.id):
                    return risposta("Il nuovo orario si sovrappone a un altro impegno in Agenda.")
                agenda.modifica(appuntamento.id, expected_version=dati["revisione"], data_ora=valori["data_ora"])
                allinea["spostamento"](appuntamento.id, prima, valori["data_ora"])
                audit = "agenda.sposta"
                esito = "Appuntamento spostato."
        except AgendaConflict:
            return risposta("L’appuntamento è cambiato. Riapri la proposta.")
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        runtime["audit"](audit, "appuntamento", appuntamento.id)
        runtime["sync_pubblica"]("elimina" if azione == "eliminazione" else "modifica", "agenda", appuntamento.id)
        azione_finale = {"label": "Apri Agenda", "href": "/agenda"} if azione == "eliminazione" else {
            "label": "Apri appuntamento", "href": f"/agenda/{quote(appuntamento.id, safe='')}",
        }
        return risposta(esito, [{"type": "actions", "title": "Agenda", "items": [azione_finale]}])

    nuova_data = nuova_ora = None
    if cambio:
        verbo, titolo, riferimento = cambio.groups()
    elif modifica or elimina:
        titolo, riferimento = (modifica or elimina).groups()[:2]
    else:
        titolo, riferimento, data_raw, ora_raw = match.groups()
        try:
            nuova_data = datetime.strptime(data_raw, "%d/%m/%Y").date() if "/" in data_raw else date.fromisoformat(data_raw)
            nuova_ora = datetime.strptime(ora_raw, "%H:%M").time() if ora_raw else None
        except ValueError:
            return risposta("Indica una data e un orario validi.")

    pratica = None
    if riferimento or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(
            get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id,
        )
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica = candidati[0]

    titolo = titolo.strip(' “„”«»"')
    id_esatto = titolo[3:].strip() if titolo.casefold().startswith("id ") else ""
    chiave = normalize_text(titolo)
    appuntamenti = [
        voce for voce in agenda.tutti()
        if (voce.id == id_esatto if id_esatto else bool(chiave) and normalize_text(voce.titolo) == chiave)
        and (not pratica or voce.id_fascicolo == pratica.id) and appuntamento_visibile(voce)
    ]
    if not appuntamenti:
        return risposta("Non ho trovato un appuntamento visibile con questo riferimento.")
    if len(appuntamenti) != 1:
        return risposta("Più appuntamenti corrispondono. Indica l’ID oppure il fascicolo con l’ufficio giudiziario.")

    appuntamento = appuntamenti[0]
    if appuntamento.id_fascicolo and pratica is None:
        pratica = get_fascicoli().get(appuntamento.id_fascicolo)
    if cambio:
        nuovo_stato, etichetta = _STATI[" ".join(verbo.casefold().split())]
        if appuntamento.stato == nuovo_stato:
            return risposta(f"L’appuntamento è già nello stato «{etichetta}».")
        versione = agenda.revision_token(appuntamento.id)
        query = urlencode({"lex_stato": nuovo_stato, "lex_versione": versione})
        href = f"/agenda/{quote(appuntamento.id, safe='')}/modifica?{query}"
        campi = [
            {"label": "Stato registrato", "value": appuntamento.stato.value.capitalize()},
            {"label": "Stato proposto", "value": etichetta},
            {"label": "Data e ora", "value": appuntamento.data_ora_dt.strftime("%d/%m/%Y %H:%M")},
        ]
        if pratica:
            campi.extend([{"label": "Fascicolo", "value": pratica.titolo},
                          {"label": "Ufficio giudiziario", "value": pratica.tribunale or "Da indicare"}])
        return risposta("Verifica l’appuntamento e conferma il nuovo stato.", [
            {"type": "client_card", "title": appuntamento.titolo, "fields": campi},
            {"type": "actions", "title": "Agenda", "items": [{"label": "Verifica il nuovo stato", "href": href},
                prepara(appuntamento, pratica, {"stato": nuovo_stato, "etichetta": etichetta})]},
        ])

    if modifica or elimina:
        base_url = f"/agenda/{quote(appuntamento.id, safe='')}"
        campi = [{"label": "ID", "value": appuntamento.id},
                 {"label": "Data e ora", "value": appuntamento.data_ora_dt.strftime("%d/%m/%Y %H:%M")},
                 {"label": "Stato", "value": appuntamento.stato.value.capitalize()}]
        if pratica:
            campi.extend({"label": label, "value": valore} for label, valore in (
                ("Fascicolo", pratica.titolo), ("R.G.", pratica.rg_completo),
                ("Ufficio giudiziario", pratica.tribunale),
            ) if valore)
        valori, opzioni_collegamento, collegamenti = {}, {}, None
        if modifica:
            visti = set()
            for parte in modifica[3].split(";"):
                nome, _, valore = parte.strip().partition(" ")
                nome = nome.casefold()
                campo, etichetta = _CAMPI_MODIFICA.get(nome, ("", ""))
                valore = valore.strip().strip('«»“”"').strip()
                if nome in {"fascicolo", "cliente"} and valore and nome not in opzioni_collegamento:
                    opzioni_collegamento[nome] = valore
                    continue
                if not campo or campo in visti or not valore:
                    return risposta("Indica ciascun campo una sola volta tra titolo, tipo, luogo, durata, avvocato, note, promemoria, cliente e fascicolo.")
                visti.add(campo)
                if campo in {"luogo", "avvocato", "note"} and normalize_text(valore) == "svuota":
                    valore = ""
                if campo == "titolo" and not 4 <= len(valore) <= 200:
                    return risposta("Indica un titolo da 4 a 200 caratteri.")
                if campo == "tipo":
                    tipo = next((t for t in TipoAppuntamento if normalize_text(t.value) == normalize_text(valore)), None)
                    if tipo is None:
                        return risposta("Il tipo indicato non è disponibile in Agenda.")
                    valore = tipo.value
                if campo in {"durata_minuti", "reminder_minuti"}:
                    if not re.fullmatch(r"[0-9]{1,5}", valore):
                        return risposta("Indica la durata e il promemoria come numero di minuti.")
                    valore = int(valore)
                    if campo == "durata_minuti" and not 1 <= valore <= 1440:
                        return risposta("Indica la durata in minuti, tra 1 e 1440.")
                precedente = getattr(appuntamento, campo)
                if precedente == valore:
                    continue
                valori[campo] = valore
                campi.extend({"label": f"{etichetta} {quando}", "value": str(val if val != "" else "Vuoto")}
                              for quando, val in (("prima", getattr(precedente, "value", precedente)), ("dopo", valore)))
            if opzioni_collegamento:
                try:
                    nuovi_campi, collegamenti = prepara_collegamenti(appuntamento, pratica, opzioni_collegamento, utente)
                except ValueError as exc:
                    return risposta(str(exc))
                valori.update({k: v for k, v in nuovi_campi.items() if getattr(appuntamento, k) != v})
                nuovo_fascicolo = collegamenti["fascicolo"]
                nuovi_riferimenti = [("Fascicolo proposto", nuovo_fascicolo[0] if nuovo_fascicolo else "Nessuno"),
                                     ("R.G. proposto", nuovo_fascicolo[2] if nuovo_fascicolo else ""),
                                     ("Ufficio proposto", nuovo_fascicolo[3] if nuovo_fascicolo else ""),
                                     ("Cliente proposto", nuovi_campi["cliente"] or "Nessuno")]
                campi.extend({"label": label, "value": valore} for label, valore in nuovi_riferimenti if valore)
            if not valori:
                return risposta("I dati indicati sono già registrati nell’appuntamento.")
            if "durata_minuti" in valori and agenda._controlla_sovrapposizioni(
                appuntamento.data_ora, valori["durata_minuti"], exclude_id=appuntamento.id,
            ):
                return risposta("La durata proposta si sovrappone a un altro impegno in Agenda.")
        testo = ("Verifica le modifiche all’appuntamento prima di salvarle." if modifica else
                 "Verifica quale appuntamento eliminare dall’Agenda.")
        return risposta(testo, [
            {"type": "client_card", "title": appuntamento.titolo, "fields": campi},
            {"type": "actions", "title": "Agenda", "items": [
                {"label": "Apri appuntamento", "href": base_url}, prepara(appuntamento, pratica, valori, collegamenti),
            ]},
        ])

    if appuntamento.stato in {StatoAppuntamento.ANNULLATO, StatoAppuntamento.COMPLETATO}:
        return risposta("Lo stato dell’appuntamento indicato non consente lo spostamento.")
    try:
        registrato = appuntamento.data_ora_dt
        proposta = datetime.combine(nuova_data, nuova_ora or time(registrato.hour, registrato.minute))
        _dt_utc(proposta, validate_local=True)
    except ValueError as exc:
        return risposta(str(exc))
    if registrato.replace(second=0, microsecond=0) == proposta:
        return risposta("L’appuntamento è già registrato alla data e all’ora indicate.")

    data_ora = proposta.isoformat(timespec="seconds")
    sovrapposto = bool(agenda._controlla_sovrapposizioni(data_ora, appuntamento.durata_minuti, exclude_id=appuntamento.id))
    parametri = urlencode({
        "lex_data": proposta.date().isoformat(),
        "lex_ora": proposta.strftime("%H:%M"),
        "lex_versione": agenda.revision_token(appuntamento.id),
    })
    href = f"/agenda/{quote(appuntamento.id, safe='')}/modifica?{parametri}"
    campi = [
        {"label": "Data e ora registrate", "value": registrato.strftime("%d/%m/%Y %H:%M")},
        {"label": "Data e ora proposte", "value": proposta.strftime("%d/%m/%Y %H:%M")},
    ]
    if pratica:
        campi.extend([{"label": "Fascicolo", "value": pratica.titolo},
                      {"label": "Ufficio giudiziario", "value": pratica.tribunale or "Da indicare"}])
    azioni = [{"label": "Verifica lo spostamento", "href": href}]
    messaggio = "Verifica lo spostamento prima di salvarlo."
    if sovrapposto:
        messaggio = "Il nuovo orario si sovrappone a un altro impegno in Agenda."
    else:
        azioni.append(prepara(appuntamento, pratica, {"data_ora": data_ora}))
    return risposta(messaggio, [
        {"type": "client_card", "title": appuntamento.titolo, "fields": campi},
        {"type": "actions", "title": "Agenda", "items": azioni},
    ])
