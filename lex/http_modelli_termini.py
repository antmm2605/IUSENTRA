"""Consultazione del catalogo del calcolatore di termini processuali."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime

from flask import current_app, g

from pct.template_atti_lex_service import normalize_text
from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento, fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_LISTA = re.compile(
    r'(?:mostra|elenca|consulta|cerca) (?:i )?modelli (?:di |dei )?termini processuali'
    r'(?: cerca "([^"]+)")?(?: pagina ([1-9][0-9]{0,3}))?', re.I,
)
_DETTAGLIO = re.compile(
    r'(?:mostra|consulta|leggi) (?:il )?modello (?:di )?termine processuale (?:codice )?([\w-]+)', re.I,
)
_CALCOLA = re.compile(
    r"calcola (?:il )?termine (?:processuale )?(?:con (?:il )?)?modello (?:codice )?([\w-]+)"
    r" (?:dal|dalla data) (\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})"
    r"(?:(?: per il| nel| del) fascicolo (.+))?", re.I,
)

_STORICO = re.compile(
    r"(?:mostra|elenca|consulta) (?:lo )?storico (?:dei )?calcoli (?:dei )?termini processuali"
    r"(?: pagina ([1-9][0-9]{0,3}))?", re.I,
)
_CALCOLO_SALVATO = re.compile(
    r"(?:mostra|consulta|leggi) (?:il )?calcolo (?:del )?termine processuale id ([a-f0-9-]{36})", re.I,
)

_PASSAGGI = re.compile(
    r"(?:spiega|mostra i passaggi (?:del|di)) (?:il )?calcolo (?:del )?termine processuale id "
    r"([a-f0-9-]{36})(?: pagina ([1-9][0-9]{0,3}))?", re.I,
)

_VERIFICA_CALCOLO = re.compile(
    r"(?:verifica|controlla) (?:il )?calcolo (?:del )?termine processuale id ([a-f0-9-]{36})", re.I,
)

_CREA_SCADENZA = re.compile(r"crea (?:la )?scadenza dal calcolo (?:id )?([a-f0-9-]{36})", re.I)
_CONFERMA_SCADENZA = re.compile(r"conferma creazione scadenza da calcolo ([a-f0-9]{24})", re.I)
_RETTIFICA = re.compile(
    r'rettifica (?:il )?calcolo (?:id )?([a-f0-9-]{36}) (?:al|alla data) '
    r'(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}) (?:motivo|motivazione) "([^"]{1,500})"', re.I,
)
_CONFERMA_RETTIFICA = re.compile(r"conferma rettifica calcolo ([a-f0-9]{24})", re.I)

_AMBITO_SCADENZA = "scadenza_da_calcolo"


_PER_PAGINA = 8


def modelli_termini_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    lista = _LISTA.fullmatch(testo)
    dettaglio = _DETTAGLIO.fullmatch(testo)
    calcolo = _CALCOLA.fullmatch(testo)
    storico = _STORICO.fullmatch(testo)
    salvato = _CALCOLO_SALVATO.fullmatch(testo)
    verifica = _VERIFICA_CALCOLO.fullmatch(testo)
    passaggi = _PASSAGGI.fullmatch(testo)
    crea = _CREA_SCADENZA.fullmatch(testo)
    rettifica = _RETTIFICA.fullmatch(testo)
    conferma_rettifica = _CONFERMA_RETTIFICA.fullmatch(testo)
    conferma = conferma_rettifica or _CONFERMA_SCADENZA.fullmatch(testo)
    ambito = "rettifica_calcolo" if rettifica or conferma_rettifica else _AMBITO_SCADENZA
    if not (lista or dettaglio or calcolo or storico or salvato or verifica or passaggi or crea or rettifica or conferma):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="modelli_termini_processuali")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Modelli dei termini processuali", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("scadenziario.leggi"):
        return risposta("Il profilo attivo non consente di consultare il catalogo dei termini processuali.")

    if crea or rettifica or conferma:
        if not utente.ha_permesso("scadenziario.scrivi"):
            return risposta("Il profilo attivo non consente di gestire le scadenze processuali.")

        from web.blueprints.api_v1_react import _termini_processuali_repository
        from web.services.registro_letture_runtime import tenant_corrente

        if conferma:
            percorso = percorso_conferma(ambito, conferma[1].lower())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
                if (proposta["utente"] != str(utente.id) or proposta["studio"] != tenant_corrente()
                        or time.time() - proposta["creato"] > TTL):
                    return risposta("La conferma non è più valida. Riapri la proposta.")
                percorso.unlink()
            except FileNotFoundError:
                return risposta("La conferma non è più valida. Riapri la proposta.")
        calcolo_id = proposta["id"] if conferma else (crea or rettifica)[1].lower()
        righe = _termini_processuali_repository().list_audit(limit=1, user_id=str(utente.id), audit_id=calcolo_id)
        if not righe:
            return risposta("Nessun calcolo consultabile per questa richiesta.")
        riga = righe[0]
        if riga["is_override"] and not (rettifica or conferma_rettifica):
            return risposta("La rettifica è una voce di audit. La creazione nativa usa il termine del modello ricalcolato.")
        dati = riga.get("raw_input") or json.loads(riga.get("raw_input_json") or "{}")
        fascicolo = dati.get("id_fascicolo") or dati.get("fascicoloId")
        if fascicolo and not (utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(fascicolo)):
            return risposta("Il fascicolo associato al calcolo non è consultabile.")

        if conferma_rettifica:
            vista = current_app.view_functions["api_v1_react.scadenziario_termini_override"]
            response = current_app.make_response(vista(override_payload={
                **dati, "override_deadline": proposta["data"], "override_reason": proposta["motivo"],
            }))
            esito = response.get_json(silent=True) or {}
            if not esito.get("ok"):
                return risposta(esito.get("errore") or "Rettifica non registrata.")
            risultato = esito["result"]
            return risposta("Rettifica motivata registrata nello storico del calcolatore.", [
                _scheda("Rettifica del termine processuale", [
                    ("ID calcolo di partenza", calcolo_id), ("Termine precedente", riga["calculated_deadline"]),
                    ("Termine rettificato", risultato["deadline"]), ("Motivo", proposta["motivo"]),
                    ("ID rettifica", risultato["audit"]["id"]),
                ]),
            ])

        if rettifica:
            try:
                testo_data = rettifica[2]
                nuova_data = datetime.strptime(testo_data, "%d/%m/%Y").date() if "/" in testo_data else date.fromisoformat(testo_data)
            except ValueError:
                return risposta("Indica una data di rettifica valida.")
            motivo = rettifica[3].strip()
            if not motivo:
                return risposta("Indica il motivo della rettifica.")
            nonce = secrets.token_hex(12)
            crea_conferma(ambito, nonce, {
                "creato": time.time(), "utente": str(utente.id), "studio": tenant_corrente(), "id": calcolo_id,
                "data": nuova_data.isoformat(), "motivo": motivo,
            })
            scheda = _scheda("Proposta di rettifica", [
                ("ID calcolo", calcolo_id), ("Termine precedente", riga["calculated_deadline"]),
                ("Nuovo termine", nuova_data.isoformat()), ("Motivo", motivo),
            ])
            scheda["actions"] = [{
                "label": "Conferma rettifica", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma rettifica calcolo {nonce}",
            }]
            return risposta("Verifica la data e il motivo prima di registrare la rettifica.", [scheda])

        if conferma:
            vista = current_app.view_functions["api_v1_react.scadenziario_termini_crea_scadenza"]
            response = current_app.make_response(vista(
                creation_payload=dati, expected_deadline=riga["calculated_deadline"],
            ))
            esito = response.get_json(silent=True) or {}
            messaggio = esito.get("messaggio") or esito.get("errore") or "Scadenza processuale non creata."
            if not esito.get("ok"):
                return risposta(messaggio)
            scheda = _scheda("Scadenza processuale", [
                ("ID scadenza", esito["id"]), ("Termine", riga["calculated_deadline"]),
                ("Promemoria pianificati", esito["notificationsPlanned"]),
            ])
            scheda["actions"] = [{"label": "Apri scadenza", "href": esito["href"]}]
            return risposta(messaggio, [scheda])

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_SCADENZA, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": tenant_corrente(), "id": calcolo_id,
        })
        scheda = _scheda(riga["template_code"], [
            ("ID calcolo", calcolo_id), ("Fascicolo", riga["case_reference"]),
            ("Data evento", riga["input_date"]), ("Termine registrato", riga["calculated_deadline"]),
        ])
        scheda["actions"] = [{
            "label": "Conferma creazione scadenza", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma creazione scadenza da calcolo {nonce}",
        }]
        return risposta("Verifica il termine registrato prima di creare la scadenza.", [scheda])

    if storico or salvato or verifica or passaggi:
        from web.blueprints.api_v1_react import _termini_processuali_repository

        pagina = int(storico[1] or 1) if storico else 1
        dettaglio_storico = salvato or verifica or passaggi
        righe = _termini_processuali_repository().list_audit(
            limit=_PER_PAGINA, user_id=str(utente.id), audit_id=dettaglio_storico[1].lower() if dettaglio_storico else "",
            offset=(pagina - 1) * _PER_PAGINA,
        )
        blocchi = []
        for riga in righe:
            dati = riga.get("raw_input") or json.loads(riga.get("raw_input_json") or "{}")
            fascicolo = dati.get("id_fascicolo") or dati.get("fascicoloId")
            if fascicolo and not (utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(fascicolo)):
                continue
            if passaggi:
                risultato = riga.get("raw_output") or json.loads(riga.get("raw_output_json") or "{}")
                traccia = risultato.get("steps") or []
                pagina_traccia = int(passaggi[2] or 1)
                inizio = (pagina_traccia - 1) * _PER_PAGINA
                riepilogo = _scheda("Passaggi del calcolo", [
                    ("ID calcolo", riga["id"]), ("Termine registrato", riga["calculated_deadline"]),
                    ("Passaggi registrati", len(traccia)), ("Pagina", pagina_traccia),
                ])
                if inizio + _PER_PAGINA < len(traccia):
                    riepilogo["actions"] = [{
                        "label": "Pagina successiva",
                        "prompt": f"Spiega il calcolo del termine processuale id {riga['id']} pagina {pagina_traccia + 1}",
                    }]
                schede = [
                    _scheda(passo["label"], [("Data", passo.get("date")), ("Regola", passo.get("code"))])
                    for passo in traccia[inizio:inizio + _PER_PAGINA]
                ]
                return risposta(risultato.get("explanation") or "Traccia del calcolo registrato da IUSENTRA.", [riepilogo, *schede])
            if verifica:
                risultato = riga.get("raw_output") or json.loads(riga.get("raw_output_json") or "{}")
                modello = risultato.get("template") or {}
                vista = current_app.view_functions["api_v1_react.scadenziario_termini_validate"]
                response = current_app.make_response(vista(validation_payload={
                    "input_date": riga["input_date"],
                    "ferial_suspension_policy": modello.get("ferial_suspension_policy"),
                    "direction": modello.get("direction"),
                    "urgent": modello.get("urgent", False),
                }))
                controllo = response.get_json(silent=True) or {}
                avvisi = list(controllo.get("warnings", []))
                revisione = bool(controllo.get("requiresLegalReview") or risultato.get("requiresLegalReview"))
                if risultato.get("requiresLegalReview") and not avvisi:
                    avvisi.append("Il calcolo registrato richiede una verifica professionale.")
                scheda = _scheda("Controlli del calcolatore", [
                    ("ID calcolo", riga["id"]), ("Termine registrato", riga["calculated_deadline"]),
                    ("Verifica professionale richiesta", "Sì" if revisione else "No"),
                    *[("Avviso", avviso) for avviso in avvisi],
                ])
                messaggio = " ".join(avvisi) or "I controlli automatici del calcolatore non hanno segnalato avvisi."
                return risposta(messaggio, [scheda])
            campi = [
                ("ID calcolo", riga["id"]), ("Fascicolo", riga["case_reference"]),
                ("Data evento", riga["input_date"]), ("Termine registrato", riga["calculated_deadline"]),
                ("Data registrazione", riga["created_at"]),
            ]
            if salvato:
                regole = riga.get("rules_applied") or json.loads(riga.get("rules_applied_json") or "[]")
                campi.extend([
                    ("Regole applicate", ", ".join(regole)), ("Versione motore", riga["engine_version"]),
                    ("Versione regole", riga["ruleset_version"]), ("Versione calendario", riga["calendar_version"]),
                    ("Motivo rettifica", riga["override_reason"] if riga["is_override"] else ""),
                ])
            scheda = _scheda(riga["template_code"], campi)
            if storico:
                scheda["actions"] = [{
                    "label": "Apri calcolo", "prompt": f"Mostra il calcolo del termine processuale id {riga['id']}",
                }]
            elif not riga["is_override"] and utente.ha_permesso("scadenziario.scrivi"):
                scheda["actions"] = [{
                    "label": "Prepara creazione scadenza", "prompt": f"Crea la scadenza dal calcolo id {riga['id']}",
                }]
            if salvato:
                scheda.setdefault("actions", []).extend([
                    {
                        "label": "Verifica con il calcolatore",
                        "prompt": f"Verifica il calcolo del termine processuale id {riga['id']}",
                    },
                    {
                        "label": "Mostra i passaggi",
                        "prompt": f"Spiega il calcolo del termine processuale id {riga['id']}",
                    },
                ])
            blocchi.append(scheda)
        if not blocchi:
            return risposta("Nessun calcolo consultabile per questa richiesta.")
        messaggio = f"I tuoi calcoli dei termini processuali. Pagina {pagina}." if storico else "Calcolo registrato da IUSENTRA."
        return risposta(messaggio, blocchi)

    vista = current_app.view_functions["api_v1_react.scadenziario_termini_templates"]
    response = current_app.make_response(vista())
    dati = response.get_json(silent=True) or {}
    if response.status_code != 200 or "templates" not in dati:
        return risposta("Il catalogo dei termini processuali non è disponibile.")
    modelli = dati["templates"]

    if dettaglio or calcolo:
        codice = (dettaglio or calcolo)[1].casefold()
        modello = next((riga for riga in modelli if riga["code"].casefold() == codice), None)
        if modello is None:
            return risposta("Nessun modello corrisponde al codice indicato.")
        if calcolo:
            try:
                testo_data = calcolo[2]
                data_evento = datetime.strptime(testo_data, "%d/%m/%Y").date() if "/" in testo_data else date.fromisoformat(testo_data)
            except ValueError:
                return risposta("Indica una data evento valida.")
            fascicolo = None
            dati_calcolo = {"template_code": modello["code"], "input_date": data_evento.isoformat()}
            if calcolo[3]:
                if not utente.ha_permesso("fascicoli.leggi"):
                    return risposta("Il profilo attivo non consente di consultare il fascicolo.")

                from web.helpers import get_fascicoli

                riferimento = calcolo[3].strip(' "“”«»')
                fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento)
                if len(fascicoli) != 1:
                    return risposta("Indica un solo fascicolo visibile con l’ID oppure con RG, anno e ufficio giudiziario.")
                fascicolo = fascicoli[0]
                dati_calcolo.update(id_fascicolo=fascicolo.id, case_reference=fascicolo.rg_completo or fascicolo.titolo)
            calcola = current_app.view_functions["api_v1_react.scadenziario_termini_calculate"]
            response = current_app.make_response(calcola(calculation_payload=dati_calcolo))
            esito = response.get_json(silent=True) or {}
            if not esito.get("ok"):
                return risposta(esito.get("errore") or "Calcolo termine non completato.")
            risultato = esito["result"]
            return risposta(risultato["explanation"], [
                _scheda(modello.get("displayName") or modello["name"], [
                    ("Modello", modello["code"]), ("Fascicolo", fascicolo.titolo if fascicolo else ""),
                    ("Materia applicata", risultato["template"]["matter_type"]), ("Data evento", risultato["inputDate"]),
                    ("Termine calcolato", risultato["deadline"]), ("Data alternativa", risultato.get("legalDeadline")),
                    ("Verifica professionale richiesta", "Sì" if risultato["requiresLegalReview"] else "No"),
                    ("Regole applicate", ", ".join(risultato["rulesApplied"])),
                    ("ID calcolo nello storico", risultato["audit"]["id"]),
                ]),
            ])
        return risposta("Impostazioni registrate nel catalogo del calcolatore.", [
            _scheda(modello.get("displayName") or modello["name"], [
                ("Codice", modello["code"]), ("Materia", modello["matter_type"]),
                ("Valore", modello["base_value"]), ("Unità", modello["period_type"]),
                ("Direzione", modello["direction"]), ("Sospensione feriale", modello["ferial_suspension_policy"]),
                ("Termine libero", "Sì" if modello["free_term"] else "No"),
                ("Riferimento normativo del modello", modello["reference_law"]), ("Versione", modello["version"]),
            ]),
        ])

    cerca = normalize_text(lista[1] or "")
    if cerca:
        modelli = [
            riga for riga in modelli
            if cerca in normalize_text(" ".join((riga["code"], riga["name"], riga.get("displayName") or "")))
        ]
    pagina = int(lista[2] or 1)
    inizio = (pagina - 1) * _PER_PAGINA
    riepilogo = _scheda("Catalogo dei termini processuali", [
        ("Modelli trovati", len(modelli)), ("Pagina", pagina),
    ])
    schede = []
    for riga in modelli[inizio:inizio + _PER_PAGINA]:
        scheda = _scheda(riga.get("displayName") or riga["name"], [
            ("Codice", riga["code"]), ("Riferimento normativo del modello", riga["reference_law"]),
        ])
        scheda["actions"] = [{
            "label": "Mostra il modello",
            "prompt": f"Mostra il modello di termine processuale codice {riga['code']}",
        }]
        schede.append(scheda)
    return risposta("Modelli registrati nel calcolatore di IUSENTRA.", [riepilogo, *schede])
