"""Consultazione delle verifiche archiviate nel pannello Antiriciclaggio."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload


def _clienti_antiriciclaggio(riferimento: str) -> list:
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti

    clienti = list(get_clienti().tutti())
    riferimento = normalize_text(riferimento)
    if fiscale := re.fullmatch(r"(codice fiscale|c f|cf|partita iva|p iva) ([a-z0-9]+)", riferimento):
        campo = "partita_iva" if fiscale[1] in {"partita iva", "p iva"} else "codice_fiscale"
        return [cliente for cliente in clienti if normalize_text(getattr(cliente, campo, "")) == fiscale[2]]
    return clienti_per_riferimento(clienti, riferimento)


def antiriciclaggio_http_payload(question: str) -> dict | None:
    from flask import current_app, g, url_for
    from pct.template_atti_lex_service import normalize_text

    match = re.fullmatch(
        r"(?:mostra(?:mi)?|leggi|consulta|scarica) (?:il |la |le |lo |l )?"
        r"(antiriciclaggio|adeguata verifica|verifiche antiriciclaggio|fascicolo antiriciclaggio|storico screening ue)"
        r"(?: id ([a-f0-9]{12}))?"
        r" (?:del|della) cliente (.+?)(?: pagina ([1-9]\d{0,3}))?",
        normalize_text(question),
    )
    if not match:
        return None

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="antiriciclaggio_cliente")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Antiriciclaggio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare il pannello Antiriciclaggio.")
    clienti = _clienti_antiriciclaggio(match[3])
    if not clienti:
        return risposta("Non ho trovato una scheda cliente corrispondente.")
    if len(clienti) > 1:
        return risposta("Più schede corrispondono. Ripeti la richiesta con il codice fiscale o la partita IVA.")
    cliente = clienti[0]
    identificativo = match[2]
    pagina = int(match[4] or 1)
    if match[1] == "storico screening ue":
        if not identificativo:
            return risposta("Indica l’ID della verifica per consultare lo storico dello screening UE.")
        aml = current_app.extensions["core_runtime"]["get_antiriciclaggio"]()
        verifica = aml.get(identificativo.upper())
        if verifica is None or verifica.cliente_id != cliente.id:
            return risposta("Scheda antiriciclaggio non trovata per questo cliente.")
        evidenze = aml.evidenze_screening(verifica.id)
        inizio = (pagina - 1) * 5
        blocchi = []
        for evidenza in evidenze[inizio:inizio + 5]:
            blocchi.extend(_blocchi_evidenza_screening(evidenza, mostra_riscontri=True))
        azioni = []
        comando = f"Mostra lo storico screening UE id {verifica.id} del cliente id {cliente.id}"
        if pagina > 1:
            azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
        if len(evidenze) > inizio + 5:
            azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
        if azioni:
            blocchi.append({"type": "actions", "items": azioni})
        return risposta(
            f"{len(evidenze)} evidenze di screening UE per {cliente.nome_completo}. Pagina {pagina}.",
            blocchi,
        )
    esito = current_app.view_functions["cliente_aml_stato"](cliente.id)
    dati = current_app.make_response(esito).get_json()
    if not dati or not dati.get("ok"):
        return risposta("Il pannello Antiriciclaggio non è disponibile per questo cliente.")
    schede = dati["schede"]
    if identificativo:
        schede = [scheda for scheda in schede if scheda["id"].casefold() == identificativo]
    inizio = (pagina - 1) * 5
    blocchi = []
    for scheda in schede[inizio:inizio + 5]:
        campi = []
        for chiave, etichetta in (
            ("stato_etichetta", "Stato"), ("prestazione_etichetta", "Prestazione"),
            ("scopo_natura", "Scopo e natura"), ("livello_suggerito", "Livello suggerito"),
            ("livello_scelto", "Livello scelto"), ("scadenza_controllo", "Scadenza controllo"),
            ("conservazione_fino_al", "Conservazione fino al"), ("sos_etichetta", "Valutazione SOS"),
        ):
            if valore := scheda.get(chiave):
                campi.append({"label": etichetta, "value": valore})
        blocchi.append({"type": "client_card", "title": f"Verifica {scheda['id']}", "fields": campi})
        if identificativo:
            dettagli = [
                {"label": etichetta, "value": str(scheda[chiave])}
                for chiave, etichetta in (
                    ("descrizione_prestazione", "Descrizione della prestazione"),
                    ("documento_tipo", "Tipo documento"), ("documento_numero", "Numero documento"),
                    ("documento_rilasciato_da", "Ente di rilascio"),
                    ("documento_data_rilascio", "Data di rilascio"), ("documento_scadenza", "Scadenza documento"),
                    ("punteggio_medio", "Punteggio medio"), ("sos_data", "Data valutazione SOS"),
                    ("sos_note", "Note valutazione SOS"), ("note", "Note"),
                ) if scheda.get(chiave) not in ("", None)
            ]
            dettagli.extend(
                {"label": etichetta, "value": "Sì" if scheda[chiave] else "No"}
                for chiave, etichetta in (
                    ("cliente_pep", "Persona politicamente esposta"),
                    ("paese_alto_rischio", "Paese ad alto rischio"),
                    ("impossibile_completare", "Impossibile completare"),
                ) if chiave in scheda
            )
            titolare = scheda.get("titolare_effettivo") or {}
            dettagli.extend(
                {"label": etichetta, "value": titolare[chiave]}
                for chiave, etichetta in (
                    ("nome", "Titolare effettivo"), ("codice_fiscale", "Codice fiscale del titolare"),
                    ("criterio", "Criterio di individuazione"), ("note", "Note sul titolare"),
                ) if titolare.get(chiave)
            )
            blocchi.append({"type": "client_card", "title": "Dettagli della verifica", "fields": dettagli})
            for numero, indice in enumerate(scheda.get("indici", []), 1):
                blocchi.append({
                    "type": "client_card",
                    "title": f"Indicatore {numero} · {indice['descrizione']}",
                    "fields": [
                        {"label": "Area", "value": indice["macro_area"]},
                        {"label": "Punteggio", "value": str(indice["punteggio"])},
                    ],
                    "items": [indice["note"]] if indice.get("note") else [],
                })
            if scheda.get("promemoria"):
                blocchi.append({"type": "client_card", "title": "Promemoria del pannello", "items": scheda["promemoria"]})
        for evidenza in scheda.get("evidenze", []):
            blocchi.extend(_blocchi_evidenza_screening(evidenza, mostra_riscontri=bool(identificativo)))
        azioni = []
        if identificativo and scheda.get("evidenze"):
            azioni.append({
                "label": "Mostra lo storico dello screening UE",
                "prompt": f"Mostra lo storico screening UE id {scheda['id']} del cliente id {cliente.id}",
            })
        if identificativo and utente.ha_permesso("clienti.scrivi"):
            azioni.append({
                "label": "Prepara lo screening UE",
                "prompt": f"Esegui lo screening UE della verifica id {scheda['id']} del cliente id {cliente.id}",
            })
        if not identificativo:
            azioni.append({
                "label": "Mostra i dettagli della verifica",
                "prompt": f"Mostra l’adeguata verifica id {scheda['id']} del cliente id {cliente.id}",
            })
        blocchi.append({"type": "actions", "items": [*azioni, {
            "label": "Scarica il fascicolo antiriciclaggio PDF",
            "href": url_for("cliente_aml_pdf", cliente_id=cliente.id, verifica_id=scheda["id"]),
        }]})
    if not blocchi:
        return risposta(f"Nessuna verifica disponibile in questa pagina per {cliente.nome_completo}.")
    if len(schede) > inizio + 5:
        blocchi.append({"type": "actions", "items": [{
            "label": "Pagina successiva",
            "prompt": f"{re.sub(r' pagina [0-9]+$', '', question.strip())} pagina {pagina + 1}",
        }]})
    return risposta(f"{len(schede)} verifiche registrate per {cliente.nome_completo}. Pagina {pagina}.", blocchi)


def _blocchi_evidenza_screening(evidenza: dict, *, mostra_riscontri: bool) -> list[dict]:
    campi = [
        {"label": etichetta, "value": evidenza[chiave]} for chiave, etichetta in (
            ("outcome", "Esito"), ("checked_at", "Data"), ("subject_label", "Soggetto"),
            ("source_url", "Fonte consultata"), ("source_version", "Versione fonte"),
            ("snapshot_hash", "Impronta della lista"), ("checked_by", "Operatore"), ("note", "Nota"),
        ) if evidenza.get(chiave)
    ]
    riscontri = evidenza.get("matches") or []
    if riscontri:
        campi.append({"label": "Riscontri registrati", "value": str(len(riscontri))})
    blocchi = [{"type": "client_card", "title": "Evidenza di screening registrata", "fields": campi}]
    if mostra_riscontri:
        for numero, riscontro in enumerate(riscontri, 1):
            dettagli = [
                {"label": etichetta, "value": riscontro[chiave]} for chiave, etichetta in (
                    ("entity_id", "ID nella lista"), ("matched_name", "Nome confrontato"),
                    ("match_type", "Tipo di corrispondenza"),
                ) if riscontro.get(chiave)
            ]
            if riscontro.get("aliases"):
                dettagli.append({"label": "Nomi alternativi", "value": ", ".join(riscontro["aliases"])})
            if riscontro.get("manual_review_required"):
                dettagli.append({"label": "Valutazione manuale", "value": "Richiesta"})
            blocchi.append({
                "type": "client_card", "title": f"Possibile riscontro {numero}", "fields": dettagli,
            })
    return blocchi


def scrivi_antiriciclaggio_http_payload(question: str) -> dict | None:
    proposta = re.fullmatch(
        r"(?:avvia|apri) (?:una |l['’])?adeguata verifica (?:del|per il) cliente ([^;\n]+)"
        r"\s*[;\n]\s*prestazione\s+([^;\n]+)\s*[;\n]\s*scopo\s+(.+)",
        question.strip(), re.I | re.S,
    )
    modifica = re.fullmatch(
        r"(?:modifica|aggiorna) (?:l['’]adeguata verifica|la verifica antiriciclaggio) id ([a-f0-9]{12})"
        r" del cliente ([^;\n]+)[;\n]\s*(.+)", question.strip(), re.I | re.S,
    )
    completa = re.fullmatch(
        r"completa (?:l['’]adeguata verifica|la verifica antiriciclaggio) id ([a-f0-9]{12})"
        r" del cliente ([^;\n]+)[;\n]\s*livello\s+(semplificata|ordinaria|rafforzata)"
        r"(?:[;\n]\s*motivazione\s+(.+))?", question.strip(), re.I | re.S,
    )
    screening = re.fullmatch(
        r"(?:avvia|esegui) (?:lo )?screening ue (?:della |per la )?verifica(?: antiriciclaggio)?"
        r" id ([a-f0-9]{12}) del cliente ([^;\n]+)", question.strip(), re.I,
    )
    conferma = re.fullmatch(
        r"conferma (apertura|rettifica|completamento|screening) adeguata verifica ([a-f0-9]{24})", question.strip(), re.I,
    )
    if not (proposta or modifica or completa or screening or conferma):
        return None

    import json
    import secrets
    import time

    from flask import current_app, g, session
    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO, PRESTAZIONE_DIFENSIVA
    from pct.template_atti_lex_service import normalize_text
    from web.services.antiriciclaggio_cliente_runtime import campi_da_richiesta

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    operazione = "apertura"
    if conferma:
        operazione = conferma[1].casefold()
    elif screening:
        operazione = "screening"
    elif completa:
        operazione = "completamento"
    elif modifica:
        operazione = "rettifica"
    ambito = f"{operazione}_adeguata_verifica"

    def risposta(testo, blocco=None):
        payload = direct_answer_payload(question, testo, query_type=ambito)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Antiriciclaggio IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(permesso) for permesso in ("clienti.leggi", "clienti.scrivi")):
        return risposta("Il profilo attivo non consente di scrivere nelle verifiche antiriciclaggio.")

    studio = session.get("tenant_slug")
    if conferma:
        percorso = percorso_conferma(ambito, conferma[2].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if (dati["utente"] != str(utente.id) or dati["studio"] != studio
                    or time.time() - dati["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        if operazione != "apertura":
            handler = {
                "rettifica": "aggiorna_adeguata_verifica",
                "completamento": "completa_adeguata_verifica",
                "screening": "screening_adeguata_verifica",
            }[operazione]
            esito = current_app.extensions[handler](
                dati["cliente"], dati["verifica"], dati["campi"], dati["revisione"],
            )
        else:
            esito = current_app.extensions["avvia_adeguata_verifica"](dati["cliente"], dati["campi"])
        risultato = current_app.make_response(esito).get_json()
        if not risultato["ok"]:
            return risposta(risultato["message"])
        verifica_id = risultato.get("verificaId") or dati["verifica"]
        return risposta(risultato["message"], {
            "type": "actions", "items": [{
                "label": "Mostra la verifica",
                "prompt": f"Mostra l’adeguata verifica id {verifica_id} del cliente id {dati['cliente']}",
            }],
        })

    richiesta_verifica = modifica or completa or screening
    riferimento = richiesta_verifica[2] if richiesta_verifica else proposta[1]
    candidati = _clienti_antiriciclaggio(riferimento)
    if len(candidati) != 1:
        return risposta("Indica una sola scheda cliente per ID, codice fiscale o partita IVA.")
    cliente = candidati[0]
    if richiesta_verifica:
        runtime = current_app.extensions["core_runtime"]
        verifica = runtime["get_antiriciclaggio"]().get(richiesta_verifica[1].upper())
        if verifica is None or verifica.cliente_id != cliente.id:
            return risposta("Scheda antiriciclaggio non trovata per questo cliente.")
        if screening:
            nonce = secrets.token_hex(12)
            crea_conferma(ambito, nonce, {
                "utente": str(utente.id), "studio": studio, "creato": time.time(),
                "cliente": cliente.id, "verifica": verifica.id, "revisione": verifica.to_dict(), "campi": {},
            })
            titolare = verifica.to_dict().get("titolare_effettivo") or {}
            campi = [{"label": "Cliente", "value": cliente.nome_completo}]
            if titolare.get("nome"):
                campi.append({"label": "Titolare effettivo", "value": titolare["nome"]})
            return risposta("Conferma i soggetti da verificare sulla lista consolidata UE.", {
                "type": "client_card", "title": f"Screening UE · Verifica {verifica.id}", "fields": campi,
                "actions": [{
                    "label": "Conferma screening UE", "kind": "mutation", "requires_confirmation": True,
                    "prompt": f"Conferma screening adeguata verifica {nonce}",
                }],
            })
        if completa:
            livello = completa[3].upper()
            motivazione = (completa[4] or "").strip()
            nonce = secrets.token_hex(12)
            crea_conferma(ambito, nonce, {
                "utente": str(utente.id), "studio": studio, "creato": time.time(),
                "cliente": cliente.id, "verifica": verifica.id, "revisione": verifica.to_dict(),
                "campi": {"livello": livello, "motivazioneScostamento": motivazione},
            })
            return risposta("Controlla il livello scelto prima di completare la verifica.", {
                "type": "client_card", "title": f"{cliente.nome_completo} · Verifica {verifica.id}",
                "fields": [
                    {"label": "Livello suggerito dal pannello", "value": verifica.livello_suggerito().value},
                    {"label": "Livello scelto", "value": livello},
                    {"label": "Motivazione", "value": motivazione or "Non indicata"},
                ],
                "actions": [{
                    "label": "Conferma completamento verifica", "kind": "mutation", "requires_confirmation": True,
                    "prompt": f"Conferma completamento adeguata verifica {nonce}",
                }],
            })
        try:
            campi, anteprima = _modifiche_verifica(modifica[3], verifica)
        except ValueError as exc:
            return risposta(str(exc))
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": time.time(),
            "cliente": cliente.id, "verifica": verifica.id, "revisione": verifica.to_dict(), "campi": campi,
        })
        return risposta("Controlla i valori prima di aggiornare la verifica.", {
            "type": "client_card", "title": f"{cliente.nome_completo} · Verifica {verifica.id}", "fields": anteprima,
            "actions": [{
                "label": "Conferma modifica verifica", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma rettifica adeguata verifica {nonce}",
            }],
        })

    prestazioni = {**PRESTAZIONI_IN_AMBITO, PRESTAZIONE_DIFENSIVA: "Difesa in giudizio"}
    richiesta = normalize_text(proposta[2])
    prestazione = next((codice for codice, nome in prestazioni.items()
                        if richiesta in {normalize_text(codice), normalize_text(nome)}), "")
    if not prestazione:
        return risposta("Scegli una prestazione disponibile nel pannello Antiriciclaggio.", {
            "type": "client_card", "title": "Prestazioni", "items": list(prestazioni.values()),
        })
    campi = {"prestazione": prestazione, "scopoNatura": proposta[3].strip()}
    try:
        validati = campi_da_richiesta(campi)
    except ValueError as exc:
        return risposta(str(exc))
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "cliente": cliente.id, "campi": campi,
    })
    return risposta("Controlla cliente, prestazione e scopo prima di aprire la verifica.", {
        "type": "client_card", "title": cliente.nome_completo,
        "fields": [
            {"label": "Prestazione", "value": prestazioni[prestazione]},
            {"label": "Scopo e natura", "value": validati["scopo_natura"]},
        ],
        "actions": [{
            "label": "Conferma apertura verifica", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma apertura adeguata verifica {nonce}",
        }],
    })


def _modifiche_verifica(testo: str, verifica) -> tuple[dict, list[dict]]:
    from datetime import date

    from pct.antiriciclaggio import PRESTAZIONI_IN_AMBITO, PRESTAZIONE_DIFENSIVA
    from pct.template_atti_lex_service import normalize_text
    from web.services.antiriciclaggio_cliente_runtime import SOS, TIPI_DOCUMENTO, campi_da_richiesta

    etichette = {
        "prestazione": ("prestazione", "prestazione"),
        "scopo": ("scopoNatura", "scopo_natura"),
        "descrizione": ("descrizionePrestazione", "descrizione_prestazione"),
        "note": ("note", "note"),
        "tipo documento": ("documentoTipo", "documento_tipo"),
        "numero documento": ("documentoNumero", "documento_numero"),
        "ente rilascio documento": ("documentoRilasciatoDa", "documento_rilasciato_da"),
        "data rilascio documento": ("documentoDataRilascio", "documento_data_rilascio"),
        "scadenza documento": ("documentoScadenza", "documento_scadenza"),
        "cliente pep": ("clientePep", "cliente_pep"),
        "paese ad alto rischio": ("paeseAltoRischio", "paese_alto_rischio"),
        "impossibile completare": ("impossibileCompletare", "impossibile_completare"),
        "valutazione sos": ("sosValutazione", "sos_valutazione"),
        "data sos": ("sosData", "sos_data"),
        "note sos": ("sosNote", "sos_note"),
    }
    titolare = {
        "nome titolare": "nome", "codice fiscale titolare": "codice_fiscale",
        "criterio titolare": "criterio", "note titolare": "note",
    }
    originale = verifica.to_dict()
    campi = {}
    inseriti = {}
    for voce in re.split(r"[;\n]+", testo.strip()):
        match = re.fullmatch(r"\s*([^=]+?)\s*=\s*(.*?)\s*", voce)
        if not match:
            raise ValueError("Indica i campi nel formato «scopo = testo» oppure «note = testo».")
        campo, valore = normalize_text(match[1]), match[2]
        if campo in inseriti:
            raise ValueError(f"Indica una sola volta il campo {campo}.")
        inseriti[campo] = valore
        if campo in titolare:
            valori_titolare = campi.setdefault("titolareEffettivo", dict(originale.get("titolare_effettivo") or {}))
            valori_titolare[titolare[campo]] = valore
            continue
        if indice := re.fullmatch(r"indice ([1-9][0-9]*) (punteggio|note|descrizione)", campo):
            righe = campi.setdefault("indici", originale["indici"])
            posizione = int(indice[1]) - 1
            if posizione >= len(righe):
                raise ValueError(f"La scheda contiene {len(righe)} indicatori di rischio.")
            righe[posizione][indice[2]] = valore
            continue
        if campo not in etichette:
            disponibili = ", ".join([*etichette, *titolare, "indice 1 punteggio", "indice 1 note", "indice 1 descrizione"])
            raise ValueError(f"Campo non riconosciuto: {campo}. Campi disponibili: {disponibili}.")
        chiave, _ = etichette[campo]
        if campo in {"cliente pep", "paese ad alto rischio", "impossibile completare"}:
            if normalize_text(valore) not in {"si", "no"}:
                raise ValueError(f"Per {campo} indica sì oppure no.")
            valore = normalize_text(valore)
        elif campo in {"data rilascio documento", "scadenza documento", "data sos"} and valore:
            try:
                valore = date.fromisoformat(valore).isoformat()
            except ValueError:
                raise ValueError(f"Per {campo} usa una data valida nel formato AAAA-MM-GG.") from None
        elif campo in {"prestazione", "tipo documento", "valutazione sos"}:
            opzioni = {
                "prestazione": {**PRESTAZIONI_IN_AMBITO, PRESTAZIONE_DIFENSIVA: "Difesa in giudizio"},
                "tipo documento": {"": "", **{tipo: tipo for tipo in TIPI_DOCUMENTO}},
                "valutazione sos": SOS,
            }[campo]
            codice = next((k for k, nome in opzioni.items() if normalize_text(valore) in
                           {normalize_text(k), normalize_text(nome)}), None)
            if codice is None:
                raise ValueError(f"Valore non riconosciuto per {campo}.")
            valore = codice
        campi[chiave] = valore
    validati = campi_da_richiesta(campi, verifica)
    anteprima = []
    for campo in inseriti:
        if campo in etichette:
            valore = validati[etichette[campo][1]]
        elif campo in titolare:
            valore = validati["titolare_effettivo"][titolare[campo]]
        else:
            _, numero, proprieta = campo.split()
            valore = validati["indici"][int(numero) - 1][proprieta]
        if isinstance(valore, bool):
            valore = "Sì" if valore else "No"
        anteprima.append({"label": campo.capitalize(), "value": str(valore) if valore != "" else "Da svuotare"})
    return campi, anteprima
