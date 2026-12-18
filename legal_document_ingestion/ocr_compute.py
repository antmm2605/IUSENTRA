"""Calcolo OCR forense isolato: le evidenze restano temporanee fino alla pubblicazione."""
from pathlib import Path
from types import SimpleNamespace

from pct.document_intelligence.publication import extraction_complete, system_failure
from pct.registro_letture.controller_modello import PrenotazionePersa

from .evidence_hash import utc_now


def complete(run):
    text = str(run.get("corrected_text") or run.get("raw_text") or "").strip()
    if not isinstance(run.get("warnings", []), (list, tuple)) or not isinstance(run.get("errors", []), (list, tuple)):
        return False
    return bool(text and not run.get("errors") and extraction_complete(
        SimpleNamespace(text=text, warnings=run.get("warnings") or [])))


def _legal_overlay(config, evidence, root, started):
    from .file_intake import _read_legal_ocr_text
    tokens = []
    for token in evidence.get("token_index") or []:
        bbox = token.get("bbox") or []
        box = ({"x": bbox[0], "y": bbox[1], "w": bbox[2], "h": bbox[3]}
               if isinstance(bbox, (list, tuple)) and len(bbox) >= 4
               else bbox if isinstance(bbox, dict) else {})
        confidence = float(token.get("confidence") or 0)
        tokens.append(dict(page_number=int(token.get("page") or token.get("page_number") or 1),
                           token_text=str(token.get("token") or token.get("token_text") or ""),
                           confidence=confidence, bbox=box,
                           warning="parola_da_verificare" if confidence < config.token_review_threshold else ""))
    selected = [attempt for attempt in (evidence.get("qc") or {}).get("engine_attempts", [])
                if attempt.get("engine") == evidence.get("selected_engine")]
    attempt = selected[-1] if selected else {}
    warnings = [str(value) for value in attempt.get("warnings") or []]
    warnings += [str(value) for value in (evidence.get("qc") or {}).get("hil_reasons") or []]
    run = dict(engine=evidence.get("selected_engine") or "iusentra-legal-ocr",
               engine_version=str((evidence.get("engine_version") or {}).get("selected") or "2026.05.24"),
               language=config.language, started_at=started,
               completed_at=(evidence.get("audit") or {}).get("finish_ts") or utc_now(),
               page_count=len(evidence.get("pages") or []),
               confidence_document=float((evidence.get("metrics") or {}).get("avg_confidence") or 0),
               raw_text=_read_legal_ocr_text(root, evidence.get("raw_text_path")),
               corrected_text=_read_legal_ocr_text(root, evidence.get("ocr_text_path")),
               warnings=warnings, errors=[str(value) for value in attempt.get("errors") or []])
    return run, tokens


def compute(service, document, data, staging_root):
    """Riusa i motori nativi; nessun repository applicativo viene scritto."""
    from .file_intake import (
        _base_confidence, _build_tokens, _correct_ocr_text, _decode_bytes,
        _document_confidence, _extract_image_text, _extract_native_document_text,
        _legal_ocr_supported,
    )
    config = service.config
    mime = str(document.get("mime_type") or "")
    extension = str(document.get("extension") or "").lstrip(".")
    started, evidence, fallback = utc_now(), None, ""
    if config.enable_forensic_ocr and _legal_ocr_supported(mime, extension):
        try:
            from legal_ocr import LegalOcrConfig, LegalOcrEvidenceStore, LegalOcrPipeline
            store = LegalOcrEvidenceStore(Path(staging_root) / "legal_ocr", document["tenant_id"])
            pipeline = LegalOcrPipeline(LegalOcrConfig(
                tenant_id=document["tenant_id"], primary_engine=config.legal_ocr_primary_engine,
                fallback_engine=config.legal_ocr_fallback_engine, language=config.language,
                local_first_only=config.legal_ocr_local_first_only), store)
            evidences = pipeline.run_bytes(
                data, filename=str(document.get("original_filename") or "documento"),
                tenant_id=document["tenant_id"], fascicolo_id=str(document.get("fascicolo_id") or ""),
                document_id=document["id"], source_type=str(document.get("source_type") or "documento"))
            if evidences:
                if len(evidences) != 1:
                    raise ValueError("L'OCR di un archivio deve essere richiesto sui singoli documenti.")
                evidence = evidences[0]
                run, tokens = _legal_overlay(config, evidence, staging_root, started)
                return dict(run=run, tokens=tokens, evidence=evidence, fallback=fallback)
        except PrenotazionePersa:
            raise
        except Exception as exc:
            if system_failure(exc):
                raise
            # Il fallback resta quello preesistente; nessuna evidenza parziale
            # calcolata in staging viene resa consultabile.
            fallback = type(exc).__name__
    raw, warnings, errors, engine, pages = "", [], [], "iusentra-forensic-ocr", 1
    try:
        if mime == "application/xml" or extension == "xml":
            raw, engine = _decode_bytes(data), "xml-parser"
        elif mime in {"text/plain", "text/csv", "application/json", "message/rfc822"} or extension in {"txt", "csv", "json", "eml"}:
            raw, engine = _decode_bytes(data), "native-text"
        elif extension in {"pdf", "docx", "doc", "p7m"} or mime in {
                "application/pdf", "application/msword",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}:
            raw, pages, engine, warnings, errors = _extract_native_document_text(
                data, str(document.get("original_filename") or ""), extension)
        elif mime.startswith("image/"):
            raw, engine, warnings, errors = _extract_image_text(
                data, str(document.get("original_filename") or ""), config.language)
        elif mime == "application/zip":
            warnings.append("Archivio ZIP: la lettura si svolge sui file interni validati.")
        else:
            warnings.append("Formato non leggibile dal motore OCR forense.")
    except Exception as exc:
        errors.append(type(exc).__name__)
    corrected = _correct_ocr_text(raw)
    tokens = _build_tokens(corrected, config.token_review_threshold,
                           base_confidence=_base_confidence(engine, corrected, errors))
    run = dict(engine=engine, engine_version="2026.05.21", language=config.language,
               started_at=started, completed_at=utc_now(), page_count=pages if corrected.strip() else 0,
               confidence_document=_document_confidence(tokens, corrected, errors),
               raw_text=raw, corrected_text=corrected, warnings=warnings, errors=errors)
    return dict(run=run, tokens=tokens, evidence=None, fallback=fallback)
