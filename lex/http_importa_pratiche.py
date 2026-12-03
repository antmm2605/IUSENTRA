"""Consultazione in Lex dei pacchetti e dell’avanzamento dell’importazione nativa."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_ELENCO = re.compile(r"(?:mostra|elenca|leggi) (?:i )?pacchetti (?:per importare pratiche|di importazione pratiche)", re.I)
_DETTAGLIO = re.compile(
    r"(?:mostra|leggi|apri) (?:l[’']anteprima|lo stato) (?:del pacchetto|dell[’']importazione) pratiche id ([a-f0-9]{32})", re.I,
)
_INVENTARIO = re.compile(
    r"(?P<azione>mostra|leggi|elenca) (?P<tipo>l[’']inventario|le pratiche)"
    r" del pacchetto pratiche id (?P<id>[a-f0-9]{32})(?: pagina (?P<pagina>[1-9][0-9]{0,5}))?"
    r'(?: con filtro "(?P<filtro>[^"\r\n]{1,120})")?', re.I,
)
_CATEGORIE = {"PRATICHE": "Pratica", "NOMI": "Anagrafica", "TAVOLA": "Parte",
              "TESTI": "Documento", "EMAILS": "Comunicazione", "AGENDA": "Appuntamento",
              "FILE": "File", "ARCHIVIO": "Voce di archivio"}
_OPZIONI_CONTENUTO = {
    "documenti": "documents", "comunicazioni": "emails", "appuntamenti": "appointments",
}
_CATEGORIA_OPZIONE = r"(?:documenti|comunicazioni|appuntamenti)"
_VOCE_ESCLUDIBILE = r"(?:TESTI|EMAILS|AGENDA):[0-9]+"
_ASSEGNAZIONE = r"FILE:[0-9]+=[0-9]+"
_IMPORTAZIONE = re.compile(
    r"importa (?:tutte le pratiche|(?:le )?pratiche id (?P<pratiche>[0-9]+(?: *, *[0-9]+)*))"
    r" dal pacchetto id (?P<pacchetto>[a-f0-9]{32})"
    rf"(?: senza (?P<senza>{_CATEGORIA_OPZIONE}(?: *, *{_CATEGORIA_OPZIONE})*))?"
    rf"(?: escludi (?P<escludi>{_VOCE_ESCLUDIBILE}(?: *, *{_VOCE_ESCLUDIBILE})*))?"
    rf"(?: associa (?P<associa>{_ASSEGNAZIONE}(?: *, *{_ASSEGNAZIONE})*))?"
    r"(?P<recupera> analizza gli originali senza pratica)?"
    r"(?P<parziale> anche se incompleto)?", re.I,
)
_CONFERMA = re.compile(r"conferma importazione pratiche ([a-f0-9]{24})", re.I)
_AMBITO = "importa_pratiche"
_CAMPI = (
    ("Pratiche", "matters"), ("Pratiche attive", "activeMatters"), ("Pratiche archiviate", "archivedMatters"),
    ("Clienti e parti", "people"), ("Documenti disponibili", "documentFilesFound"),
    ("Documenti mancanti", "documentFilesMissing"), ("Comunicazioni disponibili", "emailFilesFound"),
    ("Comunicazioni mancanti", "emailFilesMissing"), ("Appuntamenti", "appointments"),
)
_STATI = {
    "idle": "Importazione non avviata", "running": "In corso", "complete": "Completata",
    "partial": "Parziale", "failed": "Fallita", "interrupted": "Interrotta",
}


def importa_pratiche_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    elenco = _ELENCO.fullmatch(testo)
    dettaglio = _DETTAGLIO.fullmatch(testo)
    inventario = _INVENTARIO.fullmatch(testo)
    importa = _IMPORTAZIONE.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (elenco or dettaglio or inventario or importa or conferma):
        return None

    from web.blueprints.api_v1_react import (
        _puo_importare_studio_telematico, _studio_telematico_import_page,
        studio_telematico_import_progress, studio_telematico_stored_preview,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="importa_pratiche")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Importa pratiche", "renderer_blocks": blocchi}
        return payload

    if not _puo_importare_studio_telematico():
        return risposta("Il profilo attivo non consente di consultare i pacchetti di importazione.")

    fonte = {"type": "actions", "title": "Importa pratiche", "items": [
        {"label": "Apri Importa pratiche", "href": "/importa-pratiche"},
    ]}
    if elenco:
        fonte["items"].append({"label": "Prepara dal PC", "prompt": "Prepara un pacchetto pratiche dal PC"})
        pacchetti = _studio_telematico_import_page()["storedPackages"]
        return risposta(
            "Ho recuperato i pacchetti recenti conservati per lo studio." if pacchetti
            else "Lo studio non ha pacchetti di importazione conservati.",
            [*[_scheda_pacchetto(p) for p in pacchetti], fonte],
        )

    if importa or conferma:
        return _esegui_importazione(importa, conferma, risposta, fonte)

    import_id = (inventario["id"] if inventario else dettaglio[1]).lower()
    anteprima = current_app.make_response(studio_telematico_stored_preview(import_id)).get_json() or {}
    if not anteprima.get("ok"):
        return risposta("Il pacchetto non è disponibile o non è leggibile nello studio attivo.", [fonte])
    if inventario:
        return _mostra_inventario(anteprima, inventario, risposta, fonte)
    progresso = current_app.make_response(studio_telematico_import_progress(import_id)).get_json() or {}
    stato = _scheda("Stato dell’importazione", [
        ("Stato", _STATI.get(progresso.get("status"), "Non disponibile")),
        ("Fase", progresso.get("phase")), ("Elaborati", progresso.get("done")), ("Totale", progresso.get("total")),
    ])
    return risposta("Ho recuperato l’anteprima del pacchetto e lo stato dell’importazione.", [
        _scheda_pacchetto(anteprima, dettaglio=True), stato, fonte,
    ])


def _scheda_pacchetto(pacchetto: dict, *, dettaglio: bool = False) -> dict:
    identificativo = pacchetto["importId"]
    analisi = pacchetto.get("analysis") or {}
    riepilogo = analisi.get("summary") or {}
    copertura = analisi.get("fileCoverage") or {}
    scheda = _scheda(pacchetto.get("sourceName") or "Pacchetto", [
        ("ID pacchetto", identificativo), ("Conservato il", pacchetto.get("createdAt")),
        *[(label, riepilogo.get(chiave)) for label, chiave in _CAMPI],
        ("Originali senza pratica", copertura.get("unassigned")),
    ])
    if dettaglio:
        scheda["actions"] = [{
            "label": "Scarica il pacchetto originale", "kind": "download",
            "href": f"/api/v1/ui/import/quickorganizer/{identificativo}/pacchetto",
        }]
        scheda["actions"].extend([
            {"label": "Mostra le pratiche", "prompt": f"Mostra le pratiche del pacchetto pratiche ID {identificativo}"},
            {"label": "Mostra l’inventario", "prompt": f"Mostra l’inventario del pacchetto pratiche ID {identificativo}"},
        ])
        if riepilogo.get("matters"):
            scheda["actions"].append({
                "label": "Proponi importazione di tutte le pratiche",
                "prompt": f"Importa tutte le pratiche dal pacchetto ID {identificativo}",
            })
        if riepilogo.get("matters") and copertura.get("unassigned"):
            scheda["actions"].append({
                "label": "Proponi importazione con analisi degli originali",
                "prompt": f"Importa tutte le pratiche dal pacchetto ID {identificativo} analizza gli originali senza pratica anche se incompleto",
            })
    else:
        scheda["actions"] = [{
            "label": "Mostra anteprima e stato", "prompt": f"Mostra l’anteprima del pacchetto pratiche ID {identificativo}",
        }]
    return scheda


def _mostra_inventario(anteprima, richiesta, risposta, fonte):
    id_pacchetto = anteprima["importId"]
    analisi = anteprima.get("analysis") or {}
    solo_pratiche = richiesta["tipo"].casefold() == "le pratiche"
    righe = (analisi.get("samples") or {}).get("matters") if solo_pratiche else analisi.get("inventory")
    filtro = (richiesta["filtro"] or "").strip().casefold()
    righe = [r for r in righe or [] if not filtro or filtro in " ".join(
        str(r.get(chiave) or "") for chiave in ("id", "title", "label", "category", "matterId", "object")
    ).casefold()]
    if not righe:
        return risposta("Nessuna voce corrisponde alla richiesta nel pacchetto.", [fonte])
    per_pagina = 15
    pagine = (len(righe) + per_pagina - 1) // per_pagina
    pagina = int(richiesta["pagina"] or 1)
    if pagina > pagine:
        return risposta(f"Le voci trovate occupano {pagine} pagine.", [fonte])

    schede = []
    for riga in righe[(pagina - 1) * per_pagina:pagina * per_pagina]:
        if solo_pratiche:
            id_pratica = str(riga["id"])
            scheda = _scheda(riga["title"], [
                ("ID pratica", id_pratica), ("Oggetto", riga.get("object")),
                ("Stato", riga.get("status")), ("R.G.", riga.get("rgLabel")),
            ])
            if re.fullmatch(r"[0-9]+", id_pratica):
                scheda["actions"] = [{
                    "label": "Proponi importazione di questa pratica",
                    "prompt": f"Importa pratiche ID {id_pratica} dal pacchetto ID {id_pacchetto}",
                }]
        else:
            categoria = riga.get("category")
            scheda = _scheda(riga["label"], [
                ("Categoria", _CATEGORIE.get(categoria, categoria)), ("ID voce", riga.get("id")),
                ("ID pratica", riga.get("matterId") if riga.get("matterId") != "0" else None),
                ("Dimensione in byte", riga.get("size") or None),
                ("Associato a una pratica", "Sì" if riga.get("assigned") else "No" if categoria == "FILE" else None),
            ])
            if file := re.fullmatch(r"FILE:([0-9]+)", str(riga.get("id") or "")):
                scheda["actions"] = [{
                    "label": "Scarica originale", "kind": "download",
                    "href": f"/api/v1/ui/import/quickorganizer/{id_pacchetto}/originale/{file[1]}",
                }]
        schede.append(scheda)

    tipo = "le pratiche" if solo_pratiche else "l’inventario"
    suffisso = f' con filtro "{richiesta["filtro"]}"' if richiesta["filtro"] else ""
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            fonte["items"].append({
                "label": etichetta,
                "prompt": f"Mostra {tipo} del pacchetto pratiche ID {id_pacchetto} pagina {numero}{suffisso}",
            })
    return risposta(f"Pagina {pagina} di {pagine}. Voci trovate: {len(righe)}.", [*schede, fonte])


def _esegui_importazione(importa, conferma, risposta, fonte):
    from web.blueprints.api_v1_react import (
        _studio_telematico_staging_root, _tenant_runtime_label, studio_telematico_import_run,
    )
    from web.services.quickorganizer_import import (
        QuickOrganizerImportError, _sha256_file, analyze_quickorganizer_package,
        load_staged_package, select_quickorganizer_package,
    )

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi con un profilo autorizzato per importare le pratiche.")
    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = current_app.make_response(studio_telematico_import_run(import_payload=proposta["payload"])).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("errore") or "L’importazione non è stata completata.", [fonte])
            riepilogo = esito.get("summary") or {}
            recupero = esito.get("recovery") or {}
            scheda = _scheda("Risultato dell’importazione", [
                ("Pratiche create", riepilogo.get("mattersCreated")),
                ("Pratiche aggiornate", riepilogo.get("mattersUpdated")),
                ("Documenti importati", riepilogo.get("documentsImported")),
                ("Comunicazioni importate", riepilogo.get("emailsImported")),
                ("Originali associati e salvati", recupero.get("recovered")),
                ("Originali già presenti", recupero.get("alreadyPreserved")),
                ("Originali da verificare", len(recupero.get("pending") or [])),
            ])
            scheda["actions"] = [
                {"label": str(voce.get("title") or "Apri il fascicolo"), "href": voce["href"]}
                for voce in esito.get("matters") or []
                if re.fullmatch(r"/fascicoli/[a-zA-Z0-9_-]+", str(voce.get("href") or ""))
            ]
            messaggio = "Importazione completata." if esito.get("complete") else "Importazione parziale completata."
            da_verificare = [
                _scheda(voce.get("name") or "Originale da verificare", [("Motivo", voce.get("reason"))])
                for voce in (recupero.get("pending") or [])[:15]
            ]
            return risposta(messaggio, [scheda, *da_verificare, fonte])

        import_id = importa["pacchetto"].lower()
        pacchetto, stage = load_staged_package(_studio_telematico_staging_root(), import_id)
        impronta = _sha256_file(pacchetto.source_path)
        ids = list(dict.fromkeys(_lista_opzioni(importa["pratiche"])))
        senza = [voce.casefold() for voce in _lista_opzioni(importa["senza"])]
        escluse = [voce.upper() for voce in _lista_opzioni(importa["escludi"])]
        associazioni = dict(voce.upper().split("=") for voce in _lista_opzioni(importa["associa"]))
        recupera = bool(importa["recupera"])
        selezione = None
        if ids or senza or escluse or associazioni:
            id_selezionati = ids or [
                str(voce["id"]) for voce in analyze_quickorganizer_package(pacchetto)["samples"]["matters"]
            ]
            selezione = {
                "matterIds": id_selezionati,
                "unassigned": bool(associazioni) or recupera,
                "excludedIds": escluse,
                "fileAssignments": associazioni,
                **{_OPZIONI_CONTENUTO[voce]: False for voce in senza},
            }
        analisi = analyze_quickorganizer_package(select_quickorganizer_package(pacchetto, selezione))
        parziale = bool(importa["parziale"])
        scheda = _scheda_pacchetto({**stage, "analysis": analisi}, dettaglio=True)
        scheda["actions"] = scheda["actions"][:1]
        if not analisi.get("canImportComplete") and not parziale:
            return risposta("Il pacchetto selezionato risulta incompleto. Completa i file oppure aggiungi «anche se incompleto» alla richiesta.", [scheda, fonte])
        if ids:
            scheda["fields"].append({"label": "ID delle pratiche selezionate", "value": ", ".join(ids)})
        else:
            scheda["fields"].append({"label": "Selezione", "value": "Tutte le pratiche del pacchetto"})
        if senza:
            scheda["fields"].append({"label": "Categorie escluse", "value": ", ".join(senza)})
        if escluse:
            scheda["fields"].append({"label": "Voci escluse", "value": ", ".join(escluse)})
        if associazioni:
            scheda["fields"].append({
                "label": "Originali da associare",
                "value": ", ".join(f"{file} → pratica {pratica}" for file, pratica in associazioni.items()),
            })
        if recupera:
            scheda["fields"].append({"label": "Originali senza pratica", "value": "Analizza il contenuto per individuare la destinazione"})
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            **identita, "creato": time.time(),
            "payload": {"importId": import_id, "sourceSha256": impronta, "selection": selezione,
                        "allowPartial": parziale, "analyzeUnassigned": recupera},
        })
        scheda["actions"].append({
            "label": "Conferma importazione", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma importazione pratiche {nonce}",
        })
        testo = "Verifica i contenuti da importare. IUSENTRA può aggiornare anche pratiche già presenti."
        if parziale:
            testo += " Hai autorizzato l’importazione anche in presenza di file mancanti."
        return risposta(testo, [scheda, fonte])
    except QuickOrganizerImportError as exc:
        return risposta(exc.public_message, [fonte])
    except FileNotFoundError:
        return risposta("Il pacchetto o la conferma non è disponibile. Riapri l’anteprima.", [fonte])


def _lista_opzioni(valore: str | None) -> list[str]:
    return re.split(r" *, *", valore) if valore else []


_CARICA = re.compile(r"(?:carica|controlla) (?:il )?pacchetto (?:pratiche )?allegato", re.I)
_CONFERMA_BLOCCHI = re.compile(r"conferma caricamento a blocchi del pacchetto pratiche ([a-f0-9]{32})", re.I)
_CONFERMA_CARICA = re.compile(r"conferma caricamento pacchetto pratiche ([a-f0-9]{24}) ([a-f0-9]{32})", re.I)


def carica_pacchetto_pratiche_http_payload(question: str, allegati: list, file_originale: object) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _CARICA.fullmatch(testo)
    conferma = _CONFERMA_CARICA.fullmatch(testo)
    conferma_blocchi = _CONFERMA_BLOCCHI.fullmatch(testo)
    if not (richiesta or conferma or conferma_blocchi):
        return None

    import base64
    from hashlib import sha256
    from io import BytesIO

    from werkzeug.datastructures import FileStorage

    from tools.lex_document_context import MAX_ATTACHMENT_BYTES
    from web.blueprints.api_v1_react import (
        _puo_importare_studio_telematico, _tenant_runtime_label, studio_telematico_import_preview,
    )

    ambito = "carica_pacchetto_pratiche"

    def risposta(messaggio, scheda=None):
        payload = direct_answer_payload(question, messaggio, query_type=ambito)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Importa pratiche", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not _puo_importare_studio_telematico():
        return risposta("Il profilo attivo non consente di caricare pacchetti di pratiche.")
    if conferma_blocchi:
        return risposta("Il pacchetto non è più disponibile nel browser. Allegalo di nuovo.")
    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL
                    or proposta["allegato"] != conferma[2].lower()):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            if not isinstance(file_originale, str) or not file_originale:
                return risposta("L’originale non è disponibile. Allega di nuovo il pacchetto.")
            if len(file_originale) > ((MAX_ATTACHMENT_BYTES + 2) // 3) * 4:
                return risposta("Il pacchetto supera il limite della chat. Usa Importa pratiche per caricarlo a blocchi.")
            try:
                dati = base64.b64decode(file_originale, validate=True)
            except ValueError:
                return risposta("L’originale non è leggibile. Allega di nuovo il pacchetto.")
            if not dati or len(dati) > MAX_ATTACHMENT_BYTES or sha256(dati).hexdigest() != proposta["impronta"]:
                return risposta("Il file non coincide con il pacchetto proposto oppure supera il limite della chat.")
            percorso.unlink()
            with BytesIO(dati) as stream:
                esito = current_app.make_response(studio_telematico_import_preview(
                    staged_upload=FileStorage(stream=stream, filename=proposta["nome"]),
                )).get_json() or {}
            if not esito.get("ok"):
                return risposta(esito.get("errore") or "Il pacchetto non è leggibile.")
            return risposta("Pacchetto conservato. L’anteprima è disponibile e l’importazione deve ancora essere confermata.",
                            _scheda_pacchetto(esito, dettaglio=True))
        except FileNotFoundError:
            return risposta("La conferma non è più disponibile. Riapri la proposta.")

    pacchetti = [item for item in allegati if isinstance(item, dict)
                 and re.fullmatch(r"[^/\\\x00-\x1f]{1,250}\.(?:zip|json|mdb)", str(item.get("name") or ""), re.I)]
    if len(pacchetti) != 1:
        return risposta("Allega un solo pacchetto ZIP, JSON o MDB.")
    pacchetto = pacchetti[0]
    nome = pacchetto["name"]
    id_allegato = str(pacchetto.get("id") or "").lower()
    dimensione = pacchetto.get("size_bytes")
    if type(dimensione) is int and dimensione > MAX_ATTACHMENT_BYTES:
        from web.services.quickorganizer_import import max_chunked_upload_bytes

        if dimensione > max_chunked_upload_bytes():
            return risposta("Il pacchetto supera il limite di caricamento dello studio.")
        if not re.fullmatch(r"[a-f0-9]{32}", id_allegato):
            return risposta("Il pacchetto non è più disponibile nel browser. Allegalo di nuovo.")
        scheda = _scheda(nome, [("Dimensione in byte", dimensione)])
        scheda["actions"] = [{
            "label": "Conferma caricamento a blocchi", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma caricamento a blocchi del pacchetto pratiche {id_allegato}",
        }]
        return risposta("Il browser invierà il pacchetto a blocchi per preparare l’anteprima di IUSENTRA.", scheda)
    impronta = str(pacchetto.get("archive_sha256") or "").lower()
    if not re.fullmatch(r"[a-f0-9]{32}", id_allegato) or not re.fullmatch(r"[a-f0-9]{64}", impronta):
        return risposta("Il file originale non è più disponibile nella chat. Allegalo di nuovo.")
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        **identita, "creato": time.time(), "allegato": id_allegato, "impronta": impronta, "nome": nome,
    })
    scheda = _scheda(nome, [("Impronta SHA-256", impronta)])
    scheda["actions"] = [{
        "label": "Conferma caricamento per l’anteprima", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma caricamento pacchetto pratiche {nonce} {id_allegato}",
    }]
    return risposta("Conferma il caricamento del pacchetto nello spazio dello studio per controllarne il contenuto.", scheda)


_PREPARA = re.compile(r"(?:prepara|avvia la preparazione di) (?:un |il )?pacchetto pratiche dal pc", re.I)
_STATO_PREPARAZIONE = re.compile(r"(?:mostra|leggi|verifica) lo stato della preparazione pratiche id ([a-f0-9]{32})", re.I)
_STATI_PREPARAZIONE = {
    "pending": "In attesa sul PC", "preparing": "Preparazione", "packing": "Creazione archivio",
    "uploading": "Caricamento", "checking": "Controllo", "ready": "Pronto", "error": "Errore",
}
_AVVIATORE = "avviatore_preparazione_pratiche"


def registra_avviatore_preparazione(session_id: str, token: str) -> str:
    from web.blueprints.api_v1_react import _tenant_runtime_label

    nonce = secrets.token_hex(12)
    crea_conferma(_AVVIATORE, nonce, {
        "creato": time.time(), "utente": str(g.utente_corrente.id), "studio": _tenant_runtime_label(),
        "sessione": session_id, "token": token,
    })
    return nonce


def token_avviatore_preparazione(session_id: str, nonce: str) -> str:
    from web.blueprints.api_v1_react import _tenant_runtime_label

    utente = g.get("utente_corrente")
    if not utente or not re.fullmatch(r"[a-f0-9]{24}", nonce):
        return ""
    try:
        avviatore = json.loads(percorso_conferma(_AVVIATORE, nonce).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if (avviatore["utente"] == str(utente.id) and avviatore["studio"] == _tenant_runtime_label()
            and avviatore["sessione"] == session_id and time.time() - avviatore["creato"] <= TTL):
        return avviatore["token"]
    return ""


def preparazione_pratiche_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    avvia = _PREPARA.fullmatch(testo)
    stato = _STATO_PREPARAZIONE.fullmatch(testo)
    if not (avvia or stato):
        return None

    from web.blueprints.api_v1_react import (
        _puo_importare_studio_telematico, studio_telematico_auto_prepare_start, studio_telematico_auto_prepare_status,
    )

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="preparazione_pratiche")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Importa pratiche", "renderer_blocks": blocchi}
        return payload

    if not g.get("utente_corrente") or not _puo_importare_studio_telematico():
        return risposta("Il profilo attivo non consente di preparare pacchetti di pratiche.")
    if avvia:
        esito = current_app.make_response(studio_telematico_auto_prepare_start(avvio_lex=True)).get_json() or {}
    else:
        esito = current_app.make_response(studio_telematico_auto_prepare_status(stato[1].lower())).get_json() or {}
    if not esito.get("ok"):
        return risposta(esito.get("errore") or "Preparazione del pacchetto non disponibile.")

    sessione = esito["sessionId"]
    scheda = _scheda("Preparazione pacchetto pratiche", [
        ("ID preparazione", sessione), ("Stato", _STATI_PREPARAZIONE.get(esito.get("status"), esito.get("status"))),
        ("Avanzamento", f'{esito.get("progress", 0)}%'), ("Dettaglio", esito.get("detail")),
        ("Errore", esito.get("errore")),
    ])
    scheda["actions"] = []
    if esito.get("downloadUrl"):
        scheda["actions"].append({"label": "Scarica l’avviatore", "kind": "download", "href": esito["downloadUrl"]})
    if esito.get("status") not in {"ready", "error"}:
        scheda["actions"].append({
            "label": "Aggiorna stato della preparazione",
            "prompt": f"Mostra lo stato della preparazione pratiche ID {sessione}",
        })
    blocchi = [scheda]
    if esito.get("status") == "ready" and (pacchetto := esito.get("preview")) and pacchetto.get("importId"):
        blocchi.append(_scheda_pacchetto(pacchetto, dettaglio=True))
    messaggio = "Scarica e apri l’avviatore sul PC autorizzato per preparare il pacchetto." if avvia else "Ho recuperato lo stato della preparazione."
    return risposta(messaggio, blocchi)
