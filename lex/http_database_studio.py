"""Consultazione di Database tecnico e verifica d’integrità tramite le viste native."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_STATO = re.compile(r"(?:mostra|leggi|consulta) (?:lo )?stato del database(?: (?:tecnico|dello studio))?", re.I)
_MODULI = re.compile(r"(?:mostra|elenca) (?:i )?moduli del database(?: pagina ([1-9][0-9]{0,3}))?", re.I)
_INTEGRITA = re.compile(r"(?:verifica|controlla) (?:l[’'])?integrità del database(?: pagina ([1-9][0-9]{0,3}))?", re.I)
_PREVERIFICA = re.compile(r"(?:esegui|avvia|mostra) (?:la )?pre[- ]?verifica sqlite", re.I)
_USO = re.compile(r"(?:mostra|leggi|consulta) (?:le )?statistiche d[’']uso del database", re.I)
_RIPARA = re.compile(r"(?:prepara (?:la )?riparazione del|verifica e ripara il) database(?: tecnico)?(?: pagina ([1-9][0-9]{0,3}))?", re.I)
_CONFERMA_RIPARA = re.compile(r"conferma riparazione database ([a-f0-9]{24})", re.I)
_OTTIMIZZA = re.compile(r"(?:ottimizza|prepara l[’']ottimizzazione del) (?:il )?database(?: tecnico)?", re.I)
_CONFERMA = re.compile(r"conferma ottimizzazione database ([a-f0-9]{24})", re.I)
_EXPORT = re.compile(r"(?:esporta|scarica) (?:lo )?(?:zip del )?database(?: tecnico| dello studio)?", re.I)
_AMBITO = "ottimizzazione_database"
_AZIONE_SQLITE = re.compile(r"(migra il database verso|riconcilia|attiva) sqlite", re.I)
_CONFERMA_SQLITE = re.compile(r"conferma operazione sqlite ([a-f0-9]{24})", re.I)
_OPERAZIONI_SQLITE = {
    "migra il database verso": (
        "Migrazione SQLite", "admin_database_migra",
        "Crea una copia SQLite nella cartella dei backup secondo i controlli del gestionale.",
    ),
    "riconcilia": (
        "Riconciliazione SQLite", "admin_database_riconcilia_sqlite",
        "Mantiene come base il database esistente, integra i record mancanti e segnala i conflitti.",
    ),
    "attiva": (
        "Attivazione SQLite", "admin_database_attiva_sqlite",
        "Prepara il database SQLite operativo dell’archivio e aggiorna, quando previsto, lo stato di attivazione dello studio.",
    ),
}
_PER_PAGINA = 12


def database_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    stato = _STATO.fullmatch(testo)
    moduli = _MODULI.fullmatch(testo)
    integrita = _INTEGRITA.fullmatch(testo)
    preverifica = _PREVERIFICA.fullmatch(testo)
    uso = _USO.fullmatch(testo)
    ripara = _RIPARA.fullmatch(testo)
    conferma_ripara = _CONFERMA_RIPARA.fullmatch(testo)
    ottimizza = _OTTIMIZZA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    esporta = _EXPORT.fullmatch(testo)
    sqlite = _AZIONE_SQLITE.fullmatch(testo)
    conferma_sqlite = _CONFERMA_SQLITE.fullmatch(testo)
    if not (stato or moduli or integrita or preverifica or uso or ottimizza or conferma or esporta or ripara or conferma_ripara or sqlite or conferma_sqlite):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="database_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Database tecnico", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    permesso = "admin.configura" if (preverifica or ottimizza or conferma or esporta or ripara or conferma_ripara or sqlite or conferma_sqlite) else "utenti.leggi"
    if not utente or not utente.ha_permesso(permesso):
        return risposta("Il profilo attivo non consente di consultare il Database tecnico.")

    fonte = {"type": "actions", "title": "Database tecnico", "items": [
        {"label": "Apri Database tecnico", "href": "/admin/database"},
    ]}
    if esporta:
        scheda = _scheda("Esportazione dello studio", [("Formato", "ZIP")])
        scheda["actions"] = [{"label": "Scarica l’esportazione ZIP", "href": "/admin/database/export", "kind": "download"}]
        return risposta("Lo ZIP comprende i dati dello studio gestiti da questa funzione. Il download avvia l’esportazione.", [scheda, fonte])

    if ripara or conferma_ripara:
        return _ripara_database(utente, conferma_ripara, int(ripara[1] or 1) if ripara else 1, risposta, fonte)

    if ottimizza or conferma:
        return _ottimizza_database(utente, conferma, risposta, fonte)

    if sqlite or conferma_sqlite:
        return _operazione_sqlite(utente, sqlite, conferma_sqlite, risposta, fonte)

    if preverifica:
        esito = current_app.make_response(current_app.view_functions["admin_database_preverifica_sqlite"]()).get_json() or {}
        audit = (esito.get("audit_migrazione") or {}).get("precheck") or {}
        scheda = _scheda("Pre-verifica SQLite", [
            ("Stato", esito.get("stato")), ("Azione indicata dal gestionale", esito.get("azione_consigliata")),
        ])
        scheda["items"] = [*esito.get("errori", []), *esito.get("avvisi", [])]
        blocchi = [_scheda(nome, [
            ("Record sorgente", riga.get("json_count")), ("Record SQLite", riga.get("existing_sqlite_count")),
            ("Solo in SQLite", riga.get("only_database_count")), ("Solo nella sorgente", riga.get("only_source_count")),
            ("Conflitti", riga.get("conflict_count")), ("Stato", riga.get("status")),
        ]) for nome, riga in (audit.get("modules") or {}).items()]
        return risposta(esito.get("messaggio") or "Pre-verifica SQLite non disponibile.", [scheda, *blocchi, fonte])
    if integrita:
        esito = current_app.make_response(current_app.view_functions["admin_database_verifica"]()).get_json() or {}
        if not esito.get("ok"):
            return risposta("La verifica di integrità non è disponibile.", [fonte])
        problemi = esito.get("problemi") or []
        if not problemi:
            return risposta("La verifica di integrità del gestionale non ha rilevato problemi.", [fonte])
        pagina = int(integrita[1] or 1)
        voci = _pagina(problemi, pagina, fonte, "Verifica l’integrità del database")
        blocchi = [_scheda(p.get("tipo") or "Rilievo", [
            ("Livello", p.get("livello")), ("Modulo", p.get("modulo")), ("Dettaglio", p.get("descrizione")),
            ("Campo", p.get("campo")), ("Risorsa", p.get("id_risorsa")), ("Suggerimento", p.get("suggerimento")),
        ]) for p in voci]
        return risposta(f"Problemi rilevati dalla verifica: {len(problemi)}.", [*blocchi, fonte])

    from web.blueprints.api_v1_react import admin_database_react_payload

    esito = current_app.make_response(admin_database_react_payload()).get_json() or {}
    if esito.get("source") == "errore_controllato" or not esito.get("sourceTruth"):
        return risposta("Lo stato del database non è disponibile dal runtime corrente.", [fonte])
    if uso:
        statistiche = esito.get("usage") or {}
        if not statistiche.get("available"):
            return risposta("Le statistiche d’uso non sono disponibili.", [fonte])
        ora = statistiche.get("peakHour")
        errori = statistiche.get("errorRate")
        scheda = _scheda("Statistiche dal registro attività", [
            ("Eventi rilevati", statistiche.get("totalEvents")),
            ("Ora con più attività", f"{ora}:00" if ora is not None else None),
            ("Tasso di errore", f"{errori:g}%".replace(".", ",") if isinstance(errori, (int, float)) else None),
        ])
        azioni = _scheda("Operazioni più frequenti", [
            (riga["label"], riga["count"]) for riga in statistiche.get("topActions") or []
        ])
        utenti = _scheda("Utenti più attivi", [
            (riga["label"], riga["count"]) for riga in statistiche.get("topUsers") or []
        ])
        return risposta("Ho recuperato le statistiche d’uso disponibili nel gestionale.", [scheda, azioni, utenti, fonte])
    if moduli:
        righe = esito.get("modules") or []
        pagina = int(moduli[1] or 1)
        blocchi = [_scheda(modulo.get("label") or modulo.get("name") or "Modulo", [
            ("Stato", (modulo.get("status") or {}).get("label")),
            ("Archivio", (modulo.get("kind") or {}).get("label")),
            ("Record rilevati", modulo.get("records")),
            ("Record SQL verificati", (modulo.get("operational") or {}).get("records")),
            ("Riscontro operativo", (modulo.get("operational") or {}).get("message")),
            ("Dimensione", modulo.get("sizeLabel")),
        ]) for modulo in _pagina(righe, pagina, fonte, "Mostra i moduli del database")]
        return risposta(f"Moduli monitorati: {len(righe)}.", [*blocchi, fonte])

    runtime = esito["sourceTruth"]
    riepilogo = esito.get("summary") or {}
    scheda = _scheda("Stato dell’archivio dello studio", [
        ("Modalità effettiva", runtime.get("effectiveMode")), ("Fonte primaria", runtime.get("authoritative")),
        ("Ruolo dei file JSON", runtime.get("jsonRole")), ("Stato", runtime.get("status")),
        ("Moduli monitorati", riepilogo.get("modulesMonitored")), ("Record", riepilogo.get("totalRecords")),
        ("Dimensione", riepilogo.get("totalSizeLabel")), ("Aggiornamento", riepilogo.get("generatedLabel")),
    ])
    fonte["items"].extend([
        {"label": "Mostra i moduli", "prompt": "Mostra i moduli del database"},
        {"label": "Verifica l’integrità", "prompt": "Verifica l’integrità del database"},
    ])
    fonte["items"].append({"label": "Mostra statistiche d’uso", "prompt": "Mostra le statistiche d’uso del database"})
    if utente.ha_permesso("admin.configura"):
        fonte["items"].extend([
            {"label": "Esegui pre-verifica SQLite", "prompt": "Esegui la pre-verifica SQLite"},
            {"label": "Prepara ottimizzazione", "prompt": "Ottimizza il database tecnico"},
            {"label": "Prepara riparazione", "prompt": "Prepara la riparazione del database"},
            {"label": "Esporta ZIP", "prompt": "Esporta lo ZIP del database"},
            {"label": "Prepara migrazione SQLite", "prompt": "Migra il database verso SQLite"},
            {"label": "Prepara riconciliazione SQLite", "prompt": "Riconcilia SQLite"},
            {"label": "Prepara attivazione SQLite", "prompt": "Attiva SQLite"},
        ])
    return risposta(esito.get("warning") or "Ho recuperato lo stato del Database tecnico.", [scheda, fonte])


def _pagina(righe: list, pagina: int, fonte: dict, comando: str) -> list:
    inizio = (pagina - 1) * _PER_PAGINA
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if numero >= 1 and (numero - 1) * _PER_PAGINA < len(righe):
            fonte["items"].append({"label": etichetta, "prompt": f"{comando} pagina {numero}"})
    return righe[inizio:inizio + _PER_PAGINA]



def _ottimizza_database(utente, conferma, risposta, fonte):
    from web.blueprints.api_v1_react import _tenant_runtime_label, admin_database_react_payload

    stato = current_app.make_response(admin_database_react_payload()).get_json() or {}
    modalita = (stato.get("sourceTruth") or {}).get("effectiveMode")
    if stato.get("source") == "errore_controllato" or not modalita:
        return risposta("Il gestionale non ha restituito la modalità effettiva del database.", [fonte])

    contesto = {"utente": str(utente.id), "studio": _tenant_runtime_label(), "modalita": modalita}
    if not conferma:
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {**contesto, "creato": time.time()})
        scheda = _scheda("Ottimizzazione del database", [("Modalità effettiva", modalita)])
        scheda["actions"] = [{
            "label": "Conferma ottimizzazione", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma ottimizzazione database {nonce}",
        }]
        return risposta("Conferma per avviare l’ottimizzazione nativa degli archivi dello studio.", [scheda, fonte])

    percorso = percorso_conferma(_AMBITO, conferma[1].lower())
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if any(proposta.get(k) != v for k, v in contesto.items()) or time.time() - proposta["creato"] > TTL:
            return risposta("La conferma non è più valida per il database attivo. Riapri la proposta.", [fonte])
        percorso.unlink()
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])

    esito = current_app.make_response(current_app.view_functions["admin_database_ottimizza"]()).get_json() or {}
    risultati = esito.get("risultati") or []
    schede = [_scheda(riga.get("modulo") or "Modulo", [
        ("Operazione", riga.get("operazione")),
        ("Esito", "Completata" if riga.get("ok") else "Non completata"),
        ("Byte prima", riga.get("bytes_prima")), ("Byte dopo", riga.get("bytes_dopo")),
        ("Byte recuperati", riga.get("risparmio_bytes")),
    ]) for riga in risultati]
    falliti = sum(not riga.get("ok") for riga in risultati)
    if falliti:
        messaggio = f"Ottimizzazione con problemi in {falliti} moduli."
    elif esito.get("ok"):
        messaggio = esito.get("messaggio") or "Ottimizzazione completata."
    else:
        messaggio = "Ottimizzazione non completata."
    return risposta(messaggio, [*schede, fonte])


def _ripara_database(utente, conferma, pagina, risposta, fonte):
    from web.blueprints.api_v1_react import _tenant_runtime_label

    ambito = "riparazione_database"
    nativa = current_app.view_functions["admin_database_verifica_ripara"]
    contesto = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    if not conferma:
        piano = current_app.make_response(nativa(anteprima=True)).get_json() or {}
        if not piano.get("ok"):
            return risposta("IUSENTRA non è riuscito a preparare una proposta di riparazione.", [fonte])
        riparazioni = piano.get("riparazioni") or []
        if not riparazioni:
            return risposta("IUSENTRA non ha individuato riparazioni automatiche applicabili.", [fonte])
        nonce = secrets.token_hex(12)
        crea_conferma(ambito, nonce, {**contesto, "creato": time.time(), "impronta": piano["impronta"]})
        voci = _pagina(riparazioni, pagina, fonte, "Prepara la riparazione del database")
        totale_pagine = (len(riparazioni) + _PER_PAGINA - 1) // _PER_PAGINA
        if not voci:
            return risposta(f"Le modifiche previste occupano {totale_pagine} pagine.", [fonte])
        scheda = _scheda("Proposta di riparazione", [
            ("Modifiche previste", len(riparazioni)), ("Pagina del piano", f"{pagina} di {totale_pagine}"),
        ])
        scheda["items"] = [
            f"{r['modulo']} · {r['id_record']} · {r['campo']}: {r['dettagli']}" for r in voci
        ]
        scheda["actions"] = [{
            "label": "Conferma riparazione", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma riparazione database {nonce}",
        }]
        return risposta("La conferma applica tutte le modifiche previste dal piano. IUSENTRA conserva una copia dei file modificati.", [scheda, fonte])

    percorso = percorso_conferma(ambito, conferma[1].lower())
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if any(proposta.get(k) != v for k, v in contesto.items()) or time.time() - proposta["creato"] > TTL:
            return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])
        percorso.unlink()
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])

    esito = current_app.make_response(nativa(impronta_attesa=proposta["impronta"])).get_json() or {}
    if esito.get("piano_cambiato"):
        return risposta("I dati del database sono cambiati. Riapri la proposta di riparazione.", [fonte])
    scheda = _scheda("Esito della riparazione", [
        ("Riparazioni applicate", esito.get("n_riparazioni")), ("Problemi residui", esito.get("n_problemi")),
        ("Copie di sicurezza", len(esito.get("backup_files") or [])),
    ])
    testo = "Riparazione completata." if esito.get("ok") else "La riparazione ha lasciato problemi o errori da verificare."
    return risposta(testo, [scheda, fonte])


def _operazione_sqlite(utente, richiesta, conferma, risposta, fonte):
    from hashlib import sha256

    from web.blueprints.api_v1_react import _tenant_runtime_label

    ambito = "operazione_sqlite"
    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])
            chiave = proposta["operazione"]
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])
    else:
        chiave = richiesta[1].casefold()

    titolo, endpoint, effetto = _OPERAZIONI_SQLITE[chiave]
    preverifica = current_app.view_functions["admin_database_preverifica_sqlite"]
    controllo = current_app.make_response(preverifica()).get_json() or {}
    if not controllo.get("stato") or controllo["stato"] == "Non eseguita":
        return risposta(controllo.get("messaggio") or "Pre-verifica SQLite non disponibile.", [fonte])
    audit = (controllo.get("audit_migrazione") or {}).get("precheck") or {}
    moduli = audit.get("modules") or {}
    rilievi = audit.get("blockers") or []
    impronta = sha256(json.dumps([
        controllo["stato"], controllo.get("percorso_db"), rilievi,
        {nome: riga for nome, riga in moduli.items() if nome != "audit"},
    ], sort_keys=True).encode("utf-8")).hexdigest()

    if conferma:
        if proposta["impronta"] != impronta:
            return risposta("La pre-verifica SQLite è cambiata. Riapri la proposta.", [fonte])
        try:
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.", [fonte])
        esegui = current_app.view_functions[endpoint]
        esito = current_app.make_response(esegui()).get_json() or {}
        scheda = _scheda(titolo, [
            ("Stato", esito.get("stato")), ("Record migrati", esito.get("record_migrati")),
            ("Azione indicata dal gestionale", esito.get("azione_consigliata")),
        ])
        scheda["items"] = [*(esito.get("errori") or []), *(esito.get("avvisi") or [])]
        return risposta(esito.get("messaggio") or "Operazione SQLite non disponibile.", [scheda, fonte])

    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        **identita, "creato": time.time(), "operazione": chiave, "impronta": impronta,
    })
    scheda = _scheda(titolo, [
        ("Operazione", effetto), ("Esito della pre-verifica", controllo["stato"]),
        ("Moduli controllati", len(moduli)), ("Blocchi rilevati", len(rilievi)),
    ])
    scheda["items"] = rilievi
    scheda["actions"] = [{
        "label": f"Conferma {titolo.lower()}", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma operazione SQLite {nonce}",
    }]
    return risposta(controllo.get("messaggio") or "Rivedi la pre-verifica prima di confermare.", [scheda, fonte])
