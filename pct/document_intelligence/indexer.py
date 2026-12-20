"""Indicizzazione automatica interna dei documenti del fascicolo per Lex."""

from __future__ import annotations

import os
import time
from collections import Counter
from contextlib import nullcontext

from pct.registro_letture.controller_modello import PrenotazionePersa
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .busta_cifrata import causa_busta_cifrata, e_busta_cifrata, nota_non_applicabile, separa_non_applicabili
from .models import LexIndexingSummary
from .security import DocumentAIValidationError
from .index_retry import index_source
from .motivi_lettura import motivo_per_avvocato
from .index_outcomes import source_error, source_error_key, source_identity
from .sources import DocumentAISource

_READY = "ready"
_ERROR = "error"
_INDEXING = "indexing"
_QUEUED = "queued"
_STALE = "stale"
_ARCHIVED = "archived"
_NOT_APPLICABLE = "not_applicable"
_STATE_PRIORITY = {
    "not_indexed": 0,
    _ERROR: 1,
    _ARCHIVED: 2,
    _INDEXING: 3,
    _QUEUED: 4,
    _STALE: 4,
    _READY: 5,
}


@dataclass(slots=True)
class DocumentAIIndexingResult:
    summary: LexIndexingSummary
    indexed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    rinviato: bool = False
    # Le sorgenti davvero rilette in questo giro: il catalogo mirato lavora solo su queste.
    indexed_source_ids: list[str] = field(default_factory=list)


class DocumentAIIndexer:
    def __init__(self, service: Any) -> None:
        self.service = service

    def summarize(
        self,
        *,
        tenant_id: str,
        fascicolo_id: str,
        sources: list[DocumentAISource],
        user_context: object,
    ) -> LexIndexingSummary:
        records = self.service.list_fascicolo_documents(tenant_id, fascicolo_id, user_context)
        return build_lex_indexing_summary(sources=sources, records=records)

    def process(
        self,
        *,
        tenant_id: str,
        fascicolo_id: str,
        sources: list[DocumentAISource],
        user_context: object,
        retry_errors: bool = False,
        fine_turno: float | None = None,
    ) -> DocumentAIIndexingResult:
        factory = getattr(self.service, "_reading_controller_factory", None)
        controller = factory(tenant_id, fascicolo_id, sources) if factory else None
        records = self.service.list_fascicolo_documents(tenant_id, fascicolo_id, user_context)
        indexed = 0
        skipped = 0
        errors: list[str] = []
        source_errors: list[dict[str, Any]] = []
        attempted_hashes: set[str] = set()
        failed_hashes: dict[str, dict[str, Any]] = {}
        rinviato = False
        indexed_ids: list[str] = []
        for source in sources:
            if fine_turno is not None and time.monotonic() >= fine_turno:
                rinviato = True
                break
            scope = (controller.source(self.service, source, records, user_context)
                     if controller is not None else nullcontext(True))
            with scope as allowed:
                if not allowed:
                    skipped += 1
                    continue
                if source.tenant_id != tenant_id or source.fascicolo_id != fascicolo_id:
                    failure = source_error(source, DocumentAIValidationError("La sorgente non appartiene al fascicolo richiesto."))
                    source_errors.append(failure)
                    errors.append(f"{source.filename}: {failure['message']}")
                    continue
                if source.sha256 and source.sha256 in attempted_hashes:
                    if source.sha256 in failed_hashes:
                        failure = dict(failed_hashes[source.sha256])
                        failure.update(source_identity(source))
                        failure.update(document_id=str(source.metadata.get("documento_id") or source.source_id), filename=source.filename)
                        source_errors.append(failure)
                    skipped += 1
                    continue
                state = _state_for_source(source, records)
                if state == _READY and _ready_source_has_extracted_text(
                    self.service,
                    tenant_id=tenant_id,
                    fascicolo_id=fascicolo_id,
                    source=source,
                    records=records,
                ):
                    skipped += 1
                    continue
                if state == _INDEXING or state == _ARCHIVED:
                    skipped += 1
                    continue
                if state == _ERROR and not (retry_errors and controller is None) and not source.metadata.get("_controller_retry"):
                    matching = [record for record in records
                                if record.tenant_id == tenant_id and record.fascicolo_id == fascicolo_id
                                and record.sha256 == source.sha256 and record.status == _ERROR]
                    failure = None
                    if matching:
                        record = max(matching, key=lambda item: (item.updated_at, item.id))
                        outcome = self.service.repository.latest_processing_error(tenant_id, fascicolo_id, record.id, record.current_version_id)
                        failure = {**source_identity(source), **outcome,
                                   "document_id": str(source.metadata.get("documento_id") or source.source_id),
                                   "filename": source.filename}
                    busta = failure is not None and causa_busta_cifrata(failure.get("error_code"), failure.get("message"))
                    if failure is not None and not busta:
                        failure["message"] = motivo_per_avvocato(failure.get("error_code"), failure.get("message"))
                    if not (busta and not e_busta_cifrata(source.filename) and source.supported):
                        # Un messaggio fallito storicamente solo per Atto.enc si rilegge con le regole
                        # correnti (la busta ora si annota): una volta, poi l'esito è pronto o un errore vero.
                        if failure is not None:
                            source_errors.append(failure)
                            if not busta:
                                errors.append(f"{source.filename}: {failure['message']}")
                        skipped += 1
                        continue
                if not source.supported:
                    errors.append(f"{source.filename}: formato non supportato per indicizzazione Lex.")
                    skipped += 1
                    continue
                try:
                    if source.tenant_id != tenant_id or source.fascicolo_id != fascicolo_id:
                        raise DocumentAIValidationError("La sorgente non appartiene al fascicolo richiesto.")
                    attempted_hashes.add(source.sha256)
                    record = index_source(self.service, source, records, user_context)
                    if record is not None:
                        records[:] = [item for item in records if item.id != record.id] + [record]
                    if record is None or record.status != _READY:
                        raise _LetturaNonPronta(self._causa_registrata(tenant_id, fascicolo_id, record))
                    indexed += 1
                    indexed_ids.append(str(source.source_id or source.metadata.get("documento_id") or ""))
                except PrenotazionePersa:
                    raise
                except Exception as exc:
                    if controller is not None:
                        from .publication import system_failure
                        if system_failure(exc):
                            raise
                    failure = (_esito_non_pronto(source, exc) if isinstance(exc, _LetturaNonPronta)
                               else source_error(source, exc))
                    if not isinstance(exc, _LetturaNonPronta):
                        import logging
                        logging.getLogger(__name__).warning(
                            "Document AI: fonte %s del fascicolo %s non letta (%s)", source.source_id, fascicolo_id,
                            failure["error_code"], exc_info=True)
                    # Il controller registra nella ricevuta la causa vera di questa fonte, non un codice generico.
                    source.metadata["_index_failure"] = {
                        "error_code": failure["error_code"], "message": failure["message"],
                        "causa": f"{type(exc).__name__}: {exc}"[:300]}
                    if e_busta_cifrata(source.filename):
                        failure = nota_non_applicabile(failure)
                    source_errors.append(failure)
                    if source.sha256:
                        failed_hashes[source.sha256] = failure
                    if not causa_busta_cifrata(failure.get("error_code"), failure.get("message")):
                        errors.append(f"{source.filename}: {failure['message']}")
        refreshed = self.service.list_fascicolo_documents(tenant_id, fascicolo_id, user_context)
        summary = build_lex_indexing_summary(sources=sources, records=refreshed, extra_warnings=errors, source_errors=source_errors)
        return DocumentAIIndexingResult(summary=summary, indexed=indexed, skipped=skipped, errors=errors, rinviato=rinviato,
                                        indexed_source_ids=indexed_ids)

    def _causa_registrata(self, tenant_id: str, fascicolo_id: str, record: Any) -> dict[str, str]:
        """Codice e messaggio dell'estrattore per il record non pronto; mai un'eccezione in più."""
        if record is None:
            return {}
        try:
            return dict(self.service.repository.latest_processing_error(
                tenant_id, fascicolo_id, record.id, record.current_version_id) or {})
        except Exception:
            return {}


class _LetturaNonPronta(DocumentAIValidationError):
    """L'estrazione si è conclusa senza un indice pronto: porta la causa registrata dall'estrattore."""

    def __init__(self, causa: dict[str, str]) -> None:
        super().__init__("Lettura non completata: il documento non ha un indice pronto.")
        self.causa = dict(causa or {})


def _esito_non_pronto(source: DocumentAISource, exc: _LetturaNonPronta) -> dict[str, Any]:
    codice = str(exc.causa.get("error_code") or "source_processing_failed")
    return {**source_identity(source), "document_id": str(source.metadata.get("documento_id") or source.source_id),
            "filename": source.filename, "error_code": codice,
            "message": motivo_per_avvocato(codice, exc.causa.get("message"))}


def _ready_source_has_extracted_text(
    service: Any,
    *,
    tenant_id: str,
    fascicolo_id: str,
    source: DocumentAISource,
    records: list[Any],
) -> bool:
    """Un record ready senza testo e' corrotto/incompleto e va rigenerato una volta."""

    source_names = {source.filename.casefold(), source.safe_filename.casefold()}
    matching = [
        record for record in records
        if str(getattr(record, "status", "") or "") == _READY
        and record.tenant_id == tenant_id and record.fascicolo_id == fascicolo_id
        and source.sha256 and str(getattr(record, "sha256", "") or "") == source.sha256
    ]
    if not matching:
        return False
    repository = getattr(service, "repository", None)
    getter = getattr(repository, "get_extracted_text", None)
    if not callable(getter):
        return True
    for record in matching:
        version_id = str(getattr(record, "current_version_id", "") or "")
        if not version_id:
            continue
        extracted = getter(
            tenant_id, fascicolo_id, str(getattr(record, "id", "") or ""), version_id)
        if extracted is not None and str(getattr(extracted, "text", "") or "").strip():
            from .pdf_quality import has_only_signature_text
            engine = str(getattr(extracted, "extraction_engine", "") or "")
            warnings = " ".join(str(item) for item in getattr(extracted, "warnings", [])).casefold()
            if any(term in warnings for term in ("truncat", "troncat", "partial", "parzial", "incomplet")):
                continue
            if str(extracted.text).lstrip().startswith("PCTENC"):
                # Testo letto dal file ancora cifrato: il documento va riletto decifrato.
                continue
            if engine == "email.message" or (engine == "bin.binary-best-effort" and str(extracted.text).startswith("MIME-Version:")):
                # Corregge una sola volta i vecchi indici che includevano
                # base64 o byte cifrati come se fossero testo dell'atto.
                continue
            pages = list(getattr(extracted, "pages", []) or [])
            texts = [str(getattr(page, "text", "") or "") for page in pages] or [extracted.text]
            if not any(has_only_signature_text(text) for text in texts):
                return True
    return False


def build_lex_indexing_summary(
    *,
    sources: list[DocumentAISource],
    records: list[Any],
    extra_warnings: list[str] | None = None,
    source_errors: list[dict[str, Any]] | None = None,
) -> LexIndexingSummary:
    source_errors = list(source_errors or []) + [
        {**source_identity(source), "document_id": str(source.metadata.get("documento_id") or source.source_id),
         "filename": source.filename, "error_code": source.metadata["_controller_error"],
         "message": "Lettura non completata: recupero mirato o verifica della fonte necessario."}
        for source in sources if source.metadata.get("_controller_error")]
    source_keys = {source_error_key(source_identity(source)) for source in sources if _state_for_source(source, records) != _READY}
    failures, notes = separa_non_applicabili(
        dict(item) for item in list(source_errors or []) if source_error_key(item) in source_keys)
    noted = {source_error_key(item) for item in notes}
    for source in sources:
        # Busta Atto.enc in errore senza esito registrato (riepilogo senza elaborazione).
        key = source_error_key(source_identity(source))
        if key not in noted and e_busta_cifrata(source.filename) and _state_for_source(source, records) == _ERROR:
            notes.append(nota_non_applicabile({**source_identity(source), "filename": source.filename,
                                               "document_id": str(source.metadata.get("documento_id") or source.source_id)}))
            noted.add(key)
    failed_keys = {source_error_key(item) for item in failures} - noted
    failures = [item for item in failures if source_error_key(item) not in noted]
    states = [
        _NOT_APPLICABLE if source_error_key(source_identity(source)) in noted
        else _ERROR if source_error_key(source_identity(source)) in failed_keys and _state_for_source(source, records) != _READY
        else _state_for_source(source, records)
        for source in sources
    ]
    counts = Counter(states)
    total = len(sources)
    last_indexed_at = _last_ready_update(records)
    status = _overall_status(total=total, counts=counts)
    warnings = _indexing_warnings(
        [source for source in sources if source_error_key(source_identity(source)) not in noted], records,
        extra_warnings=[item for item in list(extra_warnings or []) if not causa_busta_cifrata("", item)])
    return LexIndexingSummary(
        total_documents=total,
        ready=int(counts[_READY]),
        queued=int(counts[_QUEUED]),
        indexing=int(counts[_INDEXING]),
        errors=int(counts[_ERROR]),
        stale=int(counts[_STALE]),
        not_indexed=int(counts["not_indexed"]),
        archived=int(counts[_ARCHIVED]),
        last_indexed_at=last_indexed_at,
        status=status,
        warnings=warnings,
        source_errors=failures,
        not_applicable=int(counts[_NOT_APPLICABLE]),
        source_notes=notes,
    )


def _state_for_source(source: DocumentAISource, records: list[Any]) -> str:
    controlled = source.metadata.get("_controller_state")
    if controlled in {_ERROR, _INDEXING}:
        return controlled
    records = [record for record in records if record.tenant_id == source.tenant_id and record.fascicolo_id == source.fascicolo_id]
    if not source.supported:
        return _ERROR
    if not source.sha256:
        return "not_indexed"
    same_hash = [record for record in records if str(getattr(record, "sha256", "") or "") == source.sha256]
    if same_hash:
        states = [_state_from_record(record) for record in same_hash]
        return max(states, key=lambda state: _STATE_PRIORITY.get(state, 0))
    source_names = {source.filename.casefold(), source.safe_filename.casefold()}
    for record in records:
        names = {
            str(getattr(record, "original_filename", "") or "").casefold(),
            str(getattr(record, "safe_filename", "") or "").casefold(),
        }
        if source_names & names:
            return _STALE
    return _QUEUED


def _state_from_record(record: Any) -> str:
    status = str(getattr(record, "status", "") or "").strip()
    if status == "ready":
        return _READY
    if status == "processing":
        if _processing_record_is_stale(record):
            return _STALE
        return _INDEXING
    if status == "uploaded":
        return _QUEUED
    if status == "archived":
        return _ARCHIVED
    if status == "error":
        return _ERROR
    return "not_indexed"


def _processing_record_is_stale(record: Any) -> bool:
    updated = _parse_datetime(getattr(record, "updated_at", "") or getattr(record, "created_at", ""))
    if updated is None:
        return False
    now = datetime.now(timezone.utc)
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    minutes = _stale_processing_minutes()
    return (now - updated).total_seconds() >= minutes * 60


def _parse_datetime(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    raw = raw.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _stale_processing_minutes() -> int:
    try:
        value = int(str(os.environ.get("IUSENTRA_DOCUMENT_AI_INDEXING_STALE_MINUTES", "30")).strip())
    except (TypeError, ValueError):
        return 30
    return max(5, min(1440, value))


def _last_ready_update(records: list[Any]) -> str | None:
    values = [
        str(getattr(record, "updated_at", "") or getattr(record, "created_at", "") or "")
        for record in records
        if str(getattr(record, "status", "") or "") == "ready"
    ]
    values = [value for value in values if value]
    return max(values) if values else None


def _overall_status(*, total: int, counts: Counter[str]) -> str:
    if total <= 0:
        return "ready"
    if counts[_ERROR] and not counts[_READY]:
        return "error"
    if counts[_ERROR]:
        return "partial"
    if counts[_STALE]:
        return "stale"
    if counts[_INDEXING] or counts[_QUEUED] or counts["not_indexed"]:
        return "working"
    if counts[_READY] + counts[_NOT_APPLICABLE] == total:
        return "ready"
    return "partial"


def _indexing_warnings(
    sources: list[DocumentAISource],
    records: list[Any],
    *,
    extra_warnings: list[str] | None = None,
) -> list[str]:
    warnings: list[str] = list(extra_warnings or [])
    for source in sources:
        state = _state_for_source(source, records)
        if state == _ERROR and not source.supported:
            warnings.append(f"{source.filename}: formato non supportato per indicizzazione Lex.")
        elif state == _ERROR:
            warnings.append(f"{source.filename}: indicizzazione non completata; riprova o verifica il documento.")
        elif state == _STALE:
            warnings.append(f"{source.filename}: documento cambiato dopo l'ultimo indice; aggiorna l'indice.")
        elif state == "not_indexed":
            warnings.append(f"{source.filename}: documento non ancora indicizzabile per Lex.")
    return _unique_warnings(warnings)


def _unique_warnings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        clean = str(value or "").strip()
        key = clean.casefold()
        if not clean or key in seen:
            continue
        seen.add(key)
        out.append(clean)
    return out[:12]


__all__ = ["DocumentAIIndexer", "DocumentAIIndexingResult", "build_lex_indexing_summary"]
