"""Lettura e modifica confermata delle preferenze native delle automazioni."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:le )?(?:preferenze (?:delle )?|impostazioni (?:delle )?)?"
    r"automazioni(?: dello studio)?", re.I,
)
_AZIONE = r"(?P<voce>backup automatico|promemoria whatsapp)(?: automatic[oi])?"
_ORARIO = re.compile(
    r"""(?:imposta|modifica|sposta) (?:l[’']orario |l[’']ora |il |i )?(?:del |dei )?"""
    + _AZIONE + r" (?:alle |a )?(?P<ora>[0-9]{1,2}:[0-9]{2})", re.I,
)
_STATO = re.compile(r"(?:imposta|modifica|aggiorna) (?:la )?preferenza (?:per (?:il |i )?)?"
                    + _AZIONE + r" (?:a |su )?(?P<stato>attivo|attivi|disattivo|disattivi)", re.I)
_DIRETTO = re.compile(r"(abilita|disabilita) (?:il |i )?" + _AZIONE, re.I)
_ABILITA_CON_ORARIO = re.compile(
    r"(?:abilita|attiva) (?:il )?" + _AZIONE + r" alle (?P<ora>[0-9]{1,2}:[0-9]{2})", re.I,
)

_INSIEME = re.compile(
    r"imposta (?:le )?automazioni(?: dello studio)?\s*;\s*"
    r"backup automatico (?P<backup>attivo|disattivo) alle (?P<ora_backup>[0-9]{1,2}:[0-9]{2})\s*;\s*"
    r"promemoria whatsapp (?P<wa>attivo|attivi|disattivo|disattivi) alle (?P<ora_wa>[0-9]{1,2}:[0-9]{2})",
    re.I,
)

_CONFERMA = re.compile(r"conferma modifica automazioni ([a-f0-9]{24})", re.I)
_AMBITO = "preferenze_automazioni"
_LINK = {"label": "Apri Automazioni", "href": "/impostazioni?tab=scheduler"}
_CAMPI = {
    "backup automatico": ("backup_ora", "backup_abilitato", "Backup automatico"),
    "promemoria whatsapp": ("wa_reminder_ora", "wa_reminder_abilitato", "Promemoria WhatsApp"),
}


def preferenze_automazioni_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    lettura = _LEGGI.fullmatch(testo)
    orario = _ORARIO.fullmatch(testo)
    stato = _STATO.fullmatch(testo)
    diretto = _DIRETTO.fullmatch(testo)
    abilita_con_orario = _ABILITA_CON_ORARIO.fullmatch(testo)
    insieme = _INSIEME.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (lettura or orario or stato or diretto or abilita_con_orario or insieme or conferma):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Automazioni IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di gestire le automazioni dello studio.")

    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.react_impostazioni_bridge import leggi_automazioni_studio, update_react_impostazioni_section

    def proponi(modifiche, titolo, testo_valore, revisione, campi):
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": _tenant_runtime_label(),
            "modifiche": modifiche, "titolo": titolo, "testo_valore": testo_valore, "revisione": revisione,
        })
        scheda = _scheda(titolo, campi)
        scheda["actions"] = [
            {"label": "Conferma modifica automazioni", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica automazioni {nonce}"},
        ]
        return risposta("Verifica le preferenze prima di salvarle.", scheda)

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != _tenant_runtime_label()
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            modifiche = proposta.get("modifiche")
            if modifiche is None:
                modifiche = {proposta["campo"]: proposta["valore"]}
            esito = update_react_impostazioni_section(
                "scheduler", modifiche, revisione_attesa=proposta["revisione"],
            )
            if not esito["ok"]:
                return risposta(esito["message"])
            scheda = _scheda(proposta["titolo"], [("Preferenza salvata", proposta["testo_valore"])])
            scheda["actions"] = [_LINK]
            messaggio = "Preferenza salvata nelle impostazioni di IUSENTRA."
            if ("backup_ora" in modifiche or "backup_abilitato" in modifiche) and current_app.config.get("MULTI_TENANT"):
                messaggio += " La pianificazione del backup globale è indipendente dalla preferenza dello studio."
            return risposta(messaggio, scheda)

        dati, revisione, backup_disabilitato = leggi_automazioni_studio()
        if lettura:
            scheda = _scheda("Automazioni dello studio", [
                ("Preferenza backup automatico", "Attiva" if dati["backup_abilitato"] else "Disattiva"),
                ("Ora backup", dati["backup_ora"]),
                ("Creazione backup dall’applicazione", "Disabilitata" if backup_disabilitato else "Consentita"),
                ("Preferenza promemoria WhatsApp", "Attiva" if dati["wa_reminder_abilitato"] else "Disattiva"),
                ("Ora promemoria WhatsApp", dati["wa_reminder_ora"]),
            ])
            scheda["actions"] = [_LINK]
            return risposta("Preferenze e orari registrati nelle impostazioni dello studio.", scheda)

        if insieme:
            modifiche = {}
            campi = []
            riepilogo = []
            for chiave, voce in (("backup", "backup automatico"), ("wa", "promemoria whatsapp")):
                campo_ora, campo_stato, titolo = _CAMPI[voce]
                ora, minuti = (int(numero) for numero in insieme[f"ora_{chiave}"].split(":"))
                if ora > 23 or minuti > 59:
                    return risposta("Indica orari validi tra 00:00 e 23:59.")
                attivo = insieme[chiave].casefold().startswith("attiv")
                nuovo_orario = f"{ora:02d}:{minuti:02d}"
                modifiche.update({campo_ora: nuovo_orario, campo_stato: attivo})
                stato_attuale = "Attiva" if dati[campo_stato] else "Disattiva"
                nuovo_stato = "Attiva" if attivo else "Disattiva"
                campi.extend([
                    (f"{titolo} ora", f"{stato_attuale} · {dati[campo_ora]}"),
                    (f"{titolo} dopo la conferma", f"{nuovo_stato} · {nuovo_orario}"),
                ])
                riepilogo.append(f"{titolo} {nuovo_stato.lower()} alle {nuovo_orario}")
            if backup_disabilitato:
                campi.append(("Creazione backup", "Disabilitata nell’applicazione"))
            return proponi(modifiche, "Automazioni dello studio", " · ".join(riepilogo), revisione, campi)

        voce = (abilita_con_orario or orario or stato or diretto)["voce"].casefold()
        campo_ora, campo_stato, titolo = _CAMPI[voce]
        richiesta_orario = abilita_con_orario or orario
        if richiesta_orario:
            ore, minuti = (int(numero) for numero in richiesta_orario["ora"].split(":"))
            if ore > 23 or minuti > 59:
                return risposta("Indica un orario valido tra 00:00 e 23:59.")
            campo, valore = campo_ora, f"{ore:02d}:{minuti:02d}"
            attuale, testo_valore = dati[campo], valore
        else:
            campo = campo_stato
            valore = diretto[1].casefold() == "abilita" if diretto else stato["stato"].casefold().startswith("attiv")
            attuale, testo_valore = ("Attiva" if dati[campo] else "Disattiva"), ("Attiva" if valore else "Disattiva")
        modifiche = {campo: valore}
        if abilita_con_orario:
            modifiche[campo_stato] = True
            stato_attuale = "Attiva" if dati[campo_stato] else "Disattiva"
            attuale, testo_valore = f"{stato_attuale} · {attuale}", f"Attiva · {testo_valore}"
        campi = [("Valore attuale", attuale), ("Nuovo valore", testo_valore)]
        if voce == "backup automatico" and backup_disabilitato:
            campi.append(("Creazione backup", "Disabilitata nell’applicazione"))
        return proponi(modifiche, titolo, testo_valore, revisione, campi)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Lettura o modifica delle automazioni da Lex non riuscita")
        return risposta("Il gestionale non ha completato la richiesta sulle automazioni.")
