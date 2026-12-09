"""Consultazione DocumentAI sul proprietario SQL, senza factory scrivibili."""
from __future__ import annotations

import logging
import json
from dataclasses import replace
from pathlib import Path

from pct.document_intelligence import DocumentAIRepository, DocumentAIService
from pct.fascicoli import GestioneFascicoli
from web.services.studio_readonly import request_studio_reader

_READS = frozenset({
    "list_documents", "get_document", "list_versions", "get_version",
    "get_extracted_text", "search_extracted_text", "current_ready_texts",
    "audit_summary", "latest_processing_error", "list_catalog_assignments",
    "get_catalog_assignment", "list_catalog_evidence", "list_catalog_reviews",
    "list_catalog_candidates", "list_reader_source_assignments", "catalog_summary",
    "catalog_status_by_document", "catalog_assignment_ids_with_evidence",
    "list_catalog_source_snapshots", "list_catalog_decision_events", "list_contributo_labels",
})


def _current_hashes(backend, tenant, fascicolo):
    from pct.registro_letture.inventario import oggetti_da_fascicolo
    from web.services.document_intelligence_runtime import document_ai_tenant_id
    from web.services.registro_letture_runtime import cifratura_attiva, registro_corrente, tenant_corrente

    if str(tenant) != document_ai_tenant_id():
        raise PermissionError("Studio della consultazione documentale non corrente.")
    rows = backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id=?", (str(fascicolo),))
    if not rows:
        return set()
    case = GestioneFascicoli._row_to_fascicolo(dict(rows[0]))
    objects = oggetti_da_fascicolo(case, cifratura_attiva=cifratura_attiva())
    try:
        registry = registro_corrente(sola_lettura=True)
    except FileNotFoundError:
        known = {}
    else:
        known = {item.oggetto_id: item for item in registry.oggetti(tenant_corrente(), str(fascicolo))
                 if item.tipo == "documento"}
    hashes = set()
    for item in objects:
        digest = item.sha256
        previous = known.get(item.oggetto_id)
        if (not digest and item.sha256_archivio and previous
                and item.sha256_archivio == previous.sha256_archivio):
            digest = previous.sha256
        if digest:
            hashes.add(digest)
    return hashes


def _complete_text_keys(repository, tenant, fascicolo):
    rows = repository._conn().execute(
        "SELECT document_id,version_id,LENGTH(text) AS text_length,"
        "SUBSTR(text,1,20) AS text_start,warnings_json,extraction_engine FROM fascicolo_documenti_ai_testi "
        "WHERE tenant_id=? AND fascicolo_id=?", (tenant, fascicolo)).fetchall()
    keys = set()
    for row in rows:
        raw = row["warnings_json"]
        warnings = raw if isinstance(raw, list) else json.loads(raw or "[]")
        flags = " ".join(str(value) for value in warnings).casefold()
        if (int(row["text_length"] or 0) > 0 and row["extraction_engine"] != "email.message"
                and not (row["extraction_engine"] == "bin.binary-best-effort" and str(row["text_start"] or "").startswith("MIME-Version:"))
                and not str(row["text_start"] or "").lstrip().startswith("PCTENC")
                and not any(term in flags for term in ("truncat", "troncat", "partial", "parzial", "incomplet"))):
            keys.add((row["document_id"], row["version_id"]))
    return keys


def _current_read(repository, backend, name, args, kwargs):
    tenant = args[0] if args else kwargs.get("tenant_id")
    fascicolo = args[1] if len(args) > 1 else kwargs.get("fascicolo_id")
    hashes = _current_hashes(backend, tenant, fascicolo)
    if name == "list_documents":
        complete = _complete_text_keys(repository, tenant, fascicolo)
        return [replace(item, status="error") if item.status == "ready" and (item.id, item.current_version_id) not in complete else item
                for item in repository.list_documents(*args, **kwargs) if item.sha256 in hashes]
    if name == "current_ready_texts":
        allowed = {(item.id, item.current_version_id)
                   for item in repository.list_documents(tenant, fascicolo) if item.sha256 in hashes}
        allowed.intersection_update(_complete_text_keys(repository, tenant, fascicolo))
        return {key: text for key, text in repository.current_ready_texts(*args, **kwargs).items()
                if key in allowed}
    document_id = args[2] if len(args) > 2 else kwargs.get("document_id")
    record = repository.get_document(tenant, fascicolo, document_id)
    if not record or record.sha256 not in hashes:
        return [] if name == "search_extracted_text" else None
    if name == "get_extracted_text":
        version = args[3] if len(args) > 3 else kwargs.get("version_id")
        if record.status != "ready" or (version and version != record.current_version_id):
            return None
    result = getattr(repository, name)(*args, **kwargs)
    if name == "get_extracted_text" and result is not None:
        from pct.document_intelligence.publication import extraction_complete
        return result if extraction_complete(result) else None
    return result


class FascicoliConsultivi:
    def __init__(self, anchor):
        self.anchor = anchor

    def get(self, fascicolo_id):
        with request_studio_reader(self.anchor) as backend:
            rows = backend.fetchall_readonly("SELECT * FROM fascicoli WHERE id=?", (str(fascicolo_id),))
        return GestioneFascicoli._row_to_fascicolo(dict(rows[0])) if rows else None


class DocumentAIConsultivo:
    """Ogni metodo termina e chiude la propria connessione realmente readonly."""
    read_only = True

    def __init__(self, anchor):
        self.anchor = anchor
        self.storage_root = Path(anchor).resolve().parent / "documenti_ai"

    @property
    def backend_kind(self):
        with request_studio_reader(self.anchor) as backend:
            repository = DocumentAIRepository.from_fascicoli_db(
                self.anchor, structured_db=backend, initialize_schema=False)
            return repository.backend_kind

    def __getattr__(self, name):
        if name not in _READS:
            raise AttributeError(name)

        def read(*args, **kwargs):
            with request_studio_reader(self.anchor) as backend:
                repository = DocumentAIRepository.from_fascicoli_db(
                    self.anchor, structured_db=backend, initialize_schema=False)
                if name in {"list_documents", "get_document", "get_extracted_text",
                            "search_extracted_text", "current_ready_texts"}:
                    return _current_read(repository, backend, name, args, kwargs)
                return getattr(repository, name)(*args, **kwargs)
        return read

    def append_audit_event(self, event):
        # Il service mantiene il suo evento consultativo; non si apre un writer
        # laterale per aggirare la connessione SQL readonly.
        if event.get("event_type") not in {"document_ai.read", "document_ai.search"}:
            raise PermissionError("La consultazione DocumentAI non salva elaborazioni.")
        logging.getLogger(__name__).info("DocumentAI consultazione: %s", event["event_type"])

    def close(self):
        pass  # nessuna connessione è conservata tra le chiamate


def build_readonly_service(anchor, *, max_size_bytes):
    return DocumentAIService(
        DocumentAIConsultivo(anchor), FascicoliConsultivi(anchor),
        max_size_bytes=max_size_bytes)


def collect_readonly_sources(service, tenant_id, fascicolo_id):
    from pct.document_intelligence.security import DocumentAINotFound
    from pct.document_intelligence.sources import collect_fascicolo_document_sources
    from web.services.document_crypto import decrypt_doc
    from web.services.registro_letture_runtime import impronte_contenuto
    from web.services.tenant_paths import tenant_data_path

    case = service.fascicoli_repository.get(str(fascicolo_id))
    if case is None:
        raise DocumentAINotFound("Documento o fascicolo non trovato")
    fingerprints = impronte_contenuto(str(fascicolo_id), sola_lettura=True)
    if fingerprints is not None:
        fingerprints.precarica(case.documenti)
    return collect_fascicolo_document_sources(
        tenant_id=tenant_id, fascicolo_id=str(fascicolo_id), fascicolo=case,
        documents_root=tenant_data_path("FASCICOLI_DOCS", require_tenant=True),
        decrypt=decrypt_doc, impronte=fingerprints, allow_content_read=False)
