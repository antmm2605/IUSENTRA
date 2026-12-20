"""Runtime Flask per l'indicizzazione Lex dei documenti fascicolo."""

from __future__ import annotations

import logging
import os
import time

from pathlib import Path
from typing import Any

from flask import current_app, g, has_app_context, has_request_context, request, session

from pct.document_crypto import doc_key
from pct.document_intelligence import DocumentAIRepository, DocumentAIService, LexIndexingSummary
from pct.document_intelligence.catalog_pipeline import FascicoloDocumentCatalogPipeline
from pct.document_intelligence.catalog_resolver import REGISTRY_VERSION, RESOLVER_VERSION
from pct.bozze_passi.modello import e_bozza_del_software
from pct.document_intelligence.certezza_lettura import SOGLIA_CERTEZZA, motivo_da_confermare, riepilogo_catalogo, stato_catalogo
from pct.document_intelligence.security import DocumentAINotFound, DocumentAIValidationError
from pct.document_intelligence.sources import DocumentAISource, collect_fascicolo_document_sources
from pct.fascicolo_sentenza_economica import (
    AUTOMATION_KEY,
    SENTENZA_VECTOR_SCHEMA_VERSION,
    SentenzaAutomationOutcome,
    apply_sentenza_tribunale_automation,
    extract_contributo_unificato_document_evidence,
)
from pct.fascicolo_registry_document import apply_fascicolo_registry_automation
from web.helpers import get_fascicoli, get_fatturazione
from web.services.storage_runtime import get_request_studio_db, get_request_storage_runtime
from web.services.tenant_paths import tenant_data_path


def fascicoli_db_path() -> str:
    if has_request_context():
        return tenant_data_path(
            "FASCICOLI_DB",
            str(
                current_app.config.get("FASCICOLI_DB")
                or current_app.config.get("FASCICOLI_DB_PATH")
                or Path(current_app.instance_path) / "fascicoli" / "fascicoli.json"
            ),
            require_tenant=bool(current_app.config.get("MULTI_TENANT") or getattr(g, "multi_tenant_enabled", False)),
        )
    if has_app_context():
        return str(
            current_app.config.get("FASCICOLI_DB")
            or current_app.config.get("FASCICOLI_DB_PATH")
            or Path(current_app.instance_path) / "fascicoli" / "fascicoli.json"
        )
    return str(Path("data") / "fascicoli" / "fascicoli.json")


def document_ai_tenant_id() -> str:
    if has_request_context():
        tenant = getattr(g, "tenant", None)
        slug = str(getattr(tenant, "slug", "") or "").strip()
        if slug:
            return slug
        user = g.get("utente_corrente")
        user_slug = str(getattr(user, "tenant_slug", "") or session.get("tenant_slug") or "").strip()
        if user_slug:
            return user_slug
    if has_app_context():
        profile = get_request_storage_runtime(fascicoli_db_path())
        return profile.tenant_slug or "single-studio"
    return "single-studio"


def document_ai_user_context() -> dict[str, Any]:
    user = g.get("utente_corrente") if has_request_context() else None
    context: dict[str, Any] = {
        "user": user,
        "user_id": str(getattr(user, "id", "") or getattr(user, "username", "") or ""),
    }
    if has_request_context() and getattr(g, "api_tenant_authenticated", False):
        tenant_slug = str(getattr(g, "api_tenant_slug", "") or getattr(g, "tenant_context_slug", "") or "").strip()
        context.update(
            {
                "user_id": f"api:{tenant_slug or 'tenant'}",
                "tenant_slug": tenant_slug,
                "skip_permission_check": True,
            }
        )
    return context


def build_document_ai_repository() -> DocumentAIRepository:
    """Solo l'archivio delle catalogazioni, senza caricare i fascicoli: per chi deve soltanto leggerle."""
    anchor = fascicoli_db_path()
    structured_db = get_request_studio_db(anchor) if has_app_context() else None
    return DocumentAIRepository.from_fascicoli_db(anchor, structured_db=structured_db, initialize_schema=structured_db is None)


def build_document_ai_service(*, read_only: bool = False) -> DocumentAIService:
    anchor = fascicoli_db_path()
    max_size = 25 * 1024 * 1024
    if has_app_context():
        configured = current_app.config.get("DOCUMENT_AI_MAX_UPLOAD_BYTES")
        max_size = int(configured) if configured is not None else int(current_app.config.get("MAX_UPLOAD_MB", 25)) * 1024 * 1024
        if max_size <= 0:
            raise ValueError("Il limite di acquisizione documentale deve essere positivo.")
    if read_only:
        from web.services.document_intelligence_readonly import build_readonly_service

        return build_readonly_service(anchor, max_size_bytes=max_size)
    structured_db = get_request_studio_db(anchor) if has_app_context() else None
    consultazione = has_request_context() and request.method == "GET" and request.endpoint == "api_v1_react.fascicolo_react_dettaglio"
    key = (document_ai_tenant_id(), anchor, id(structured_db), max_size)
    if consultazione:
        cached = getattr(g, '_document_ai_service_consultazione', None)
        if cached is not None and cached[0] == key:
            return cached[1]
    repository = DocumentAIRepository.from_fascicoli_db(
        anchor, structured_db=structured_db,
        initialize_schema=structured_db is None,
    )
    from web.services.identita_cliente_runtime import identita_del_cliente

    service = DocumentAIService(repository, get_fascicoli(), max_size_bytes=max_size, identita_cliente=identita_del_cliente)
    from web.services.document_intelligence_controller import controller_for_sources

    service._reading_controller_factory = controller_for_sources
    if consultazione:
        g._document_ai_service_consultazione = (key, service)
    return service


def collect_document_ai_sources_for_fascicolo(
    fascicolo_id: str,
    *,
    tenant_id: str | None = None,
    allow_content_read: bool = True,
) -> list[DocumentAISource]:
    gestore = get_fascicoli()
    fascicolo = gestore.get(str(fascicolo_id or "").strip())
    if not fascicolo:
        return []
    try:
        from web.services.document_crypto import decrypt_doc
    except Exception:
        decrypt_doc = None
    try:
        from web.services.registro_letture_runtime import impronte_contenuto

        # La consultazione riusa le impronte già registrate: nessuna migrazione
        # o scrittura. L'acquisizione conserva invece l'apprendimento nativo.
        options = {"sola_lettura": True} if not allow_content_read else {}
        impronte = impronte_contenuto(str(fascicolo_id or "").strip(), **options)
    except Exception:
        impronte = None
    if not allow_content_read and decrypt_doc is not None and impronte is not None:
        impronte.precarica(getattr(fascicolo, "documenti", []) or [])
    return collect_fascicolo_document_sources(
        tenant_id=tenant_id or document_ai_tenant_id(),
        fascicolo_id=str(fascicolo_id or "").strip(),
        fascicolo=fascicolo,
        documents_root=getattr(gestore, "documents_dir", Path(".")),
        decrypt=decrypt_doc,
        impronte=impronte,
        allow_content_read=allow_content_read,
    )


def assert_document_ai_fascicolo_current_tenant(fascicolo_id: str) -> None:
    """Fail closed when a requested fascicolo is not in the current tenant repository."""

    value = str(fascicolo_id or "").strip()
    if not value:
        raise DocumentAINotFound("Documento o fascicolo non trovato")
    fascicolo = get_fascicoli().get(value)
    if not fascicolo:
        raise DocumentAINotFound("Documento o fascicolo non trovato")


def build_document_catalog_payload(
    fascicolo_id: str,
    *,
    process: bool = False,
    retry: bool = False,
    user_context: object | None = None,
) -> dict[str, Any]:
    """Restituisce il catalogo SQL del fascicolo, con eventuale elaborazione esplicita.

    La lettura normale non avvia OCR né ricerca fonti: il pulsante React può
    richiedere l'elaborazione solo dopo che Document AI ha indicizzato i file.
    """

    assert_document_ai_fascicolo_current_tenant(fascicolo_id)
    tenant_id = document_ai_tenant_id()
    context = user_context if user_context is not None else document_ai_user_context()
    service = build_document_ai_service()
    fascicolo = get_fascicoli().get(str(fascicolo_id or "").strip())
    if not fascicolo:
        raise DocumentAINotFound("Documento o fascicolo non trovato")
    sources = collect_document_ai_sources_for_fascicolo(fascicolo_id, tenant_id=tenant_id, allow_content_read=False)
    actor = (
        str((context or {}).get("user_id") or "catalogazione-documentale")
        if isinstance(context, dict)
        else "catalogazione-documentale"
    )
    from web.services.archivio_letture_runtime import testi_indice_archivio
    from web.services.identita_cliente_runtime import identita_del_cliente

    identita = identita_del_cliente(fascicolo)
    # Le acquisizioni terminano prima della transazione di catalogazione: OCR
    # e impronte possono usare repository verticali con connessioni proprie.
    texts = testi_indice_archivio(fascicolo) if process else {}
    pipeline = FascicoloDocumentCatalogPipeline(
        service.repository, text_provider=lambda document_id: texts.get(document_id, ""), client_name=identita["nome"],
        client_id=identita["id"], client_tax_code=identita["codice_fiscale"], client_birth_date=identita["data_nascita"],
    )
    run = pipeline.run(
        tenant_id=tenant_id,
        fascicolo=fascicolo,
        sources=sources,
        actor=actor,
        process=process,
        retry=retry,
    )
    assignments = service.repository.list_catalog_assignments(tenant_id, str(fascicolo_id))
    # La lista è ordinata dalla versione più recente. Il vecchio dict
    # sovrascriveva l'esito nuovo con quello storico dello stesso documento.
    by_document = {}
    latest_by_document: dict[str, Any] = {}
    for assignment in assignments:
        by_document.setdefault((assignment.document_id, assignment.document_sha256), assignment)
        latest_by_document.setdefault(assignment.document_id, assignment)
    # Senza leggere il file la lista conosce solo l'impronta del file cifrato a
    # riposo, mentre la catalogazione usa quella del contenuto in chiaro: per i
    # documenti di cui il registro non ha ancora imparato l'impronta (tipico dei
    # .pdf.p7m) il catalogo risultava «non letto» pur essendo catalogato.
    archive_hash = {str(doc.id): str(getattr(doc, "hash_sha256", "") or "") for doc in getattr(fascicolo, "documenti", []) or []}
    source_urls_by_rule: dict[str, dict[str, str]] = {}
    documents: list[dict[str, Any]] = []
    for source in sources:
        document_id = str(source.source_id or source.metadata.get("documento_id") or "")
        assignment = by_document.get((document_id, source.sha256))
        if assignment is None and source.sha256 and source.sha256 == archive_hash.get(document_id) and doc_key() is not None:
            assignment = latest_by_document.get(document_id)
        if assignment and assignment.rule_set_id not in source_urls_by_rule:
            source_urls_by_rule[assignment.rule_set_id] = _catalog_source_urls(service.repository, assignment)
        documents.append(
            {
                "document_id": document_id,
                "filename": source.filename,
                "supported": bool(source.supported),
                "sha256": source.sha256,
                "indexed": bool(assignment),
                "assignment": _catalog_assignment_payload(service.repository, assignment, source_urls=source_urls_by_rule.get(assignment.rule_set_id)) if assignment else None,
            }
        )
    # La lettura GET resta read-only: il registro delle letture si aggiorna
    # soltanto dopo un'elaborazione esplicita, con la versione realmente
    # usata dall'assegnazione e non con quella corrente del resolver.
    if process:
        _registra_catalogo(fascicolo_id, sources, by_document)
    current = [item["assignment"] for item in documents if item["assignment"]]
    stale_assignments = [
        assignment for assignment in current
        if str(assignment.get("resolver_version") or "") != RESOLVER_VERSION
    ]
    stale_manual_or_confirmed = [
        assignment for assignment in stale_assignments
        if str(assignment.get("source_state") or "") == "manual_override"
        or str(assignment.get("status") or "") == "confirmed"
    ]
    # Un solo calcolo dei conteggi (certezza_lettura.riepilogo_catalogo), lo stesso del quadro e della Lettura:
    # documenti = catalogati + da verificare + in attesa; catalogati = automatici + confermati + proposti.
    riepilogo = riepilogo_catalogo((item["assignment"] or {}).get("status") for item in documents)
    summary = {
        "total": riepilogo["catalogati"],
        "catalogued": riepilogo["automatici"],
        "proposed": riepilogo["proposti"],
        "confirmed": riepilogo["confermati"],
        "review_required": riepilogo["da_verificare"],
        "errors": len(run.errors),
        "stale": len(stale_assignments),
        "stale_assignments": len(stale_assignments),
        "stale_manual_or_confirmed": len(stale_manual_or_confirmed),
    }
    summary["waiting_for_index"] = riepilogo["in_attesa"]
    summary["awaiting_index"] = riepilogo["in_attesa"]
    summary["source_documents"] = riepilogo["documenti"]
    summary["certainty_threshold"] = SOGLIA_CERTEZZA
    bozze_studio = [
        {"document_id": str(doc.id), "filename": str(getattr(doc, "nome", "") or "")}
        for doc in getattr(fascicolo, "documenti", []) or [] if e_bozza_del_software(doc)
    ]
    summary["studio_drafts"] = len(bozze_studio)
    return {
        "fascicolo_id": str(fascicolo_id),
        "resolver_version": RESOLVER_VERSION,
        "registry_version": REGISTRY_VERSION,
        "summary": summary,
        "run": run.to_dict(),
        "documents": documents,
        # Le bozze preparate dal software: non sono documenti del fascicolo, il pannello le mostra a parte.
        "studio_drafts": bozze_studio,
    }


def resolve_document_catalog_assignment(
    fascicolo_id: str,
    document_id: str,
    *,
    status: str,
    note: str = "",
    evidence_acknowledged: bool = False,
    user_context: object | None = None,
    modalita: str = "singola",
) -> dict[str, Any]:
    """Conferma o respinge la voce proposta per un documento.

    `modalita` distingue la conferma del singolo documento dalla conferma massiva del pannello: solo la prima vale
    come etichetta decisa dall'avvocato per misurare e addestrare il catalogo (`pct.document_intelligence.verita`).
    """
    assert_document_ai_fascicolo_current_tenant(fascicolo_id)
    tenant_id = document_ai_tenant_id()
    context = user_context if user_context is not None else document_ai_user_context()
    actor = (
        str((context or {}).get("user_id") or "catalogazione-documentale")
        if isinstance(context, dict)
        else "catalogazione-documentale"
    )
    repository = build_document_ai_service().repository
    current_assignment = repository.get_catalog_assignment(tenant_id, str(fascicolo_id), str(document_id))
    if current_assignment is None:
        raise DocumentAINotFound("Catalogazione del documento non trovata")
    evidence = repository.list_catalog_evidence(current_assignment.id)
    if status == "confirmed" and not evidence:
        raise DocumentAIValidationError(
            "Non è possibile confermare: manca una prova letta dal contenuto. Correggi il catalogo manualmente oppure aggiorna l’indice."
        )
    if status == "confirmed" and not evidence_acknowledged:
        raise DocumentAIValidationError("Apri “Prova e fonti” e attesta la lettura prima di confermare.")
    assignment = repository.resolve_catalog_assignment(
        tenant_id=tenant_id,
        fascicolo_id=str(fascicolo_id),
        document_id=str(document_id),
        actor=actor,
        status=status,
        note=note,
    )
    if assignment is None:
        raise DocumentAINotFound("Catalogazione del documento non trovata")
    repository.append_audit_event(
        {
            # Lo stesso documento può essere rivisto più volte: l'identificativo include il momento della revisione.
            "id": f"catalog-review-{assignment.id}-{assignment.updated_at}",
            "tenant_id": tenant_id,
            "fascicolo_id": str(fascicolo_id),
            "document_id": str(document_id),
            "version_id": assignment.document_version_id,
            "user_id": actor,
            "event_type": "document_catalog.reviewed",
            "timestamp": assignment.updated_at,
            "sha256": assignment.document_sha256,
            "filename": str(assignment.metadata.get("filename") or ""),
            "status": status,
            "payload": {
                "note_length": len(str(note or "")),
                "evidence_acknowledged": bool(evidence_acknowledged) if status == "confirmed" else False,
                "evidence_count": len(evidence),
                "evidence_types": sorted({str(item.evidence_type or "") for item in evidence if item.evidence_type}),
                "modalita": "massiva" if modalita == "massiva" else "singola",
                "voce": str(getattr(assignment, "document_label", "") or ""),
            },
        }
    )
    _revisione_lex(assignment, tenant_id, {"confirmed": "confermata", "rejected": "respinta"}.get(status, "da_rivedere"))
    return _catalog_assignment_payload(repository, assignment)


def _revisione_lex(assignment: Any, tenant_id: str, esito: str) -> None:
    """La decisione dell'avvocato su una voce proposta da Lex entra nella catena probatoria."""
    provenienza = dict((dict(getattr(assignment, "metadata", None) or {}).get("lex_lettura") or {}).get("provenienza") or {})
    if not provenienza.get("sigillo"):
        return
    from web.services.provenienza_runtime import registra_revisione

    registra_revisione(str(assignment.fascicolo_id), provenienza, esito, oggetto=str(assignment.document_id),
                       tenant_id=tenant_id, riferimento=str(assignment.updated_at or ""))


def override_document_catalog_assignment(
    fascicolo_id: str,
    document_id: str,
    *,
    document_label: str,
    document_section: str,
    document_nature: str,
    deposit_role: str,
    deposit_candidate: bool,
    note: str = "",
    user_context: object | None = None,
) -> dict[str, Any]:
    """Registra la correzione dell'avvocato nel catalogo SQL del fascicolo."""

    assert_document_ai_fascicolo_current_tenant(fascicolo_id)
    tenant_id = document_ai_tenant_id()
    context = user_context if user_context is not None else document_ai_user_context()
    actor = (
        str((context or {}).get("user_id") or "catalogazione-documentale")
        if isinstance(context, dict)
        else "catalogazione-documentale"
    )
    repository = build_document_ai_service().repository
    precedente = repository.get_catalog_assignment(tenant_id, str(fascicolo_id), str(document_id))
    assignment = repository.override_catalog_assignment(
        tenant_id=tenant_id,
        fascicolo_id=str(fascicolo_id),
        document_id=str(document_id),
        actor=actor,
        document_label=document_label,
        document_section=document_section,
        document_nature=document_nature,
        deposit_role=deposit_role,
        deposit_candidate=bool(deposit_candidate),
        note=note,
    )
    if assignment is None:
        raise DocumentAINotFound("Catalogazione del documento non trovata")
    _revisione_lex(assignment, tenant_id, "corretta")
    repository.append_audit_event(
        {
            "id": f"catalog-override-{assignment.id}-{assignment.updated_at}",
            "tenant_id": tenant_id,
            "fascicolo_id": str(fascicolo_id),
            "document_id": str(document_id),
            "version_id": assignment.document_version_id,
            "user_id": actor,
            "event_type": "document_catalog.overridden",
            "timestamp": assignment.updated_at,
            "sha256": assignment.document_sha256,
            "filename": str(assignment.metadata.get("filename") or ""),
            "status": "confirmed",
            "payload": {
                "fields": [
                    "document_label",
                    "document_section",
                    "document_nature",
                    "deposit_role",
                    "deposit_candidate",
                ],
                "note_length": len(str(note or "")),
                # Voce proposta prima della correzione e voce decisa: la coppia insegna dove il catalogo sbagliava.
                "prima": {"voce": str(getattr(precedente, "document_label", "") or ""),
                          "sezione": str(getattr(precedente, "document_section", "") or ""),
                          "origine": str(getattr(precedente, "source_state", "") or "")},
                "dopo": {"voce": assignment.document_label, "sezione": assignment.document_section,
                         "natura": assignment.document_nature},
            },
        }
    )
    return _catalog_assignment_payload(repository, assignment)


def _catalog_source_urls(repository: DocumentAIRepository, assignment: Any) -> dict[str, str]:
    snapshots = repository.list_catalog_source_snapshots(assignment.tenant_id, assignment.rule_set_id) if assignment.rule_set_id else []
    return {str(row.get("source_id") or ""): str(row.get("official_url") or "") for row in snapshots}


def _catalog_assignment_payload(repository: DocumentAIRepository, assignment: Any, *, source_urls: dict[str, str] | None = None) -> dict[str, Any]:
    if assignment is None:
        return {}
    if source_urls is None:
        source_urls = _catalog_source_urls(repository, assignment)
    evidenze = repository.list_catalog_evidence(assignment.id)
    # La regola della certezza (direttiva del 10/11/2026): proposta certa dal contenuto = catalogata in automatico.
    stato = stato_catalogo(assignment.status, assignment.confidence, ha_prova=bool(evidenze),
                           automatico=bool((assignment.metadata or {}).get("automatic_classification")))
    return {
        "id": assignment.id,
        "document_id": assignment.document_id,
        "document_sha256": assignment.document_sha256,
        "profile_id": assignment.profile_id,
        "legal_area": assignment.legal_area,
        "legal_branch": assignment.legal_branch,
        "legal_subfamily": assignment.legal_subfamily,
        "document_nature": assignment.document_nature,
        "document_label": assignment.document_label,
        "document_section": assignment.document_section,
        "deposit_role": assignment.deposit_role,
        "deposit_candidate": bool(assignment.deposit_candidate),
        "status": stato,
        "certainty_note": motivo_da_confermare(assignment.status, assignment.confidence, ha_prova=bool(evidenze)),
        "confidence": int(assignment.confidence),
        "source_state": assignment.source_state,
        "resolver_version": assignment.resolver_version,
        "reason": assignment.reason,
        "updated_at": assignment.updated_at,
        "confirmed_at": assignment.confirmed_at,
        "candidates": [
            {
                "profile_id": item.profile_id,
                "document_label": item.document_label,
                "confidence": int(item.confidence),
                "reason": item.reason,
            }
            for item in repository.list_catalog_candidates(assignment.id)
        ],
        "evidence": [
            {
                "type": item.evidence_type,
                "locator": item.locator,
                "excerpt": item.excerpt,
                "weight": int(item.weight),
                "official_url": source_urls.get(item.locator, "") if item.evidence_type == "legal_source" else "",
            }
            for item in evidenze
        ],
    }


def build_lex_indexing_summary_payload(
    fascicolo_id: str,
    *,
    process: bool = False,
    retry_errors: bool = False,
    user_context: object | None = None,
    apply_automations: bool = True,
    forza: bool = False,
    fine_turno: float | None = None,
    registra_se_pronto: bool = False,
    aggiorna_catalogo: bool = True,
) -> dict[str, Any]:
    """Consulta SQL; il comando autorizza soltanto le fonti correnti ancora dovute.

    Le opzioni storiche forza/retry non aggirano i bersagli persistenti del
    recupero. Una versione nuova dell'estrattore non riapre risultati positivi.
    """
    from web.services.document_index_outcomes import summary_with_registered_outcomes

    tenant_id = document_ai_tenant_id()
    context = user_context if user_context is not None else document_ai_user_context()
    if not process:
        from web.services.document_intelligence_readonly import collect_readonly_sources

        service = build_document_ai_service(read_only=True)
        sources = collect_readonly_sources(service, tenant_id, fascicolo_id)
        return summary_with_registered_outcomes(service, tenant_id, fascicolo_id, sources, context).to_dict()
    assert_document_ai_fascicolo_current_tenant(fascicolo_id)
    service = build_document_ai_service()
    recupero: dict[str, int] | None = None
    if retry_errors:
        recupero = richiedi_recupero_errori_indice(fascicolo_id, context)
        if fine_turno is None:
            fine_turno = time.monotonic() + _secondi_riprova_errori()
    sources = collect_document_ai_sources_for_fascicolo(
        fascicolo_id, tenant_id=tenant_id, allow_content_read=False)
    result = service.process_lex_indexing_sources(
        tenant_id, fascicolo_id, sources, context, retry_errors=retry_errors,
        **({"fine_turno": fine_turno} if fine_turno is not None else {}),
        **({"aggiorna_catalogo": False} if not aggiorna_catalogo else {}),
        **({"catalogo_solo_letti": True} if recupero is not None else {}))
    payload = result.summary.to_dict()
    if recupero is not None:
        _esito_recupero_nel_riepilogo(payload, recupero, result)
    _riallinea_fonti_superate(fascicolo_id, sources, payload)
    if (getattr(result, "rinviato", False) or result.summary.indexing or result.summary.queued
            or result.summary.stale or result.summary.not_indexed):
        payload["rinviato"] = True
        return payload
    from web.services.document_intelligence_controller import record_index_summary

    record_index_summary(fascicolo_id, result.summary)
    if apply_automations:
        payload.update(_apply_ready_document_automations(
            service=service, tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            sources=sources, user_context=context))
    return payload


def _secondi_riprova_errori() -> float:
    """Quanto «Riprova errori» legge dentro la richiesta; il resto prosegue in sfondo con gli stessi bersagli."""
    try:
        return max(0.0, float(os.environ.get("IUSENTRA_RIPROVA_ERRORI_SECONDI", "25")))
    except ValueError:
        return 25.0


def richiedi_recupero_errori_indice(fascicolo_id: str, user_context: object) -> dict[str, int]:
    """«Riprova errori»: registra nel registro delle letture il recupero mirato dei soli documenti in errore.

    Con il controller delle letture un documento in errore si rilegge solo se è un bersaglio esplicito del
    recupero (``letture_lavori.recovery_generation``, docs/REGISTRO_LETTURE.md). Il bersaglio si registra anche
    con un evento del fascicolo in attesa o in lavoro, non riapre i documenti già letti e non si duplica; lo
    stesso evento, accodato con priorità, fa proseguire in sfondo quello che la richiesta non riesce a leggere.
    """
    from pct.document_intelligence.security import assert_user_can_write
    from web.services.registro_letture_runtime import _lettura_dopo_evento, registro_corrente, tenant_corrente

    assert_user_can_write(user_context)
    esito = registro_corrente().richiedi_recupero_lettore(tenant_corrente(), fascicolo_id, "indice_documentale")
    if esito["richiesti"] or esito["gia_richiesti"]:
        _lettura_dopo_evento(fascicolo_id)
    current_app.logger.info(
        "Riprova errori dell'indice: fascicolo=%s in_errore=%s richiesti=%s gia_richiesti=%s",
        fascicolo_id, esito["in_errore"], esito["richiesti"], esito["gia_richiesti"])
    return esito


def _esito_recupero_nel_riepilogo(payload: dict[str, Any], recupero: dict[str, int], result: Any) -> None:
    letti = int(getattr(result, "indexed", 0) or 0)
    restanti = max(0, int(payload.get("errors") or 0)) if getattr(result, "rinviato", False) else 0
    payload["recupero"] = {**recupero, "letti_ora": letti, "in_sfondo": bool(getattr(result, "rinviato", False))}
    if getattr(result, "rinviato", False) and restanti:
        payload["warnings"] = [
            f"Rilettura richiesta per {recupero['in_errore']} documenti in errore: {letti} letti ora, "
            "gli altri proseguono in sfondo. Aggiorna la pagina fra qualche minuto."
        ] + list(payload.get("warnings") or [])


def _riallinea_fonti_superate(fascicolo_id: str, sources: list[DocumentAISource], payload: dict[str, Any]) -> None:
    """Documenti cambiati mentre si leggevano: inventario riallineato, lettura ripresa in sfondo, riepilogo in italiano.

    Il controller li ha saltati senza ricevuta negativa (docs/REGISTRO_LETTURE.md): l'evento ``documento_aggiornato``
    allinea l'inventario all'impronta corrente e accoda la lettura del fascicolo, senza fermare gli altri documenti.
    """
    superate = [str(source.filename or "") for source in sources
                if dict(getattr(source, "metadata", {}) or {}).get("_controller_superata")]
    if not superate:
        return
    from web.services.registro_letture_runtime import documento_aggiornato

    documento_aggiornato(fascicolo_id)
    payload["fonti_riallineate"] = len(superate)
    payload["warnings"] = [
        (f"{superate[0]} è cambiato durante la lettura" if len(superate) == 1
         else f"{len(superate)} documenti sono cambiati durante la lettura")
        + ": l'inventario è stato riallineato e la lettura riprende in sfondo. Gli altri documenti sono stati letti."
    ] + list(payload.get("warnings") or [])


def _registra_catalogo(fascicolo_id: str, sources: list[DocumentAISource], by_document: dict[tuple[str, str], Any]) -> None:
    """Nel registro delle letture un documento con assegnazione di catalogo (stessa impronta) risulta catalogato."""
    try:
        from pct.registro_letture import Oggetto
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        from web.services.catalogo_archivio_runtime import conferma_catalogo_archiviato

        letti: list[Oggetto] = []
        non_leggibili: list[Oggetto] = []
        inventario = _inventario_registro(registro, tenant, fascicolo_id)
        for source in sources:
            document_id = str(dict(getattr(source, "metadata", {}) or {}).get("documento_id") or source.source_id or "")
            oggetto = _oggetto_del_registro(inventario, source)
            if by_document.get((document_id, source.sha256)) is not None:
                letti.append(oggetto)
            elif not source.supported:
                non_leggibili.append(oggetto)
        fid = str(fascicolo_id or "")
        if letti:
            conferma_catalogo_archiviato(registro, tenant, fid, letti, by_document.values())
        if non_leggibili:
            da_segnare = registro.da_leggere(tenant, fid, "catalogo", oggetti=non_leggibili)
            registro.segna_letti(tenant, fid, da_segnare, "catalogo", stato="non_leggibile", esito={"motivo": "formato non supportato"})
    except Exception as exc:
        current_app.logger.debug("Registro letture non aggiornato per il catalogo: %s", exc)


def _inventario_registro(registro: Any, tenant: str, fascicolo_id: str) -> dict[str, Any]:
    try:
        return {o.oggetto_id: o for o in registro.oggetti(tenant, str(fascicolo_id or "")) if o.tipo == "documento"}
    except Exception:
        return {}


def _oggetto_del_registro(inventario: dict[str, Any], source: DocumentAISource) -> Any:
    """L'oggetto dell'inventario con la sua impronta, se il contenuto è lo stesso.

    Fino alla 2.480.14 l'indice e il catalogo costruivano un oggetto senza l'impronta del file conservato:
    per i documenti cifrati l'esito finiva sotto «dimensione:N» mentre l'inventario li conosce come
    «archivio:<sha>», e migliaia di documenti restavano «da leggere» per sempre (08/11/2026).
    """
    from pct.registro_letture import Oggetto

    oggetto_id = str(dict(getattr(source, "metadata", {}) or {}).get("documento_id") or source.source_id or "")
    sha = str(source.sha256 or "").lower()
    noto = inventario.get(oggetto_id)
    if noto is not None and (not sha or not noto.sha256 or noto.sha256.lower() == sha):
        return noto
    return Oggetto(tipo="documento", oggetto_id=oggetto_id, nome=str(source.filename or ""), sha256=str(source.sha256 or ""), dimensione=int(source.size_bytes or 0))


def registra_indice_senza_lettura(fascicolo_id: str, user_context: object) -> None:
    """Registra l'indice esistente per i chiamanti che non ne hanno già il riepilogo."""
    build_lex_indexing_summary_payload(
        fascicolo_id, user_context=user_context, apply_automations=False, registra_se_pronto=True,
    )


def _registro_indice_documentale(fascicolo_id: str, sources: list[DocumentAISource]) -> dict[str, Any]:
    """Il registro delle letture per l'indice documentale: impronta del fascicolo e stato «invariato»."""
    try:
        from pct.registro_letture import Oggetto, impronta_inventario
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        inventario = _inventario_registro(registro, tenant, fascicolo_id)
        oggetti = [_oggetto_del_registro(inventario, source) for source in sources]
        impronta = impronta_inventario(oggetti)
        return {
            "registro": registro,
            "tenant": tenant,
            "fascicolo_id": str(fascicolo_id or ""),
            "oggetti": oggetti,
            "impronta": impronta,
            # Dimension alone cannot distinguish two different same-sized files.
            "invariato": bool(oggetti) and all(
                len(o.sha256) == 64 and all(c in "0123456789abcdefABCDEF" for c in o.sha256)
                for o in oggetti
            ) and registro.fascicolo_invariato(
                tenant, str(fascicolo_id or ""), "indice_documentale", impronta
            ),
        }
    except Exception as exc:
        current_app.logger.debug("Registro letture non disponibile per l'indice documentale: %s", exc)
        return {"invariato": False}


def _registra_indice_documentale(
    registro: dict[str, Any],
    summary: LexIndexingSummary,
    sources: list[DocumentAISource],
    *,
    service: DocumentAIService,
    tenant_id: str,
    fascicolo_id: str,
    user_context: object,
    chiudi_fascicolo: bool = True,
) -> None:
    """Segna nel registro i documenti indicizzati e, se tutto e' pronto, il fascicolo completo.

    Con ``chiudi_fascicolo=False`` (fonti parziali: un solo documento salvato o caricato) si segnano solo
    i documenti: l'impronta di poche fonti non è quella del fascicolo e non può chiuderne il giro.
    """
    repo = registro.get("registro")
    if repo is None:
        return
    try:
        from pct.document_intelligence.busta_cifrata import CODICE_BUSTA_CIFRATA, NOTA_BUSTA_CIFRATA, causa_busta_cifrata, e_busta_cifrata
        from pct.document_intelligence.indexer import _ready_source_has_extracted_text, _state_for_source

        tenant = str(registro.get("tenant") or "")
        oggetti = list(registro.get("oggetti") or [])
        records = list(service.list_fascicolo_documents(tenant_id, fascicolo_id, user_context) or [])
        stati = {}
        for source in sources:
            identificativo = str(dict(getattr(source, "metadata", {}) or {}).get("documento_id") or source.source_id or "")
            if identificativo:
                stato = str(_state_for_source(source, records) or "")
                if stato == "ready" and not _ready_source_has_extracted_text(
                    service, tenant_id=tenant_id, fascicolo_id=fascicolo_id,
                    source=source, records=records,
                ):
                    stato = "error"
                stati[identificativo] = stato
        supportati = {
            str(dict(getattr(source, "metadata", {}) or {}).get("documento_id") or source.source_id or ""): bool(source.supported)
            for source in sources
        }
        # Esiti per identità e impronta: il nome può contenere due punti ed essere duplicato.
        errori_per_fonte = {
            (str(item.get("document_id") or item.get("source_id") or ""), str(item.get("sha256") or "")): item
            for item in [*list(getattr(summary, "source_errors", []) or []), *list(getattr(summary, "source_notes", []) or [])]
            if str(item.get("tenant_id") or "") == tenant_id
            and str(item.get("fascicolo_id") or "") == fascicolo_id
        }
        letti = 0
        registrati = 0
        for oggetto in oggetti:
            stato = stati.get(oggetto.oggetto_id, "")
            errore = errori_per_fonte.get((oggetto.oggetto_id, oggetto.sha256), {})
            if stato == "ready":
                repo.segna_letto(tenant, fascicolo_id, oggetto, "indice_documentale", esito={"stato": stato})
                letti += 1
                registrati += 1
            elif not supportati.get(oggetto.oggetto_id, True):
                # Formato non indicizzabile (binari, archivi): non e' un errore da ritentare.
                repo.segna_letto(tenant, fascicolo_id, oggetto, "indice_documentale", stato="non_leggibile", esito={"stato": stato, "motivo": "formato non supportato"})
                registrati += 1
            elif (stato == "error" or errore) and (
                    causa_busta_cifrata(errore.get("error_code"), errore.get("message")) or e_busta_cifrata(oggetto.nome)):
                # Busta Atto.enc cifrata per l'ufficio (D.M. 44/2011 art. 14): non applicabile, mai errore.
                repo.segna_letto(tenant, fascicolo_id, oggetto, "indice_documentale", stato="non_leggibile", esito={"stato": "not_applicable", "motivo": NOTA_BUSTA_CIFRATA, "error_code": CODICE_BUSTA_CIFRATA})
                registrati += 1
            elif stato == "error" or errore:
                repo.segna_letto(tenant, fascicolo_id, oggetto, "indice_documentale", stato="errore", esito={"stato": "error", "motivo": str(errore.get("message") or "Lettura precedente non completata."), "error_code": str(errore.get("error_code") or "source_processing_failed")})
                registrati += 1
        # Il giro e' completo quando ogni documento ha un esito registrato con questa
        # impronta, leggibile o no: la Lettura non riproverà da sola gli stessi errori.
        completa = bool(oggetti) and registrati == len(oggetti)
        if not chiudi_fascicolo:
            return
        repo.segna_fascicolo(
            tenant, fascicolo_id, "indice_documentale", impronta=str(registro.get("impronta") or ""),
            oggetti_totali=len(oggetti), oggetti_letti=letti, stato="completa" if completa else "parziale",
            esito={"pronti": int(summary.ready or 0), "errori": int(summary.errors or 0)},
        )
    except Exception as exc:
        current_app.logger.debug("Registro letture non aggiornato per l'indice documentale: %s", exc)


def indicizza_e_registra(
    service: DocumentAIService,
    tenant_id: str,
    fascicolo_id: str,
    sources: list[DocumentAISource],
    user_context: object,
    **opzioni: Any,
) -> Any:
    """L'ingresso applicativo parziale usa lo stesso claim per fonte dell'indice."""
    from web.services.document_intelligence_controller import controller_for_sources

    service._reading_controller_factory = controller_for_sources
    return service.process_lex_indexing_sources(
        tenant_id, fascicolo_id, sources, user_context, **opzioni)


def _lex_summary_needs_automatic_processing(summary: LexIndexingSummary, sources: list[DocumentAISource]) -> bool:
    if summary.queued or summary.stale or summary.not_indexed:
        return True
    if not summary.errors:
        return False
    return any(source.supported and str(source.filename or "").lower().endswith(".p7m") for source in sources)


def apply_sentenza_automation_for_document_text(
    *,
    fascicolo_id: str,
    tenant_id: str,
    document_id: str,
    text: str,
    metadata: dict[str, Any] | None = None,
    actor: str = "",
) -> dict[str, Any]:
    """Applica la matrice sentenza a un singolo documento AI già estratto."""

    clean_metadata = dict(metadata or {})
    clean_metadata.setdefault("tenant_id", tenant_id)
    clean_metadata.setdefault("fascicolo_id", fascicolo_id)
    clean_metadata.setdefault("document_id", document_id)
    fascicoli = get_fascicoli()
    fatturazione = get_fatturazione()
    from web.services.proforma_da_sentenza import ricevuta_contributo_verificata

    outcome = apply_sentenza_tribunale_automation(
        fascicoli_repository=fascicoli,
        fatturazione_repository=fatturazione,
        fascicolo_id=fascicolo_id,
        text=text,
        document_metadata=clean_metadata,
        actor=actor or "Lex AI",
        regime_fiscale=_regime_fiscale_studio(),
        riscontro_contributo=lambda: ricevuta_contributo_verificata(fascicoli.get(fascicolo_id)),
    )
    document_key = _document_key(clean_metadata)
    vector_result: dict[str, Any] = {}
    context = outcome.changes.get("context") if isinstance(outcome.changes, dict) else None
    context_ok = not isinstance(context, dict) or bool(context.get("ok"))
    if (
        outcome.extraction.found
        and context_ok
        and not _sentenza_vector_index_ok(
            fascicoli_repository=fascicoli,
            fascicolo_id=fascicolo_id,
            document_key=document_key,
            metadata=clean_metadata,
        )
    ):
        vector_result = _feed_sentenza_vector_index(
            fascicoli_repository=fascicoli,
            fascicolo_id=fascicolo_id,
            tenant_id=tenant_id,
            text=text,
            metadata=clean_metadata,
            outcome=outcome,
        )
        _record_vector_index_result(
            fascicoli_repository=fascicoli,
            fascicolo_id=fascicolo_id,
            document_key=document_key,
            vector_result=vector_result,
        )
    elif outcome.extraction.found and context_ok:
        vector_result = _existing_sentenza_vector_index(
            fascicoli_repository=fascicoli,
            fascicolo_id=fascicolo_id,
            document_key=document_key,
        )
    payload = outcome.to_dict()
    if vector_result:
        payload["vector_index"] = vector_result
    return payload


def _apply_sentenza_automations_for_ready_documents(
    *,
    service: DocumentAIService,
    tenant_id: str,
    fascicolo_id: str,
    sources: list[DocumentAISource],
    user_context: object,
    registry_results: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    applied: list[dict[str, Any]] = []
    try:
        records = service.list_fascicolo_documents(tenant_id, fascicolo_id, user_context)
    except Exception:
        current_app.logger.exception("Lettura documenti AI non riuscita per automazione sentenza")
        return applied
    source_index = _source_metadata_index(sources)
    contributo_pdf_evidence = _collect_contributo_pdf_evidence_for_records(
        service=service,
        tenant_id=tenant_id,
        fascicolo_id=fascicolo_id,
        records=records,
        source_index=source_index,
        user_context=user_context,
    )
    for record in records:
        if str(getattr(record, "status", "") or "") != "ready":
            continue
        try:
            text_record = service.get_fascicolo_document_text(tenant_id, fascicolo_id, record.id, user_context)
            metadata = _metadata_for_record(record, source_index)
            registry_outcome = apply_fascicolo_registry_automation(
                fascicoli_repository=get_fascicoli(),
                fascicolo_id=fascicolo_id,
                text=text_record.text,
                document_metadata=metadata,
                actor=_actor_from_context(user_context),
            )
            if registry_results is not None and registry_outcome.found:
                registry_results.append(registry_outcome.to_dict())
            if contributo_pdf_evidence:
                metadata["contributo_unificato_pdf"] = dict(contributo_pdf_evidence)
            result = apply_sentenza_automation_for_document_text(
                fascicolo_id=fascicolo_id,
                tenant_id=tenant_id,
                document_id=record.id,
                text=text_record.text,
                metadata=metadata,
                actor=_actor_from_context(user_context),
            )
            if result.get("applied") or result.get("vector_index"):
                applied.append(result)
        except Exception as exc:
            current_app.logger.exception(
                "Automazione sentenza Lex non riuscita per documento %s", getattr(record, "id", "")
            )
            applied.append(
                {
                    "applied": False,
                    "message": "Automazione sentenza non completata.",
                    "document_id": getattr(record, "id", ""),
                    "error": str(exc),
                }
            )
    return applied


def _apply_ready_document_automations(
    *,
    service: DocumentAIService,
    tenant_id: str,
    fascicolo_id: str,
    sources: list[DocumentAISource],
    user_context: object,
) -> dict[str, Any]:
    registry_results: list[dict[str, Any]] = []
    sentenza_results = _apply_sentenza_automations_for_ready_documents(
        service=service,
        tenant_id=tenant_id,
        fascicolo_id=fascicolo_id,
        sources=sources,
        user_context=user_context,
        registry_results=registry_results,
    )
    economic_result: dict[str, Any] = {}
    if any(result.get("applied") for result in registry_results):
        try:
            from web.services.react_fascicoli_bridge import _ensure_contributo_unificato_for_fascicolo

            fascicoli = get_fascicoli()
            fascicolo = fascicoli.get(fascicolo_id)
            if fascicolo is not None:
                economic_result = _ensure_contributo_unificato_for_fascicolo(
                    fascicoli_repository=fascicoli,
                    fascicolo=fascicolo,
                    actor=_actor_from_context(user_context),
                    persist=True,
                    force_revalidate=True,
                )
        except Exception as exc:
            current_app.logger.exception("Riallineamento economico post-indicizzazione non riuscito")
            economic_result = {"status": "error", "reason": str(exc)}
    return {
        "sentenza_automation": sentenza_results,
        "fascicolo_automation": registry_results,
        "economic_automation": economic_result,
    }


def _contributo_evidence_score(evidence: dict[str, Any]) -> int:
    probe = f"{str(evidence.get('filename') or '')} {str(evidence.get('titolo') or '')}".casefold()
    score = 0
    if "contributo" in probe:
        score += 30
    if evidence.get("esente") is True or "esente" in probe or "non dovuto" in probe or "prenotazione a debito" in probe:
        score += 25
    if "c.u" in probe or " c u " in probe:
        score += 20
    if "pagopa" in probe or "pago pa" in probe:
        score += 10
    return score


def _collect_contributo_pdf_evidence_for_records(
    *,
    service: DocumentAIService,
    tenant_id: str,
    fascicolo_id: str,
    records: list[Any],
    source_index: dict[str, dict[str, Any]],
    user_context: object,
) -> dict[str, Any]:
    best: dict[str, Any] = {}
    for record in records:
        if str(getattr(record, "status", "") or "") != "ready":
            continue
        try:
            metadata = _metadata_for_record(record, source_index)
            text_record = service.get_fascicolo_document_text(tenant_id, fascicolo_id, record.id, user_context)
            evidence = extract_contributo_unificato_document_evidence(text_record.text, metadata)
        except Exception:
            continue
        if evidence and (not best or _contributo_evidence_score(evidence) > _contributo_evidence_score(best)):
            best = evidence
    return best


def _source_metadata_index(sources: list[DocumentAISource]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for source in sources:
        metadata = source.public_metadata()
        nested = metadata.get("metadata")
        if isinstance(nested, dict):
            metadata.update(nested)
        for key in (
            str(source.sha256 or ""),
            str(source.filename or "").casefold(),
            str(source.safe_filename or "").casefold(),
            str(source.source_id or ""),
        ):
            if key:
                index[key] = dict(metadata)
    return index


def _metadata_for_record(record: Any, source_index: dict[str, dict[str, Any]]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key in (
        str(getattr(record, "sha256", "") or ""),
        str(getattr(record, "original_filename", "") or "").casefold(),
        str(getattr(record, "safe_filename", "") or "").casefold(),
        str(getattr(record, "id", "") or ""),
    ):
        if key and key in source_index:
            metadata.update(source_index[key])
            break
    metadata.update(
        {
            "tenant_id": str(getattr(record, "tenant_id", "") or metadata.get("tenant_id") or ""),
            "fascicolo_id": str(getattr(record, "fascicolo_id", "") or metadata.get("fascicolo_id") or ""),
            "document_id": str(getattr(record, "id", "") or metadata.get("document_id") or ""),
            "documento_id": str(metadata.get("documento_id") or getattr(record, "id", "") or ""),
            "filename": str(getattr(record, "original_filename", "") or metadata.get("filename") or ""),
            "safe_filename": str(getattr(record, "safe_filename", "") or metadata.get("safe_filename") or ""),
            "sha256": str(getattr(record, "sha256", "") or metadata.get("sha256") or ""),
        }
    )
    return metadata


def _actor_from_context(user_context: object) -> str:
    if isinstance(user_context, dict):
        return str(user_context.get("user_id") or user_context.get("username") or "Lex AI")
    return "Lex AI"


def _document_key(metadata: dict[str, Any]) -> str:
    for key in ("document_id", "documento_id", "source_id", "sha256", "filename"):
        value = str(metadata.get(key) or "").strip()
        if value:
            return f"{key}:{value}"
    return ""


def _feed_sentenza_vector_index(
    *,
    fascicoli_repository: Any,
    fascicolo_id: str,
    tenant_id: str,
    text: str,
    metadata: dict[str, Any],
    outcome: SentenzaAutomationOutcome,
) -> dict[str, Any]:
    try:
        from lex.providers.local_ai_service import get_local_ai_service
        from pct.rag_sql_document import index_original_source

        service = get_local_ai_service()
        fascicolo = fascicoli_repository.get(fascicolo_id)
        if not fascicolo:
            return {"ok": False, "status": "waiting_for_text", "error": "Fascicolo SQL assente"}
        indexed = index_original_source(fascicolo, build_document_ai_service().repository,
                                        service, tenant=tenant_id, metadata=metadata)
        if indexed.get("status") not in {"indexed", "skipped"}:
            return {"ok": False, "status": indexed.get("status"), "error": indexed.get("reason")}
        embedded = {}
        document_id = str(indexed.get("document_id") or "")
        if document_id:
            try:
                embedded = service.embed_all_pending_chunks(document_id=document_id, batch_size=100, max_batches=20)
            except Exception as exc:
                embedded = {"status": "error", "error": str(exc)}
        return {
            "ok": True,
            "schema_version": SENTENZA_VECTOR_SCHEMA_VERSION,
            "status": indexed.get("status"),
            "document_id": document_id,
            "chunk_count": indexed.get("chunk_count"),
            "embedding": embedded,
            "proof": indexed.get("proof"),
        }
    except Exception as exc:
        current_app.logger.exception("Indicizzazione vettoriale Lex AI non riuscita per sentenza")
        return {"ok": False, "status": "error", "error": str(exc)}


def _record_vector_index_result(
    *,
    fascicoli_repository: Any,
    fascicolo_id: str,
    document_key: str,
    vector_result: dict[str, Any],
) -> None:
    if not document_key:
        return
    fascicolo = fascicoli_repository.get(fascicolo_id)
    if not fascicolo:
        return
    payments = dict(getattr(fascicolo, "pagamenti", {}) or {})
    automation = dict(payments.get(AUTOMATION_KEY) or {})
    vector_indexes = automation.get("vector_indexes") if isinstance(automation.get("vector_indexes"), dict) else {}
    vector_indexes[document_key] = dict(vector_result or {})
    automation["vector_indexes"] = vector_indexes
    payments[AUTOMATION_KEY] = automation
    # Salvataggio mirato: dal ciclo delle letture l'archivio è caricato solo in parte e il salvataggio integrale è bloccato.
    aggiorna_pagamenti = getattr(fascicoli_repository, "aggiorna_pagamenti", None)
    if callable(aggiorna_pagamenti):
        aggiorna_pagamenti(fascicolo_id, payments)
    else:
        fascicoli_repository.aggiorna(fascicolo_id, pagamenti=payments)


def _existing_sentenza_vector_index(
    *,
    fascicoli_repository: Any,
    fascicolo_id: str,
    document_key: str,
) -> dict[str, Any]:
    if not document_key:
        return {}
    fascicolo = fascicoli_repository.get(fascicolo_id)
    if not fascicolo:
        return {}
    payments = getattr(fascicolo, "pagamenti", {}) or {}
    automation = payments.get(AUTOMATION_KEY) if isinstance(payments, dict) else {}
    if not isinstance(automation, dict):
        return {}
    vector_indexes = automation.get("vector_indexes")
    if not isinstance(vector_indexes, dict):
        return {}
    result = vector_indexes.get(document_key)
    return dict(result) if isinstance(result, dict) else {}


def _sentenza_vector_index_ok(
    *,
    fascicoli_repository: Any,
    fascicolo_id: str,
    document_key: str,
    metadata: dict[str, Any],
) -> bool:
    result = _existing_sentenza_vector_index(
        fascicoli_repository=fascicoli_repository,
        fascicolo_id=fascicolo_id,
        document_key=document_key,
    )
    if not (result.get("ok") and result.get("document_id")):
        return False
    if result.get("schema_version") != SENTENZA_VECTOR_SCHEMA_VERSION:
        return False
    proof = result.get("proof") or {}
    if (not proof.get("source_document_id") or proof.get("tenant_id") != metadata.get("tenant_id")
            or proof.get("content_sha256") != metadata.get("sha256")):
        return False
    fascicolo = fascicoli_repository.get(fascicolo_id)
    source = next((doc for doc in getattr(fascicolo, "documenti", [])
                   if str(doc.id) == proof["source_document_id"]), None)
    if (not source or (getattr(source, "hash_contenuto_sha256", "") or getattr(source, "hash_sha256", ""))
            != proof["content_sha256"]):
        return False
    record = build_document_ai_service().repository.get_document(
        proof["tenant_id"], fascicolo_id, proof.get("document_ai_id"))
    if (not record or record.status != "ready" or record.sha256 != proof["content_sha256"]
            or record.current_version_id != proof.get("version_id")):
        return False
    embedding = result.get("embedding") if isinstance(result.get("embedding"), dict) else {}
    if str(embedding.get("status") or "").lower() != "ready":
        return False
    from pct import embeddinggemma2
    if embeddinggemma2.configured() and embedding.get("embedding_model") != embeddinggemma2.MODEL:
        return False
    return int(embedding.get("pending_remaining") or 0) <= 0


__all__ = [
    "build_document_ai_service",
    "build_document_catalog_payload",
    "build_lex_indexing_summary_payload",
    "collect_document_ai_sources_for_fascicolo",
    "document_ai_tenant_id",
    "document_ai_user_context",
    "fascicoli_db_path",
    "assert_document_ai_fascicolo_current_tenant",
    "override_document_catalog_assignment",
    "resolve_document_catalog_assignment",
    "apply_sentenza_automation_for_document_text",
]


def _regime_fiscale_studio() -> str:
    """Regime fiscale dello studio per le proforma automatiche (pct.fatturazione_regime)."""
    try:
        from web.helpers import regime_fiscale_studio

        return regime_fiscale_studio()
    except Exception:
        return ""
