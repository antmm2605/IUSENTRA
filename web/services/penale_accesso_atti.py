"""Accesso agli atti del procedimento penale (art. 116 c.p.p.) nella sezione React del fascicolo.

La procedura esiste ed è collaudata nelle rotte classiche di
``web/bootstrap/fascicoli_pdp_routes.py`` (richiesta, generazione dell'atto,
PEC con la password, import del pacchetto scaricato, attività). Qui non si
riscrive nulla: la lettura usa lo stesso ``pdp_penale_build_workspace`` e ogni
azione chiama la stessa funzione di rotta nella richiesta corrente, poi
restituisce in JSON i messaggi che la rotta avrebbe mostrato.

Il link al fascicolo resta valido 3 giorni e la password arriva via PEC
all'indirizzo ReGIndE (manuale PDP, «Accesso agli atti»). Il deposito
diretto via REST della vecchia procedura non è esposto: il PDP non ha API,
il deposito si prepara nella sezione «Deposito penale».
"""

from __future__ import annotations

import json
from typing import Any

from flask import current_app, request, session

from web.services import penale_pdp_contesto as contesto

# azione React -> (funzione di rotta classica, parametro identificativo)
AZIONI: dict[str, tuple[str, str]] = {
    "richiesta": ("pdp_penale_create_access_request", "case_id"),
    "genera-richiesta": ("pdp_penale_generate_access_request", "case_id"),
    "cerca-pec": ("pdp_penale_sync_pec", "case_id"),
    "registra-pec": ("pdp_penale_register_pec", "case_id"),
    "importa-scaricato": ("pdp_penale_import_download", "case_id"),
    "collega-documento": ("pdp_penale_link_local_document", "case_id"),
    "nuova-attivita": ("pdp_penale_create_task", "case_id"),
    "completa-attivita": ("pdp_penale_complete_task", "task_id"),
}

TIPI_RICHIESTA = [
    ("access_to_case_file", "Accesso al fascicolo"), ("document_copy_request", "Copia di atti"),
    ("supplementary_request", "Richiesta integrativa"), ("reissue_password", "Nuova password"), ("other", "Altro"),
]
STATI_RICHIESTA = [
    ("draft", "Bozza"), ("prepared", "Preparata"), ("submitted", "Depositata"), ("in_review", "In verifica"),
    ("authorized", "Autorizzata"), ("denied", "Respinta"), ("expired", "Scaduta"), ("downloaded", "Scaricata"),
    ("closed", "Chiusa"), ("technical_error", "Errore tecnico"),
]
RUOLI_DOCUMENTO = [
    ("nomination", "Nomina"), ("access_request", "Richiesta di accesso"), ("payment_receipt", "Ricevuta di pagamento"),
    ("legal_aid_order", "Ammissione al gratuito patrocinio"), ("decree", "Decreto"), ("ordinance", "Ordinanza"),
    ("judgment", "Sentenza"), ("hearing_minutes", "Verbale d'udienza"), ("defense_brief", "Memoria difensiva"),
    ("attachment", "Allegato"), ("other", "Altro"),
]
TIPI_ATTIVITA = [
    ("check_pec", "Controlla la PEC"), ("download_case_file", "Scarica il fascicolo"), ("import_documents", "Importa i documenti"),
    ("verify_documents", "Verifica i documenti"), ("wait_office_response", "Attendi l'ufficio"), ("manual_review", "Verifica dell'avvocato"),
    ("other", "Altro"),
]
PRIORITA = [("low", "Bassa"), ("medium", "Media"), ("high", "Alta"), ("urgent", "Urgente")]
_ETICHETTE = {c: e for elenco in (TIPI_RICHIESTA, STATI_RICHIESTA, RUOLI_DOCUMENTO, TIPI_ATTIVITA, PRIORITA) for c, e in elenco}


def _runtime(nome: str) -> Any:
    return current_app.extensions["application_runtime_bundle"].pdp_penale[nome]


def _etichetta(codice: Any) -> str:
    return _ETICHETTE.get(str(codice or ""), str(codice or "").replace("_", " "))


def _opzioni(elenco: list[tuple[str, str]]) -> list[dict[str, str]]:
    return [{"valore": c, "etichetta": e} for c, e in elenco]


def _evento(riga: dict[str, Any]) -> dict[str, Any]:
    try:
        dati = json.loads(riga.get("payload_json") or "{}")
    except (TypeError, ValueError):
        dati = {}
    return {"id": riga["id"], "quando": riga.get("created_at") or "", "titolo": riga.get("title") or "",
            "descrizione": riga.get("description") or "", "fonte": riga.get("event_source") or "", "dati": dati}


def quadro(fid: str, *, crea_caso: bool = True) -> dict[str, Any] | None:
    """Lo stato dell'accesso agli atti del fascicolo, senza percorsi del server."""
    fascicolo = contesto.fascicolo_penale(fid)
    caso = contesto.caso(fid, crea=crea_caso)
    if caso is None:
        return None
    cliente = None
    if getattr(fascicolo, "id_cliente", ""):
        try:
            cliente = current_app.extensions["core_runtime"]["get_clienti"]().get(fascicolo.id_cliente)
        except Exception:
            cliente = None
    ws = _runtime("pdp_penale_build_workspace")(fascicolo, cliente, case_id=caso["id"])
    return {
        "ok": True,
        "casoId": caso["id"],
        "checklist": [{"titolo": c.get("title", ""), "fatto": bool(c.get("done")), "tono": c.get("variant", ""),
                       "dettaglio": c.get("detail", "")} for c in ws["wizard_checklist"]],
        "download": {"stato": ws["download_state"], "finoAl": ws["download_available_until"],
                     "passwordDisponibile": bool(ws["password_available"])},
        "richieste": [{
            "id": r["id"], "tipo": _etichetta(r.get("request_type")), "stato": r.get("request_status") or "",
            "statoEtichetta": _etichetta(r.get("request_status")), "riferimento": r.get("request_reference") or "",
            "depositataIl": r.get("submitted_at") or "", "downloadFinoAl": r.get("download_available_until") or "",
            "pagamento": bool(r.get("payment_required")), "importo": r.get("payment_amount"),
            "gratuitoPatrocinio": bool(r.get("legal_aid_declared")), "note": r.get("notes") or "",
        } for r in ws["access_requests"]],
        "pec": [{
            "id": m["id"], "oggetto": m.get("subject") or "", "data": m.get("message_date") or m.get("received_at") or "",
            "mittente": m.get("sender") or "", "password": m.get("extracted_password") or "",
            "avvisoDownload": bool(m.get("contains_download_notice")),
        } for m in ws["pec_messages"]],
        "attivita": [{
            "id": t["id"], "titolo": t.get("title") or "", "tipo": _etichetta(t.get("task_type")),
            "priorita": t.get("priority") or "", "prioritaEtichetta": _etichetta(t.get("priority")),
            "scadenza": t.get("due_at") or "", "aperta": t.get("status") in {"open", "in_progress"},
            "descrizione": t.get("description") or "",
        } for t in ws["tasks"]],
        "documentiCollegati": [{
            "id": d["id"], "titolo": d.get("title") or "", "ruolo": _etichetta(d.get("document_role")),
            "fonte": d.get("source_type") or "", "firmato": bool(d.get("signed")), "documentoId": d.get("local_doc_id") or "",
            "quando": d.get("created_at") or "",
        } for d in ws["module_documents"]],
        "documentiFascicolo": [{
            "id": d["id"], "nome": d.get("nome") or "", "firmato": bool(d.get("firmato")),
            "ruoloSuggerito": d.get("role_suggestion") or "other",
        } for d in ws["local_documents"]],
        "cronologia": [_evento(e) for e in ws["events"][:30]],
        "opzioni": {"tipiRichiesta": _opzioni(TIPI_RICHIESTA), "statiRichiesta": _opzioni(STATI_RICHIESTA),
                    "ruoliDocumento": _opzioni(RUOLI_DOCUMENTO), "tipiAttivita": _opzioni(TIPI_ATTIVITA),
                    "priorita": _opzioni(PRIORITA)},
    }


def contesto_generazione(fid: str) -> tuple[dict[str, Any], str]:
    from pct.deposito_documenti import revisione_deposito

    fascicolo = contesto.fascicolo_penale(fid)
    caso = contesto.caso(fid, crea=False)
    if caso is None:
        raise LookupError("Procedimento PDP non presente.")
    repo = contesto.repository()
    richieste = repo.list_access_requests(caso["id"])
    primaria = _runtime("pdp_penale_primary_access_request")(richieste)
    if primaria and primaria.get("request_status") not in {"draft", "prepared"}:
        raise ValueError("La richiesta principale ha già uno stato successivo alla preparazione.")
    revisione = revisione_deposito(fid, {
        "caso": {k: caso.get(k) for k in ("id", "office_name", "register_type", "register_number", "register_year",
                    "assisted_party_name", "assisted_party_cf", "defense_counsel_name", "defense_counsel_cf")},
        "fascicolo": [fascicolo.tribunale, fascicolo.numero_rg, fascicolo.anno_rg, fascicolo.id_cliente],
        "richieste": richieste,
        "documenti": [(d.id, d.nome, d.hash_sha256) for d in fascicolo.documenti if not d.eliminato_il],
        "collegamenti": [d["id"] for d in repo.list_case_documents(caso["id"])],
    })
    return caso, revisione


def genera_da_proposta(fid: str, revisione_attesa: str) -> dict[str, Any]:
    from pathlib import Path

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.sync import FileLock
    from web.services.tenant_paths import tenant_data_path

    percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
    with FileLock(str(percorso.parent / f".pdp-accesso-{fid}")):
        try:
            caso, corrente = contesto_generazione(fid)
        except (ValueError, LookupError) as exc:
            raise ClassificazioneDepositoAggiornata("Il procedimento o la richiesta è cambiata. Riapri la proposta.") from exc
        if not revisione_attesa or corrente != revisione_attesa:
            raise ClassificazioneDepositoAggiornata("I dati della richiesta sono cambiati. Riapri la proposta.")
        return _esegui_rotta(fid, AZIONI["genera-richiesta"][0], "case_id", caso["id"], restituisci_documento=True)


def revisione_importazione(fid: str, caso: dict[str, Any]) -> str:
    from pct.deposito_documenti import revisione_deposito

    fascicolo = contesto.fascicolo_penale(fid)
    return revisione_deposito(fid, {
        "caso": [caso["id"], caso["office_name"], caso["register_number"], caso["register_year"]],
        "ufficio": fascicolo.tribunale,
        "documenti": [(d.id, d.nome, d.hash_sha256) for d in fascicolo.documenti if not d.eliminato_il],
        "collegamenti": [d["id"] for d in contesto.repository().list_case_documents(caso["id"])],
    })


def importa_da_proposta(fid: str, revisione: str) -> dict[str, Any]:
    from pathlib import Path

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.sync import FileLock
    from web.services.tenant_paths import tenant_data_path

    if not any(file.filename for file in request.files.getlist("files")):
        raise ValueError("Seleziona lo ZIP o i file scaricati dal PDP.")
    percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
    with FileLock(str(percorso.parent / f".pdp-importazione-{fid}")):
        caso = contesto.caso(fid, crea=False)
        if caso is None or not revisione or revisione_importazione(fid, caso) != revisione:
            raise ClassificazioneDepositoAggiornata("Il procedimento o i documenti sono cambiati. Riapri la proposta.")
        return _esegui_rotta(fid, AZIONI["importa-scaricato"][0], "case_id", caso["id"])


def revisione_registrazione(fid: str, caso: dict[str, Any], richieste: list[dict[str, Any]]) -> str:
    from pct.deposito_documenti import revisione_deposito

    return revisione_deposito(fid, {
        "caso": [caso["id"], caso["office_name"], caso["register_number"], caso["register_year"]],
        "richieste": richieste,
    })


def registra_richiesta_da_proposta(fid: str, revisione: str, *, dati_richiesta: dict[str, Any] | None = None) -> dict[str, Any]:
    from pathlib import Path

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.sync import FileLock
    from web.services.tenant_paths import tenant_data_path

    form = request.form if dati_richiesta is None else dati_richiesta
    riferimento = form.get("request_reference", "").strip()
    if not riferimento:
        raise ValueError("Indica il riferimento della richiesta presentata al PDP.")
    if form.get("request_type") not in dict(TIPI_RICHIESTA) or form.get("request_status") not in dict(STATI_RICHIESTA):
        raise ValueError("Tipo o stato della richiesta non previsto.")
    percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
    with FileLock(str(percorso.parent / f".pdp-accesso-{fid}")):
        caso = contesto.caso(fid, crea=False)
        if caso is None:
            raise LookupError("Procedimento PDP non presente.")
        richieste = contesto.repository().list_access_requests(caso["id"])
        if not revisione or revisione_registrazione(fid, caso, richieste) != revisione:
            raise ClassificazioneDepositoAggiornata("Il registro delle richieste è cambiato. Riapri la proposta.")
        if any(str(r.get("request_reference") or "").strip().casefold() == riferimento.casefold() for r in richieste):
            raise ClassificazioneDepositoAggiornata("Il riferimento è già registrato nel procedimento.")
        return _esegui_rotta(fid, AZIONI["richiesta"][0], "case_id", caso["id"], dati_richiesta=dati_richiesta)


def revisione_nuova_attivita(fid: str, caso: dict[str, Any]) -> str:
    from pct.deposito_documenti import revisione_deposito

    return revisione_deposito(fid, {
        "caso": [caso["id"], caso["office_name"], caso["register_number"], caso["register_year"]],
        "attivita": contesto.repository().list_tasks(caso["id"]),
    })


def crea_attivita_da_proposta(fid: str, revisione: str, *, dati_attivita: dict[str, Any] | None = None) -> dict[str, Any]:
    from pathlib import Path

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.sync import FileLock
    from web.services.tenant_paths import tenant_data_path

    percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
    with FileLock(str(percorso.parent / f".pdp-attivita-{fid}")):
        caso = contesto.caso(fid, crea=False)
        if caso is None or not revisione or revisione_nuova_attivita(fid, caso) != revisione:
            raise ClassificazioneDepositoAggiornata("I dati delle attività sono cambiati. Riapri la proposta.")
        return _esegui_rotta(fid, AZIONI["nuova-attivita"][0], "case_id", caso["id"], dati_attivita=dati_attivita)


def revisione_collegamento(fid: str, caso: dict[str, Any], doc_id: str, ruolo: str) -> str:
    from pct.deposito_documenti import revisione_deposito

    fascicolo = contesto.fascicolo_penale(fid)
    doc = next((d for d in fascicolo.documenti if d.id == doc_id and not d.eliminato_il), None)
    if doc is None or ruolo not in dict(RUOLI_DOCUMENTO):
        raise LookupError("Documento o ruolo non disponibile nel fascicolo.")
    return revisione_deposito(fid, {
        "caso": [caso["id"], caso["office_name"], caso["register_number"], caso["register_year"]],
        "documento": [doc.id, doc.nome, doc.hash_sha256, doc.dimensione_bytes],
        "ruolo": ruolo, "ufficio": fascicolo.tribunale,
        "collegamenti": [d["id"] for d in contesto.repository().list_case_documents(caso["id"])],
    })


def collega_da_proposta(fid: str, doc_id: str, ruolo: str, revisione: str, *, dalla_chat: bool = False) -> dict[str, Any]:
    from pathlib import Path

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.sync import FileLock
    from web.services.tenant_paths import tenant_data_path

    percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
    with FileLock(str(percorso.parent / f".pdp-collegamento-{fid}")):
        try:
            caso = contesto.caso(fid, crea=False)
            corrente = revisione_collegamento(fid, caso, doc_id, ruolo) if caso else ""
        except LookupError:
            corrente = ""
        if not corrente or corrente != revisione:
            raise ClassificazioneDepositoAggiornata("Il documento o i suoi collegamenti sono cambiati. Riapri la proposta.")
        dati_documento = {"local_doc_id": doc_id, "document_role": ruolo} if dalla_chat else None
        return _esegui_rotta(fid, AZIONI["collega-documento"][0], "case_id", caso["id"], dati_documento=dati_documento)


def esegui(fid: str, azione: str, identificativo: str = "") -> dict[str, Any]:
    """Esegue l'azione con la rotta classica collaudata e ne restituisce i messaggi."""
    if azione not in AZIONI:
        raise ValueError("Azione non prevista per l'accesso agli atti.")
    contesto.fascicolo_penale(fid)
    endpoint, chiave = AZIONI[azione]
    valore = identificativo if chiave == "task_id" else contesto.caso(fid)["id"]
    if not valore:
        raise ValueError("Indica l'attività da completare.")
    if azione == "completa-attivita" and "revisioneAttivita" in request.form:
        caso = contesto.caso(fid, crea=False)
        task = contesto.repository().get_task(valore)
        if caso is None or task["criminal_case_id"] != caso["id"]:
            raise LookupError("Attività non presente nel procedimento PDP del fascicolo.")
    return _esegui_rotta(fid, endpoint, chiave, valore)


def completa_attivita_da_proposta(fid: str, task_id: str, revisione: str) -> dict[str, Any]:
    caso = contesto.caso(fid, crea=False)
    task = contesto.repository().get_task(task_id)
    if caso is None or task["criminal_case_id"] != caso["id"]:
        raise LookupError("Attività non presente nel procedimento PDP del fascicolo.")
    return _esegui_rotta(fid, AZIONI["completa-attivita"][0], "task_id", task_id, revisione_attesa=revisione)


def _esegui_rotta(fid: str, endpoint: str, chiave: str, valore: str, **dati: Any) -> dict[str, Any]:
    precedenti = session.pop("_flashes", [])
    try:
        risultato = current_app.view_functions[endpoint](id_fasc=fid, **{chiave: valore}, **dati)
        esito = session.pop("_flashes", [])
        # La rotta classica rifiuta con (risposta, 403/404) se manca il permesso o il fascicolo
        # non è visibile: qui il rifiuto diventa un errore, non un esito positivo senza scrittura.
        stato = risultato[1] if isinstance(risultato, tuple) and len(risultato) > 1 else None
        if stato == 403:
            raise PermissionError("Operazione non autorizzata.")
        if stato == 404:
            raise LookupError("Fascicolo non disponibile.")
    finally:
        if precedenti:
            session["_flashes"] = precedenti
    messaggi = [{"tono": categoria, "testo": str(testo)} for categoria, testo in esito]
    errore = next((m["testo"] for m in messaggi if m["tono"] in {"danger", "error"}), "")
    if errore:
        raise ValueError(errore)
    return {"ok": True, "messaggi": messaggi, **(risultato if isinstance(risultato, dict) else {})}


__all__ = ["AZIONI", "esegui", "quadro"]
