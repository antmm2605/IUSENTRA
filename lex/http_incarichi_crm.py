"""Consultazione degli incarichi in arrivo dalla pipeline CRM di IUSENTRA."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_LISTA = re.compile(
    r"(?:mostra(?:mi)?|consulta|elenca) (?:i |gli )?(?:nuovi )?incarichi in arrivo"
    r"(?: del cliente ID (?P<cliente>[a-zA-Z0-9_-]+))?"
    r'(?: con stato (?P<stato>[a-z_]+))?(?: (?:per|con) nome ["«“](?P<nome>[^"»”\r\n]{1,160})["»”])?'
    r"(?: pagina (?P<pagina>[1-9]\d{0,4}))?[.!?]?", re.I,
)
_RIEPILOGO = re.compile(r"(?:mostra(?:mi)?|consulta) (?:il )?riepilogo (?:degli )?incarichi in arrivo[.!?]?", re.I)
_DETTAGLIO = re.compile(r"(?:mostra(?:mi)?|consulta) (?:l['’])?incarico in arrivo id ([a-z0-9_-]+)[.!?]?", re.I)
_AVVIA_VERIFICA = re.compile(
    r"avvia (?:l['’])?adeguata verifica dell['’]incarico in arrivo id ([a-z0-9_-]+)\s*;\s*(.+)", re.I | re.S,
)
_CONFERMA_VERIFICA = re.compile(r"conferma avvio adeguata verifica ([a-f0-9]{24})[.!?]?", re.I)
_MODIFICA_VERIFICA = re.compile(
    r"(?:modifica|correggi) (?:l['’])?adeguata verifica dell['’]incarico in arrivo id ([a-z0-9_-]+)\s*;\s*(.+)", re.I | re.S,
)
_CONFERMA_MODIFICA_VERIFICA = re.compile(r"conferma modifica adeguata verifica ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_MODIFICA_VERIFICA = "crm_modifica_verifica"
_COMPLETA_VERIFICA = re.compile(
    r"completa (?:l['’])?adeguata verifica dell['’]incarico in arrivo id ([a-z0-9_-]+)"
    r" con livello (semplificata|ordinaria|rafforzata)(?:;\s*motivazione:\s*(.+?))?[.!?]?", re.I,
)
_CONFERMA_COMPLETAMENTO = re.compile(r"conferma completamento adeguata verifica ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_COMPLETAMENTO = "crm_completa_verifica"
_AMBITO_VERIFICA = "crm_adeguata_verifica"
_CAMPI_VERIFICA = {
    "prestazione": "prestazione", "descrizione": "descrizionePrestazione", "scopo": "scopoNatura",
    "cliente pep": "clientePep", "paese ad alto rischio": "paeseAltoRischio", "note": "note",
    "titolare": "nome", "codice fiscale titolare": "codice_fiscale",
    "criterio titolare": "criterio", "note titolare": "note_titolare",
}
_LISTA_UE = re.compile(
    r"verifica (?:la )?lista ue dell['’]incarico in arrivo id ([a-z0-9_-]+)[.!?]?", re.I,
)
_VERIFICA_REGISTRATA = re.compile(
    r"(?:mostra(?:mi)?|consulta) (?:l['’])?adeguata verifica dell['’]incarico in arrivo id ([a-z0-9_-]+)[.!?]?",
    re.I,
)
_BARRIERA = re.compile(
    r"(?:mostra(?:mi)?|consulta) (?:la )?barriera (?:di riservatezza|informativa) dell['’]incarico in arrivo id "
    r"([a-z0-9_-]+)[.!?]?", re.I,
)
_MODIFICA_BARRIERA = re.compile(
    r"(istituisci|aggiorna|revoca) la barriera di riservatezza dell['’]incarico in arrivo id "
    r"([a-z0-9_-]+)\s*;\s*(.+)", re.I | re.S,
)
_CONFERMA_BARRIERA = re.compile(r"conferma operazione barriera ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_BARRIERA = "crm_barriera"
_STATO = re.compile(
    r"(?:cambia|imposta) lo stato dell['’]incarico in arrivo id ([a-z0-9_-]+) a ([a-z_]+)"
    r"(?:;\s*motivo:\s*(.+?))?[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma stato incarico ([a-f0-9]{24})[.!?]?", re.I)
_NUOVO = re.compile(r"(?:crea|registra) (?:un )?(?:nuovo )?incarico in arrivo\s*;\s*(.+)", re.I | re.S)
_CONFERMA_NUOVO = re.compile(r"conferma nuovo incarico ([a-f0-9]{24})[.!?]?", re.I)
_CAMPI_NUOVO = {
    "denominazione": "denominazione", "email": "email", "telefono": "telefono",
    "fonte": "fonte", "materia": "materia", "esigenza": "esigenza",
    "codice fiscale": "codiceFiscale", "partita iva": "partitaIva",
}
_DECISIONE = re.compile(
    r"registra (clearance|astensione) per l['’]incarico in arrivo id ([a-z0-9_-]+);\s*motivazione:\s*(.+)", re.I,
)
_CONFERMA_DECISIONE = re.compile(r"conferma decisione conflitti ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_DECISIONE = "crm_decisione_conflitti"
_RISCONTRI_CONFLITTI = re.compile(
    r"(?:mostra(?:mi)?|consulta) (?:i )?riscontri (?:dei|sui) conflitti dell['’]incarico in arrivo id "
    r"([a-z0-9_-]+)(?: pagina ([1-9]\d{0,4}))?[.!?]?", re.I,
)
_CONFLITTI = re.compile(
    r"verifica (?:i )?conflitti dell['’]incarico in arrivo id ([a-z0-9_-]+)[.!?]?", re.I,
)
_CORREGGI = re.compile(r"(?:modifica|correggi) (?:l['’])?incarico in arrivo id ([a-z0-9_-]+)\s*;\s*(.+)", re.I | re.S)
_CONFERMA_CORREZIONE = re.compile(r"conferma correzione incarico ([a-f0-9]{24})[.!?]?", re.I)
_CAMPI_CORREZIONE = {**_CAMPI_NUOVO, "note": "note"}
_ATTRIBUTI_FISCALI = {"codiceFiscale": "codice_fiscale", "partitaIva": "partita_iva"}
_CONVERTI = re.compile(r"converti (?:l['’])?incarico in arrivo id ([a-z0-9_-]+) in cliente[.!?]?", re.I)
_CONFERMA_CONVERSIONE = re.compile(r"conferma conversione incarico ([a-f0-9]{24})[.!?]?", re.I)
_AMBITO_CONVERSIONE = "crm_conversione"
_AMBITO_CORREZIONE = "crm_correzione"
_AMBITO_NUOVO = "crm_nuovo"
_AMBITO = "crm_stato"
_PER_PAGINA = 8


def incarichi_crm_http_payload(question: str) -> dict | None:
    testo = question.strip()
    lista = _LISTA.fullmatch(testo)
    riepilogo = _RIEPILOGO.fullmatch(testo)
    dettaglio = _DETTAGLIO.fullmatch(testo)
    barriera = _BARRIERA.fullmatch(testo)
    modifica_barriera = _MODIFICA_BARRIERA.fullmatch(testo)
    conferma_barriera = _CONFERMA_BARRIERA.fullmatch(testo)
    verifica_registrata = _VERIFICA_REGISTRATA.fullmatch(testo)
    lista_ue = _LISTA_UE.fullmatch(testo)
    avvia_verifica = _AVVIA_VERIFICA.fullmatch(testo)
    conferma_verifica = _CONFERMA_VERIFICA.fullmatch(testo)
    modifica_verifica = _MODIFICA_VERIFICA.fullmatch(testo)
    conferma_modifica_verifica = _CONFERMA_MODIFICA_VERIFICA.fullmatch(testo)
    completa_verifica = _COMPLETA_VERIFICA.fullmatch(testo)
    conferma_completamento = _CONFERMA_COMPLETAMENTO.fullmatch(testo)
    modifica = _STATO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    nuovo = _NUOVO.fullmatch(testo)
    conferma_nuovo = _CONFERMA_NUOVO.fullmatch(testo)
    conflitti = _CONFLITTI.fullmatch(testo)
    riscontri_conflitti = _RISCONTRI_CONFLITTI.fullmatch(testo)
    decisione = _DECISIONE.fullmatch(testo)
    conferma_decisione = _CONFERMA_DECISIONE.fullmatch(testo)
    correggi = _CORREGGI.fullmatch(testo)
    conferma_correzione = _CONFERMA_CORREZIONE.fullmatch(testo)
    converti = _CONVERTI.fullmatch(testo)
    conferma_conversione = _CONFERMA_CONVERSIONE.fullmatch(testo)
    conferme = {
        _AMBITO: conferma, _AMBITO_NUOVO: conferma_nuovo,
        _AMBITO_CORREZIONE: conferma_correzione, _AMBITO_CONVERSIONE: conferma_conversione,
        _AMBITO_VERIFICA: conferma_verifica, _AMBITO_COMPLETAMENTO: conferma_completamento,
        _AMBITO_MODIFICA_VERIFICA: conferma_modifica_verifica, _AMBITO_DECISIONE: conferma_decisione,
        _AMBITO_BARRIERA: conferma_barriera,
    }
    ambito, conferma_attiva = next(((ambito, match) for ambito, match in conferme.items() if match), ("", None))
    scrittura = modifica or nuovo or correggi or converti or avvia_verifica or completa_verifica or modifica_verifica or decisione or modifica_barriera or conferma_attiva
    if not (lista or riepilogo or dettaglio or verifica_registrata or riscontri_conflitti or conflitti or lista_ue or barriera or scrittura):
        return None

    from flask import current_app, g, session

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="incarichi_crm")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Nuovi incarichi in arrivo", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare gli incarichi in arrivo.")
    puo_scrivere = utente.ha_permesso("clienti.scrivi")
    if lista_ue and not puo_scrivere:
        return risposta("Il profilo attivo non consente di registrare il controllo sulla lista UE.")
    if conflitti and not puo_scrivere:
        return risposta("Il profilo attivo non consente di registrare la verifica conflitti.")
    if scrittura:
        if not puo_scrivere:
            return risposta("Il profilo attivo non consente di modificare gli incarichi in arrivo.")
        contesto = [str(utente.id), session.get("tenant_slug")]
    if conferma_attiva:
        percorso = percorso_conferma(ambito, conferma_attiva[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più disponibile.")
        if conferma_barriera:
            handler = current_app.view_functions[f"crm_lead_barriera_riservatezza_{proposta['operazione']}"]
            esito = current_app.make_response(handler(
                proposta["id"], dati_lex=proposta["dati"], stato_atteso=proposta["prima"],
            ))
            return risposta((esito.get_json() or {}).get("message") or "L’operazione sulla barriera non è riuscita.")
        if conferma_decisione:
            esito = current_app.make_response(current_app.view_functions["crm_lead_decisione_conflitto"](
                proposta["id"], dati_lex=proposta["dati"], revisione_attesa=proposta["revisione"],
            ))
            return risposta((esito.get_json() or {}).get("message") or "La decisione non è stata registrata.")
        if conferma_completamento or conferma_modifica_verifica:
            operazione = "aggiorna" if conferma_modifica_verifica else "conferma"
            esito = current_app.make_response(current_app.view_functions[f"crm_lead_antiriciclaggio_{operazione}"](
                proposta["id"], proposta["verifica"], dati_lex=proposta["dati"], revisione_attesa=proposta["revisione"],
            ))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("message") or "L’adeguata verifica non è stata aggiornata.")
            return risposta(dati["message"], [{"type": "actions", "items": [{
                "label": "Mostra la scheda di adeguata verifica",
                "prompt": f"Mostra l’adeguata verifica dell’incarico in arrivo ID {proposta['id']}",
            }]}])
        if conferma_verifica:
            esito = current_app.make_response(current_app.view_functions["crm_lead_antiriciclaggio_avvia"](
                proposta["id"], dati_lex=proposta["dati"], cliente_atteso=proposta["cliente"],
            ))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("message") or "L’adeguata verifica non è stata avviata.")
            return risposta(dati["message"], [{"type": "actions", "items": [{
                "label": "Mostra la scheda di adeguata verifica",
                "prompt": f"Mostra l’adeguata verifica dell’incarico in arrivo ID {proposta['id']}",
            }]}])
        if conferma_conversione:
            esito = current_app.make_response(current_app.view_functions["crm_lead_converti"](
                proposta["id"], campi_attesi=proposta["prima"],
            ))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("message") or "La conversione non è riuscita.")
            return risposta(dati["message"], [{"type": "actions", "items": [{
                "label": "Apri l’anagrafica cliente", "href": dati["next"]["cliente"],
            }]}])
        if conferma_correzione:
            esito = current_app.make_response(current_app.view_functions["crm_lead_aggiorna"](
                proposta["id"], dati_lex=proposta["dati"], campi_attesi=proposta["prima"],
            ))
            return risposta((esito.get_json() or {}).get("message") or "L’incarico non è stato aggiornato.")
        if conferma_nuovo:
            esito = current_app.make_response(current_app.view_functions["crm_lead_nuovo"](dati_lex=proposta["dati"]))
            dati = esito.get_json() or {}
            if not dati.get("ok"):
                return risposta(dati.get("message") or "L’incarico non è stato registrato.")
            return risposta(dati["message"], [{"type": "actions", "items": [{
                "label": "Mostra la scheda", "prompt": f"Mostra incarico in arrivo ID {dati['leadId']}",
            }]}])
        esito = current_app.make_response(current_app.view_functions["crm_lead_stato"](
            proposta["id"], dati_lex=proposta["dati"], stato_atteso=proposta["prima"],
        ))
        return risposta((esito.get_json() or {}).get("message") or "Lo stato non è stato aggiornato.")

    if nuovo:
        return _proponi_nuovo_incarico(risposta, contesto, nuovo[1])

    fonte = {"type": "actions", "items": [{"label": "Apri Nuovi incarichi in arrivo", "href": "/crm"}]}
    filtri = {}
    if lista:
        filtri = {k: v for k, v in {
            "cliente": lista["cliente"], "stato": (lista["stato"] or "").upper(), "q": (lista["nome"] or "").strip(),
        }.items() if v}
        if filtri:
            fonte["items"][0]["href"] += "?" + urlencode(filtri)
    esito = current_app.make_response(current_app.view_functions["crm_pipeline_payload"](filtri_lex=filtri))
    dati = esito.get_json() or {}
    if esito.status_code == 403 and filtri.get("cliente"):
        return risposta(dati.get("message") or "Cliente non disponibile con il profilo attivo.")
    if esito.status_code != 200 or dati.get("source") != "repository_reali":
        return risposta("Gli incarichi in arrivo sono temporaneamente indisponibili.", [fonte])

    colonne = dati["columns"]
    if completa_verifica:
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == completa_verifica[1].casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        return _proponi_completamento(risposta, contesto, esatti[0], completa_verifica[2], completa_verifica[3])

    if avvia_verifica or modifica_verifica:
        richiesta_verifica = avvia_verifica or modifica_verifica
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == richiesta_verifica[1].casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        return _proponi_verifica(risposta, contesto, esatti[0], richiesta_verifica[2], modifica=bool(modifica_verifica))

    if converti:
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == converti[1].casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        return _proponi_conversione(risposta, contesto, esatti[0])

    if correggi:
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == correggi[1].casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        return _proponi_correzione(risposta, contesto, esatti[0], correggi[2])

    if modifica_barriera:
        azione, identificativo, campi = modifica_barriera.groups()
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == identificativo.casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        return _proponi_barriera(risposta, contesto, esatti[0], azione.casefold(), campi)

    if decisione:
        scelta, identificativo, motivazione = decisione.groups()
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == identificativo.casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        return _proponi_decisione(risposta, contesto, esatti[0], scelta, motivazione)

    if conflitti:
        esatti = [voce for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == conflitti[1].casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        identificativo = esatti[0]["id"]
        esito = current_app.make_response(current_app.view_functions["crm_lead_verifica_conflitti"](identificativo))
        risultato = esito.get_json() or {}
        if not risultato.get("ok"):
            return risposta(risultato.get("message") or "Verifica conflitti non disponibile.", [fonte])
        scheda = _scheda(esatti[0]["denominazione"], [
            ("ID", identificativo), ("Esito", risultato["message"]),
            ("Riscontri", len(risultato["esito"].get("riscontri") or [])),
        ])
        scheda["actions"] = [{
            "label": "Mostra la scheda aggiornata", "prompt": f"Mostra incarico in arrivo ID {identificativo}",
        }]
        return risposta("Verifica conflitti registrata nel CRM.", [scheda, fonte])

    if modifica:
        codice, stato, motivo = modifica.groups()
        stato = stato.upper()
        esatti = [(colonna, voce) for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == codice.casefold()]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        colonna, voce = esatti[0]
        destinazione = next((riga for riga in colonne if riga["stato"] == stato), None)
        if destinazione is None:
            return risposta("Lo stato richiesto non è riconosciuto.", [fonte])
        if colonna["stato"] == stato:
            return risposta("L’incarico è già nello stato richiesto.", [fonte])
        if stato == "PERSO" and not motivo:
            return risposta("Indica il motivo della chiusura con «; motivo: …».", [fonte])
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": voce["id"], "prima": colonna["stato"],
            "dati": {"stato": stato, "motivoPerso": motivo or ""},
        })
        scheda = _scheda(voce["denominazione"], [
            ("ID", voce["id"]), ("Stato attuale", colonna["label"]),
            ("Nuovo stato", destinazione["label"]), ("Motivo", motivo),
        ])
        scheda["actions"] = [{"label": "Conferma cambio di stato", "prompt": f"Conferma stato incarico {nonce}"}]
        return risposta("Verifica l’incarico e conferma il cambio di stato.", [scheda, fonte])

    if riepilogo:
        totali = dati["summary"]
        schede = [_scheda("Riepilogo incarichi in arrivo", [
            ("Totale", totali["totale"]), ("Aperti", totali["aperti"]),
            ("Vinti", totali["vinti"]), ("Persi", totali["persi"]),
            ("Conversione", f"{totali['tassoConversione']:.0%}"),
        ]), _scheda("Incarichi per fonte", [(riga["label"], riga["count"]) for riga in totali["perFonte"]])]
        return risposta("Riepilogo degli incarichi in arrivo.", [*schede, fonte])

    if dettaglio or verifica_registrata or lista_ue or barriera or riscontri_conflitti:
        riferimento = (dettaglio or verifica_registrata or lista_ue or barriera or riscontri_conflitti)[1].casefold()
        esatti = [(colonna, voce) for colonna in colonne for voce in colonna["leads"]
                  if voce["id"].casefold() == riferimento]
        if len(esatti) != 1:
            return risposta("L’incarico indicato non è disponibile.", [fonte])
        colonna, voce = esatti[0]
        if barriera:
            dati_barriera = voce["barrieraRiservatezza"]
            scheda = _scheda(voce["denominazione"], [
                ("ID incarico", voce["id"]), ("Stato", dati_barriera["label"]),
                ("Titolo", dati_barriera["titolo"]), ("Motivazione", dati_barriera["motivazione"]),
                ("Utenti autorizzati", ", ".join(dati_barriera["utentiAutorizzati"])),
            ])
            return risposta("Barriera di riservatezza registrata nel CRM.", [scheda, fonte])
        if lista_ue:
            identificativo = voce["antiriciclaggio"]["id"]
            if not identificativo:
                return risposta("Avvia la scheda di adeguata verifica prima del controllo.", [fonte])
            esito = current_app.make_response(current_app.view_functions["crm_lead_antiriciclaggio_screening_ue"](
                voce["id"], identificativo,
            ))
            risultato = esito.get_json() or {}
            evidenza = risultato.get("evidenza")
            schede = [_scheda("Controllo sulla lista UE", [
                ("Esito", evidenza.get("outcome")), ("Verificato il", evidenza.get("checked_at")),
                ("Fonte", evidenza.get("source_url")), ("Versione della fonte", evidenza.get("source_version")),
                ("Impronta della fonte", evidenza.get("snapshot_hash")), ("Riscontri", len(evidenza.get("matches") or [])),
            ])] if evidenza else []
            return risposta(risultato.get("message") or "Controllo sulla lista UE non disponibile.", [*schede, fonte])
        if riscontri_conflitti:
            conflitto = voce["conflitto"]
            riscontri = conflitto["riscontri"]
            pagina = int(riscontri_conflitti[2] or 1)
            pagine = max(1, (len(riscontri) + _PER_PAGINA - 1) // _PER_PAGINA)
            if pagina > pagine:
                return risposta(f"Ultima pagina dei riscontri disponibile {pagine}.", [fonte])
            schede = [_scheda(voce["denominazione"], [
                ("ID incarico", voce["id"]), ("Verifica registrata", conflitto["label"]),
                ("Decisione sui conflitti", conflitto["clearance"]["label"]),
            ])]
            primo = (pagina - 1) * _PER_PAGINA
            for riscontro in riscontri[primo:primo + _PER_PAGINA]:
                tipo = {"controparte": "Controparte", "cliente_esistente": "Cliente"}.get(riscontro["tipo"], "Soggetto")
                schede.append(_scheda(riscontro["etichetta"], [
                    ("Tipo", tipo), ("Ruolo", riscontro["ruolo"]),
                    ("Corrispondenza", "Certa" if riscontro["certo"] else "Omonimia"),
                ]))
            for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
                if 1 <= numero <= pagine:
                    fonte["items"].append({
                        "label": etichetta,
                        "prompt": f"Mostra i riscontri dei conflitti dell’incarico in arrivo ID {voce['id']} pagina {numero}",
                    })
            return risposta(f"Riscontri registrati {len(riscontri)}. Pagina {pagina} di {pagine}.", [*schede, fonte])

        if verifica_registrata:
            schede = _schede_adeguata_verifica(voce)
            if puo_scrivere and voce["antiriciclaggio"]["id"]:
                schede[0]["actions"] = [{
                    "label": "Verifica lista UE", "prompt": f"Verifica la lista UE dell’incarico in arrivo ID {voce['id']}",
                }]
            return risposta("Adeguata verifica registrata nel CRM.", [*schede, fonte])
        scheda = _scheda(voce["denominazione"], [
            ("ID", voce["id"]), ("Stato", colonna["label"]), ("Fonte", voce["fonteLabel"]),
            ("Creato il", voce["creatoIl"]), ("Materia", voce["materia"]), ("Esigenza", voce["esigenza"]),
            ("Referente", voce["referente"]), ("Email", voce["email"]), ("Telefono", voce["telefono"]),
            ("Codice fiscale", voce["codiceFiscale"]), ("Partita IVA", voce["partitaIva"]),
            ("Note", voce["note"]), ("Motivo chiusura", voce["motivoPerso"]),
            ("Verifica conflitti", voce["conflitto"]["label"]), ("Adeguata verifica", voce["antiriciclaggio"]["label"]),
            ("Decisione sui conflitti", voce["conflitto"]["clearance"]["label"]),
        ])
        scheda["actions"] = [{
            "label": "Mostra adeguata verifica", "prompt": f"Mostra l’adeguata verifica dell’incarico in arrivo ID {voce['id']}",
        }]
        scheda["actions"].append({
            "label": "Mostra barriera di riservatezza",
            "prompt": f"Mostra la barriera di riservatezza dell’incarico in arrivo ID {voce['id']}",
        })
        if voce["conflitto"]["verificato"]:
            scheda["actions"].append({
                "label": "Leggi i riscontri dei conflitti",
                "prompt": f"Mostra i riscontri dei conflitti dell’incarico in arrivo ID {voce['id']}",
            })
        if puo_scrivere:
            scheda["actions"].append({
                "label": "Verifica conflitti", "prompt": f"Verifica i conflitti dell’incarico in arrivo ID {voce['id']}",
            })
        scheda["actions"].append({
            "label": "Apri questo incarico in IUSENTRA",
            "href": "/crm?" + urlencode({"incarico": voce["id"]}),
        })
        if cliente_id := voce["clienteId"]:
            from web.services.clienti_visibilita import cliente_visibile

            if cliente_visibile(cliente_id):
                scheda["fields"].append({"label": "ID cliente collegato", "value": cliente_id})
                scheda["actions"].extend([
                    {"label": "Leggi l’anagrafica del cliente collegato",
                     "prompt": f"Leggi l’anagrafica del cliente ID {cliente_id}"},
                    {"label": "Apri la cartella del cliente collegato",
                     "href": f"/clienti/{quote(cliente_id, safe='')}/cartella"},
                ])
        return risposta("Scheda dell’incarico in arrivo.", [scheda, fonte])

    stato = filtri.get("stato", "")
    if stato and not any(colonna["stato"] == stato for colonna in colonne):
        return risposta("Lo stato richiesto non è riconosciuto.", [fonte])
    elenco = [(colonna, voce) for colonna in colonne if not stato or colonna["stato"] == stato
              for voce in colonna["leads"]]
    pagina = int(lista["pagina"] or 1)
    pagine = max(1, (len(elenco) + _PER_PAGINA - 1) // _PER_PAGINA)
    if pagina > pagine:
        return risposta(f"Ultima pagina disponibile {pagine}.", [fonte])
    schede = []
    primo = (pagina - 1) * _PER_PAGINA
    for colonna, voce in elenco[primo:primo + _PER_PAGINA]:
        scheda = _scheda(voce["denominazione"], [
            ("ID", voce["id"]), ("Stato", colonna["label"]), ("Materia", voce["materia"]),
            ("Referente", voce["referente"]),
        ])
        scheda["actions"] = [
            {"label": "Mostra la scheda", "prompt": f"Mostra incarico in arrivo ID {voce['id']}"},
            {"label": "Apri questo incarico in IUSENTRA",
             "href": "/crm?" + urlencode({**filtri, "incarico": voce["id"]})},
        ]
        schede.append(scheda)
    comando = testo[:lista.start("pagina") - len(" pagina ")] if lista["pagina"] else testo.rstrip(".!?")
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            fonte["items"].append({"label": etichetta, "prompt": f"{comando} pagina {numero}"})
    return risposta(f"Incarichi trovati {len(elenco)}. Pagina {pagina} di {pagine}.", [*schede, fonte])


def _proponi_nuovo_incarico(risposta, contesto, testo):
    from pct.crm_intake import FONTI_LEAD

    try:
        dati, riepilogo = _leggi_campi(testo, _CAMPI_NUOVO)
    except ValueError as exc:
        return risposta(str(exc))
    if "denominazione" not in dati:
        return risposta("Indica la denominazione del contatto.")
    if "fonte" in dati:
        dati["fonte"] = dati["fonte"].casefold()
        if dati["fonte"] not in FONTI_LEAD:
            return risposta("La fonte indicata non è riconosciuta dal CRM.")
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_NUOVO, nonce, {"contesto": contesto, "creato": time.time(), "dati": dati})
    scheda = _scheda("Nuovo incarico in arrivo", riepilogo)
    scheda["actions"] = [{"label": "Conferma nuovo incarico", "prompt": f"Conferma nuovo incarico {nonce}"}]
    return risposta("Verifica i dati prima di registrare il contatto.", [scheda])


def _leggi_campi(testo, campi):
    dati = {}
    riepilogo = []
    for parte in testo.split(";"):
        etichetta, separatore, valore = parte.partition(":")
        campo = campi.get(etichetta.strip().casefold())
        valore = valore.strip()
        if not separatore or not campo or campo in dati or not valore or len(valore) > 2000:
            raise ValueError("Indica campi distinti nel formato «denominazione: valore», separati da punto e virgola.")
        dati[campo] = valore
        riepilogo.append((etichetta.strip().capitalize(), valore))
    return dati, riepilogo


def _proponi_correzione(risposta, contesto, voce, testo):
    if voce["clienteId"]:
        return risposta("Il contatto è già un cliente. Modifica l’anagrafica collegata.")
    try:
        dati, riepilogo = _leggi_campi(testo, _CAMPI_CORREZIONE)
    except ValueError as exc:
        return risposta(str(exc))
    prima = {_ATTRIBUTI_FISCALI.get(campo, campo): voce[campo] for campo in dati}
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_CORREZIONE, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce["id"], "dati": dati, "prima": prima,
    })
    scheda = _scheda(voce["denominazione"], [("ID", voce["id"]), *riepilogo])
    scheda["actions"] = [{"label": "Conferma correzione incarico", "prompt": f"Conferma correzione incarico {nonce}"}]
    return risposta("Verifica i campi prima di aggiornare l’incarico.", [scheda])


def _proponi_conversione(risposta, contesto, voce):
    if voce["clienteId"]:
        return risposta("Il contatto è già collegato a un cliente.")
    if not voce["conflitto"]["verificato"]:
        return risposta("Esegui la verifica conflitti prima di convertire il contatto.")
    if not voce["conflitto"]["clearance"]["convertibile"]:
        return risposta("Il CRM richiede la decisione professionale sul conflitto prima della conversione.")
    campi = {"denominazione": "Denominazione", "codiceFiscale": "Codice fiscale", "partitaIva": "Partita IVA",
             "email": "Email", "telefono": "Telefono", "fonte": "Fonte", "esigenza": "Esigenza"}
    prima = {_ATTRIBUTI_FISCALI.get(campo, campo): voce[campo] for campo in campi}
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_CONVERSIONE, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce["id"], "prima": prima,
    })
    scheda = _scheda(voce["denominazione"], [
        ("ID incarico", voce["id"]), *((label, voce[campo]) for campo, label in campi.items()),
    ])
    scheda["actions"] = [{"label": "Conferma conversione incarico", "prompt": f"Conferma conversione incarico {nonce}"}]
    return risposta("Verifica i dati prima di creare l’anagrafica cliente.", [scheda])


def _schede_adeguata_verifica(voce: dict) -> list[dict]:
    verifica = voce["antiriciclaggio"]
    testata = _scheda(voce["denominazione"], [
        ("ID incarico", voce["id"]), ("ID cliente", voce["clienteId"]),
        ("ID verifica", verifica["id"]), ("Stato", verifica["label"]),
    ])
    if not verifica["id"]:
        return [testata]
    schede = [testata, _scheda("Dati dell’adeguata verifica", [
        ("Prestazione", verifica["prestazione"]), ("Descrizione", verifica["descrizionePrestazione"]),
        ("Scopo e natura", verifica["scopoNatura"]), ("Livello suggerito dal CRM", verifica["suggestedLevel"]),
        ("Livello scelto", verifica["selectedLevel"]), ("Rinnovo", verifica["renewalAt"]),
        ("Cliente PEP", "Sì" if verifica["clientePep"] else "No"),
        ("Paese ad alto rischio", "Sì" if verifica["paeseAltoRischio"] else "No"),
        ("Note", verifica["note"]),
    ])]
    titolare = verifica["titolareEffettivo"]
    if any(titolare.values()):
        schede.append(_scheda("Titolare effettivo registrato", [
            ("Nome", titolare.get("nome")), ("Codice fiscale", titolare.get("codice_fiscale")),
            ("Criterio", titolare.get("criterio")), ("Note", titolare.get("note")),
        ]))
    esito = verifica["screening"]
    if esito["outcome"]:
        schede.append(_scheda("Ultimo controllo registrato", [
            ("Esito", esito["outcome"]), ("Verificato il", esito["checkedAt"]),
            ("Fonte", esito["sourceUrl"]), ("Versione della fonte", esito["sourceVersion"]),
            ("Impronta della fonte", esito["snapshotHash"]), ("Riscontri", esito["matches"]),
        ]))
    return schede


def _proponi_verifica(risposta, contesto, voce, testo, *, modifica):
    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO, PRESTAZIONE_DIFENSIVA

    if not voce["clienteId"]:
        return risposta("Collega il cliente prima di avviare l’adeguata verifica.")
    verifica = voce["antiriciclaggio"]
    if modifica and not (verifica["id"] and verifica.get("revision")):
        return risposta("L’incarico non ha una scheda di adeguata verifica da modificare.")
    if not modifica and verifica["id"]:
        return risposta("L’incarico ha già una scheda di adeguata verifica.")
    try:
        dati, riepilogo = _leggi_campi(testo, _CAMPI_VERIFICA)
    except ValueError as exc:
        return risposta(str(exc))
    if not modifica and (not dati.get("prestazione") or not dati.get("scopoNatura")):
        return risposta("Indica la prestazione e lo scopo del rapporto.")
    if "prestazione" in dati:
        dati["prestazione"] = dati["prestazione"].casefold()
        if dati["prestazione"] not in (*PRESTAZIONI_IN_AMBITO, PRESTAZIONE_DIFENSIVA):
            return risposta("Il codice della prestazione non è riconosciuto dal CRM.")
    for chiave in ("clientePep", "paeseAltoRischio"):
        if chiave in dati:
            valore = dati[chiave].casefold()
            if valore not in {"sì", "si", "no"}:
                return risposta("Indica sì oppure no per i campi PEP e paese ad alto rischio.")
            dati[chiave] = valore != "no"
    titolare = {("note" if k == "note_titolare" else k): dati.pop(k)
                for k in ("nome", "codice_fiscale", "criterio", "note_titolare") if k in dati}
    if titolare:
        dati["titolareEffettivo"] = titolare
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_MODIFICA_VERIFICA if modifica else _AMBITO_VERIFICA, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce["id"], "cliente": voce["clienteId"], "dati": dati,
        "verifica": verifica["id"], "revisione": verifica.get("revision"),
    })
    scheda = _scheda(voce["denominazione"], [("ID cliente", voce["clienteId"]), *riepilogo])
    label = "Conferma modifica adeguata verifica" if modifica else "Conferma avvio adeguata verifica"
    scheda["actions"] = [{"label": label, "prompt": f"{label} {nonce}"}]
    return risposta("Verifica i dati prima di confermare la scheda nel CRM.", [scheda])


def _proponi_completamento(risposta, contesto, voce, livello, motivazione):
    verifica = voce["antiriciclaggio"]
    if not verifica["id"] or not verifica.get("revision"):
        return risposta("L’incarico non ha una scheda di adeguata verifica disponibile.")
    if not verifica["inScope"]:
        return risposta("Il CRM riporta la prestazione come fuori ambito.")
    if verifica["status"] == "COMPLETATA":
        return risposta("L’adeguata verifica è già completata.")
    livello = livello.upper()
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_COMPLETAMENTO, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce["id"], "verifica": verifica["id"],
        "revisione": verifica["revision"], "dati": {"livello": livello, "motivazioneScostamento": motivazione or ""},
    })
    scheda = _scheda(voce["denominazione"], [
        ("ID verifica", verifica["id"]), ("Stato", verifica["label"]),
        ("Livello suggerito dal CRM", verifica["suggestedLevel"]), ("Livello scelto", livello),
        ("Motivazione", motivazione),
    ])
    scheda["actions"] = [{
        "label": "Conferma completamento adeguata verifica", "prompt": f"Conferma completamento adeguata verifica {nonce}",
    }]
    return risposta("Verifica la scheda e conferma il livello scelto.", [scheda])


def _proponi_decisione(risposta, contesto, voce, scelta, motivazione):
    conflitto = voce["conflitto"]
    if not conflitto["verificato"]:
        return risposta("Esegui prima la verifica conflitti.")
    if conflitto["livello"] == "nessuno":
        return risposta("Il CRM non riporta riscontri per questo incarico.")
    motivazione = motivazione.strip()
    if not motivazione or len(motivazione) > 4000:
        return risposta("Indica la motivazione della decisione.")
    clearance = scelta.casefold() == "clearance"
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_DECISIONE, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce["id"], "revisione": conflitto["revision"],
        "dati": {"decisione": "CLEARANCE_CONCESSA" if clearance else "ASTENSIONE", "motivazione": motivazione},
    })
    scheda = _scheda(voce["denominazione"], [
        ("ID incarico", voce["id"]), ("Esito", conflitto["label"]),
        ("Decisione", "Clearance" if clearance else "Astensione"), ("Motivazione", motivazione),
    ])
    scheda["actions"] = [{"label": "Conferma decisione conflitti", "prompt": f"Conferma decisione conflitti {nonce}"}]
    return risposta("Verifica la decisione e la motivazione prima di registrarle.", [scheda])


def _proponi_barriera(risposta, contesto, voce, azione, campi):
    barriera = voce["barrieraRiservatezza"]
    operazione = {"istituisci": "crea", "aggiorna": "aggiorna", "revoca": "revoca"}[azione]
    if operazione == "crea" and barriera["attiva"]:
        return risposta("Il CRM riporta già una barriera attiva per l’incarico.")
    if operazione != "crea" and not barriera["gestibile"]:
        return risposta("Il profilo attivo non può gestire questa barriera.")
    etichette = {"motivazione": "motivazione"}
    if operazione == "crea":
        etichette["titolo"] = "titolo"
    if operazione != "revoca":
        etichette["utenti"] = "utentiAutorizzati"
    try:
        dati, riepilogo = _leggi_campi(campi, etichette)
    except ValueError as exc:
        return risposta(str(exc))
    if "motivazione" not in dati:
        return risposta("Indica la motivazione dell’operazione.")
    if operazione != "revoca":
        utenti = [valore.strip() for valore in dati.get("utentiAutorizzati", "").split(",")]
        if not all(utenti):
            return risposta("Indica gli username autorizzati separandoli con una virgola.")
        dati["utentiAutorizzati"] = utenti
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_BARRIERA, nonce, {
        "contesto": contesto, "creato": time.time(), "id": voce["id"], "operazione": operazione, "dati": dati,
        "prima": [barriera["id"], barriera["attiva"], barriera["motivazione"], sorted(barriera["utentiAutorizzati"])],
    })
    scheda = _scheda(voce["denominazione"], [
        ("Operazione", azione.capitalize()), ("ID incarico", voce["id"]), *riepilogo,
    ])
    scheda["actions"] = [{"label": "Conferma operazione barriera", "prompt": f"Conferma operazione barriera {nonce}"}]
    return risposta("Verifica i dati prima di confermare l’operazione sulla barriera.", [scheda])
