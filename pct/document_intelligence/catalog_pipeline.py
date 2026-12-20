"""Pipeline SQL della catalogazione dei documenti già presenti nel fascicolo."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any, Callable, Iterable

from .catalog_resolver import (
    ETICHETTA_MESSAGGIO_DEPOSITO,
    PROVA_BUSTA_PCT,
    REGISTRY_VERSION,
    RESOLVER_VERSION,
    PROFILE_SOURCES,
    infer_fascicolo_context_from_document_corpus,
    profile_source_rows,
    resolve_profile,
    resolve_document_catalog,
)
from .models import DocumentCatalogAssignment, new_id, utc_now
from .repository import DocumentAIRepository
from .sources import DocumentAISource
from .catalog_context import fascicolo_catalog_context


@dataclass(slots=True)
class CatalogPipelineResult:
    total_sources: int = 0
    queued: int = 0
    processed: int = 0
    proposed: int = 0
    review_required: int = 0
    skipped_current: int = 0
    waiting_for_index: int = 0
    errors: list[str] = field(default_factory=list)
    # Documenti la cui classificazione è fallita: il guasto resta loro, gli altri sono catalogati.
    failed_document_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_sources": self.total_sources,
            "queued": self.queued,
            "processed": self.processed,
            "proposed": self.proposed,
            "review_required": self.review_required,
            "skipped_current": self.skipped_current,
            "waiting_for_index": self.waiting_for_index,
            "errors": list(self.errors),
            "failed_document_ids": list(self.failed_document_ids),
        }


class FascicoloDocumentCatalogPipeline:
    """Processa solo la lista esplicita di documenti del fascicolo.

    Non esegue ricerche su disco, non scarica fonti e non può promuovere il
    mirror JSON a fonte dei risultati. L'estrazione viene prima da Document AI.
    """

    def __init__(self, repository: DocumentAIRepository, *, text_provider: Callable[[str], str] | None = None, client_name: str = "", client_id: str = "", client_tax_code: str = "", client_birth_date: str = "") -> None:
        self.repository = repository
        self.text_provider = text_provider
        self.client_name = client_name
        self.client_id = client_id
        self.client_tax_code = client_tax_code
        self.client_birth_date = client_birth_date

    def ensure_rule_inventory(self, tenant_id: str) -> str:
        rule_set_id = self.repository.ensure_catalog_rule_set(
            tenant_id=tenant_id,
            resolver_version=RESOLVER_VERSION,
            registry_version=REGISTRY_VERSION,
            description="Catalogazione documentale fascicolo: profili e fonti ufficiali versionate.",
        )
        existing = {
            (str(item.get("profile_id") or ""), str(item.get("source_id") or "")): item
            for item in self.repository.list_catalog_source_snapshots(tenant_id, rule_set_id)
        }
        for profile_id in PROFILE_SOURCES:
            for source in profile_source_rows(profile_id):
                source_id = str(source["id"])
                source_metadata = {
                    "source_type": source.get("source_type"),
                    "registry_version": REGISTRY_VERSION,
                }
                snapshot_sha256 = str(source.get("snapshot_sha256") or "") or None
                last_verified_at = str(source.get("last_verified_at") or "") or None
                current = existing.get((profile_id, source_id))
                if current and _source_snapshot_matches(
                    current,
                    official_url=str(source["official_url"]),
                    verification_status=str(source["verification_status"]),
                    snapshot_sha256=snapshot_sha256,
                    last_verified_at=last_verified_at,
                    source_metadata=source_metadata,
                ):
                    continue
                self.repository.upsert_catalog_source_snapshot(
                    tenant_id=tenant_id,
                    rule_set_id=rule_set_id,
                    profile_id=profile_id,
                    source_id=source_id,
                    official_url=str(source["official_url"]),
                    verification_status=str(source["verification_status"]),
                    snapshot_sha256=snapshot_sha256,
                    last_verified_at=last_verified_at,
                    source_metadata=source_metadata,
                )
        return rule_set_id

    def run(
        self,
        *,
        tenant_id: str,
        fascicolo: Any,
        sources: Iterable[DocumentAISource],
        actor: str,
        process: bool,
        retry: bool = False,
    ) -> CatalogPipelineResult:
        # La GET del catalogo deve restare una lettura SQL senza transazione di
        # scrittura: l'inventario delle regole e le code nascono solo dal
        # comando esplicito di elaborazione.
        if not process:
            return self._run(
                tenant_id=tenant_id,
                fascicolo=fascicolo,
                sources=sources,
                actor=actor,
                process=False,
                retry=retry,
            )
        with self.repository.catalog_write_batch():
            return self._run(
                tenant_id=tenant_id,
                fascicolo=fascicolo,
                sources=sources,
                actor=actor,
                process=True,
                retry=retry,
            )

    def _run(
        self,
        *,
        tenant_id: str,
        fascicolo: Any,
        sources: Iterable[DocumentAISource],
        actor: str,
        process: bool,
        retry: bool = False,
    ) -> CatalogPipelineResult:
        fid = str(getattr(fascicolo, "id", "") or "").strip()
        if not fid:
            raise ValueError("Fascicolo non disponibile per la catalogazione.")
        rule_set_id: str | None = None
        if process:
            rule_set_id = self.ensure_rule_inventory(tenant_id)
            logging.getLogger(__name__).info("Catalogo: inventario regole pronto")
        result = CatalogPipelineResult()
        document_sources = [source for source in sources if str(source.fascicolo_id or "") == fid]
        result.total_sources = len(document_sources)
        records = self.repository.list_documents(tenant_id, fid)
        records_by_sha: dict[str, Any] = {}
        for record in records:
            sha = str(getattr(record, "sha256", "") or "")
            if sha and str(getattr(record, "status", "") or "") == "ready":
                current_record = records_by_sha.get(sha)
                if current_record is None or str(getattr(record, "updated_at", "") or "") > str(getattr(current_record, "updated_at", "") or ""):
                    records_by_sha[sha] = record
        existing_assignments = {}
        for item in self.repository.list_catalog_assignments(tenant_id, fid):
            key = (str(item.document_id or ""), str(item.document_sha256 or ""))
            prior = existing_assignments.get(key)
            if prior is None or str(item.updated_at or "") > str(prior.updated_at or ""):
                existing_assignments[key] = item
        open_review_assignment_ids = {
            str(review.assignment_id or "")
            for review in self.repository.list_catalog_reviews(tenant_id, fid)
        }
        context = _fascicolo_context(fascicolo)
        if self.client_name:
            context["cliente"] = self.client_name
        logging.getLogger(__name__).info("Catalogo: contesto pronto, sorgenti=%s", len(document_sources))
        extracted_by_record_id: dict[str, str] = {}
        profile_id, _ = resolve_profile(context)
        if not profile_id:
            corpus: list[dict[str, str]] = []
            for source in document_sources:
                record = records_by_sha.get(str(source.sha256 or ""))
                if record is None:
                    continue
                record_id = str(getattr(record, "id", "") or "")
                if not record_id:
                    continue
                extracted = self.repository.get_extracted_text(
                    tenant_id,
                    fid,
                    record_id,
                    str(getattr(record, "current_version_id", "") or "") or None,
                )
                text = str(getattr(extracted, "text", "") or "")
                extracted_by_record_id[record_id] = text
                corpus.append({
                    "document_id": str(source.source_id or source.metadata.get("documento_id") or ""),
                    "filename": source.filename,
                    "text": text,
                })
            context = infer_fascicolo_context_from_document_corpus(context, corpus)
        for source in document_sources:
            document_id = str(source.source_id or source.metadata.get("documento_id") or "").strip()
            if not document_id:
                result.errors.append(f"{source.filename}: identificativo documento assente.")
                continue
            record = records_by_sha.get(str(source.sha256 or ""))
            if record is None:
                result.waiting_for_index += 1
                continue
            existing = existing_assignments.get((document_id, str(source.sha256 or "")))
            conferma_da_rivedere = None
            if existing and (str(existing.source_state or "") == "manual_override" or existing.status == "confirmed"):
                # La correzione dell'avvocato è prevalente anche dopo un
                # aggiornamento del resolver: il nuovo motore non può
                # sovrascrivere un esito umano già tracciato nel fascicolo.
                # Una proposta automatica confermata con regole superate si
                # rivede solo per proporre la correzione: decide l'avvocato.
                if not (process and _conferma_di_proposta_superata(existing)):
                    result.skipped_current += 1
                    continue
                conferma_da_rivedere = existing
            current_profile, _ = resolve_profile(context)
            context_matches = bool(existing) and (
                existing.profile_id == current_profile
                and (existing.document_version_id or "") == str(getattr(record, "current_version_id", "") or "")
                and (existing.legal_area or "") == str(context.get("area") or "")
                and (existing.legal_branch or "") == str(context.get("branca") or "")
                and (existing.legal_subfamily or "") == str(context.get("sottobranca") or "")
            )
            if existing and existing.resolver_version == RESOLVER_VERSION and context_matches and not retry:
                # Una revisione aperta è già la risposta governata per il
                # documento: non la rigeneriamo e non rieseguiamo estrazione
                # o resolver. Se l'avvocato l'ha chiusa mantenendo "da
                # verificare", la prossima esecuzione deve invece poter
                # riaprire un nuovo ciclo tracciabile.
                has_open_review = str(existing.id or "") in open_review_assignment_ids
                if existing.status != "review_required" or has_open_review:
                    result.skipped_current += 1
                    continue
            # La lettura del catalogo è un'operazione strettamente read-only:
            # non deve creare code che nessun worker consumerà, né far
            # apparire un aggiornamento inesistente. Il job SQL nasce solo dal
            # comando esplicito che richiede anche l'elaborazione.
            if not process:
                continue
            job = self.repository.queue_catalog_job(
                tenant_id=tenant_id,
                fascicolo_id=fid,
                document_id=document_id,
                document_ai_id=str(getattr(record, "id", "") or "") or None,
                document_version_id=str(getattr(record, "current_version_id", "") or "") or None,
                document_sha256=str(source.sha256 or getattr(record, "sha256", "") or ""),
                resolver_version=RESOLVER_VERSION,
                requested_by=actor,
                retry=retry,
            )
            result.queued += 1
            self._process_source(
                tenant_id=tenant_id,
                fascicolo_id=fid,
                source=source,
                record=record,
                context=context,
                actor=actor,
                rule_set_id=rule_set_id,
                job_id=str(job["id"]),
                result=result,
                extracted_text=extracted_by_record_id.get(str(getattr(record, "id", "") or "")),
                conferma_da_rivedere=conferma_da_rivedere,
                precedente=existing,
            )
        return result
    def _process_source(
        self,
        *,
        tenant_id: str,
        fascicolo_id: str,
        source: DocumentAISource,
        record: Any,
        context: dict[str, Any],
        actor: str,
        rule_set_id: str,
        job_id: str,
        result: CatalogPipelineResult,
        extracted_text: str | None = None,
        conferma_da_rivedere: Any = None,
        precedente: Any = None,
    ) -> None:
        self.repository.mark_catalog_job(tenant_id=tenant_id, job_id=job_id, status="processing")
        document_id = str(source.source_id or source.metadata.get("documento_id") or "").strip()
        try:
            if self.text_provider is not None:
                text = self.text_provider(document_id)
            elif extracted_text is None:
                extracted = self.repository.get_extracted_text(
                    tenant_id, fascicolo_id, str(getattr(record, "id", "") or ""), str(getattr(record, "current_version_id", "") or "") or None
                )
                text = str(getattr(extracted, "text", "") or "")
            else:
                text = extracted_text
            resolution = resolve_document_catalog(
                tenant_id=tenant_id,
                fascicolo_id=fascicolo_id,
                document_id=document_id,
                document_sha256=str(source.sha256 or getattr(record, "sha256", "") or ""),
                filename=source.filename,
                extracted_text=text,
                document_metadata={**dict(source.metadata or {}), "archive_reading": self.text_provider is not None},
                fascicolo_context=context,
            )
            from .catalog_identita_personale import documento_identita_personale
            identity = documento_identita_personale(text, cliente=self.client_name) or {}
            from .catalog_identita_personale import riscontro_identita
            check = riscontro_identita(text, codice_fiscale=self.client_tax_code, data_nascita=self.client_birth_date) \
                if identity.get("titolare") else {}
            # Identità congiunta: il nome da solo non collega; un codice fiscale diverso esclude il cliente.
            bound = check.get("esito") == "concorde"
            from hashlib import sha256
            from .catalog_identita_personale import normalizza
            identity_text_hash = sha256(normalizza(text).encode("utf-8")).hexdigest() if identity else ""
            now = utc_now()
            assignment = DocumentCatalogAssignment(
                id=new_id("catalog-assignment"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
                document_id=document_id, document_ai_id=str(getattr(record, "id", "") or "") or None,
                document_version_id=str(getattr(record, "current_version_id", "") or "") or None,
                document_sha256=str(source.sha256 or getattr(record, "sha256", "") or ""),
                profile_id=resolution.profile_id, legal_area=resolution.legal_area or None,
                legal_branch=resolution.legal_branch or None, legal_subfamily=resolution.legal_subfamily or None,
                jurisdiction=resolution.jurisdiction or None, rite=resolution.rite or None,
                proceeding_phase=resolution.proceeding_phase or None, document_nature=resolution.document_nature,
                document_label=resolution.document_label, document_section=resolution.document_section,
                deposit_role=resolution.deposit_role, deposit_candidate=resolution.deposit_candidate,
                status=resolution.status, confidence=resolution.confidence, source_state=resolution.source_state,
                resolver_version=RESOLVER_VERSION, rule_set_id=rule_set_id, reason=resolution.reason,
                metadata={
                    "automatic_classification": bool(self.text_provider is not None and resolution.status == "proposed" and resolution.confidence >= 95),
                    "identity_holder": identity.get("titolare", ""),
                    "identity_binding_verified": bool(identity.get("titolare") and (bound or source.metadata.get("identity_binding_verified"))),
                    "identity_client_id": self.client_id if identity.get("titolare") and check.get("esito") != "discordante" else "",
                    "identity_check": check,
                    "identity_type": identity.get("tipo_identita", ""),
                    "identity_content_sha256": identity_text_hash,
                    "reading_source": "archivio_letture" if self.text_provider else "document_ai_sql",
                    "filename": source.filename,
                    "source_type": source.source_type,
                    "source_display_sha256": str(source.metadata.get("source_display_sha256") or ""),
                    "document_ai_status": str(getattr(record, "status", "") or ""),
                    "legal_source_count": sum(item.evidence_type == "legal_source" for item in resolution.evidence),
                    "profile_inferred_from_content": bool(context.get("_profile_inference_reason")),
                    "profile_inference_documents": list(context.get("_profile_evidence_documents") or [])[:5],
                },
                created_by=actor, created_at=now, updated_by=actor, updated_at=now,
            )
            review = resolution.review
            if conferma_da_rivedere is not None:
                assignment = _rivedi_conferma(conferma_da_rivedere, assignment, actor=actor, now=now)
            elif precedente is not None:
                assignment, review = _rivedi_voce_lex(precedente, assignment, review, now=now)
            self.repository.save_catalog_assignment(
                assignment, candidates=resolution.candidates, evidence=resolution.evidence, review=review
            )
            self.repository.append_audit_event({
                "id": new_id("catalog-audit"), "tenant_id": tenant_id, "fascicolo_id": fascicolo_id,
                "document_id": document_id, "version_id": assignment.document_version_id, "user_id": actor,
                "event_type": "document_catalog.classified", "timestamp": now, "sha256": assignment.document_sha256,
                "filename": source.filename, "status": assignment.status,
                "payload": {"profile_id": assignment.profile_id, "confidence": assignment.confidence, "source_state": assignment.source_state},
            })
            self.repository.mark_catalog_job(
                tenant_id=tenant_id, job_id=job_id,
                status="review_required" if assignment.status == "review_required" else "completed",
            )
            result.processed += 1
            if assignment.status == "review_required":
                result.review_required += 1
            else:
                result.proposed += 1
        except Exception as exc:
            # Il guasto resta sul documento: gli altri si catalogano. La causa tecnica va nel log e nel job,
            # all'avvocato arriva il motivo in italiano (pct/document_intelligence/guasti.py).
            from .motivi_lettura import MOTIVI

            logging.getLogger(__name__).warning(
                "Catalogo: documento %s del fascicolo %s non classificato", document_id, fascicolo_id, exc_info=True)
            self.repository.mark_catalog_job(
                tenant_id=tenant_id, job_id=job_id, status="error", error_code="catalog_pipeline_error",
                error_message=f"{type(exc).__name__}: {exc}"[:500]
            )
            result.errors.append(f"{source.filename}: {MOTIVI['catalog_pipeline_error']}")
            result.failed_document_ids.append(document_id)


# Una conferma vale per la classificazione che l'avvocato ha visto. Se quella classificazione era una proposta
# automatica (non una correzione scritta a mano) e le regole sono cambiate, si ricontrolla il documento: quando il
# contenuto indica con sicurezza un'altra natura, la conferma torna proposta con la spiegazione; altrimenti resta.
# Revisione del 04/11/2026 non applicata ai documenti già confermati: contratti di lavoro confermati come «Decreto»,
# precedenti allegati come sentenze della causa (fascicolo Alessi, RG 2539/2025 Velletri, 06/11/2026).
_SOGLIA_CORREZIONE = 95


def _conferma_di_proposta_superata(existing: Any) -> bool:
    return (existing.status == "confirmed" and str(existing.source_state or "") != "manual_override"
            and str(existing.resolver_version or "") != RESOLVER_VERSION)


def _rivedi_conferma(existing: Any, nuova: DocumentCatalogAssignment, *, actor: str, now: str) -> DocumentCatalogAssignment:
    from dataclasses import replace as _sostituisci

    # Conta ciò che l'avvocato ha visto e confermato: l'etichetta del documento.
    stessa = str(nuova.document_label or "").strip().casefold() == str(existing.document_label or "").strip().casefold()
    if stessa or nuova.status != "proposed" or int(nuova.confidence or 0) < _SOGLIA_CORREZIONE:
        # Nulla da correggere: resta la conferma dell'avvocato, con la versione corrente per non ricontrollarla ancora.
        return _sostituisci(existing, resolver_version=RESOLVER_VERSION, updated_at=now)
    quando = str(existing.confirmed_at or existing.updated_at or "")[:10]
    data = f"{quando[8:10]}/{quando[5:7]}/{quando[:4]}" if len(quando) == 10 else "in precedenza"
    spiegazione = (f"Regole aggiornate: confermato il {data} come «{existing.document_label}»; ora il contenuto indica "
                   f"«{nuova.document_label}». Conferma la correzione o ripristina la classificazione precedente.")
    return _sostituisci(
        nuova, reason=f"{spiegazione} {nuova.reason}".strip(), updated_by=actor,
        metadata={**dict(nuova.metadata or {}), "conferma_precedente": {
            "document_label": existing.document_label, "document_nature": existing.document_nature,
            "document_section": existing.document_section, "confirmed_at": existing.confirmed_at,
            "confirmed_by": existing.updated_by, "resolver_version": existing.resolver_version,
        }},
    )


# La seconda lettura Lex (spenta dal 05/11/2026) assegnava la propria voce quando la regola era incerta
# (confidenza < 90, `catalog_lex.applica_esito`). Se le regole aggiornate leggono ora con certezza un'altra voce,
# nessuna delle due prevale da sola: l'assegnazione torna «da verificare» con entrambe le letture e decide
# l'avvocato. Revisione del 10/11/2026: 139 voci Lex rimaste nei dati anche contro una regola sicura.
_PREFISSO_VOCE_LEX = "Seconda lettura Lex"


def _voce_lex(assegnazione: Any) -> bool:
    return str(getattr(assegnazione, "reason", "") or "").startswith(_PREFISSO_VOCE_LEX)


def _rivedi_voce_lex(precedente: Any, nuova: DocumentCatalogAssignment, review: Any, *, now: str) -> tuple[DocumentCatalogAssignment, Any]:
    from dataclasses import replace as _sostituisci
    from .catalog_lex import CONFIDENZA_REGOLA_SICURA
    from .models import DocumentCatalogReview

    precedente_meta = dict(getattr(precedente, "metadata", {}) or {})
    storico = precedente_meta.get("voce_lex_precedente")
    if (
        (_voce_lex(precedente) or storico)
        and nuova.status == "proposed"
        and nuova.source_state == "verified_snapshot"
        and nuova.confidence == 99
        and nuova.document_label == ETICHETTA_MESSAGGIO_DEPOSITO
    ):
        # Il resolver assegna questa voce solo quando destinatario di giustizia,
        # oggetto del deposito e allegato Atto.enc concordano. Il vecchio
        # classificatore poteva leggere il testo dell'atto dentro la busta.
        storico = storico or {
            "document_label": getattr(precedente, "document_label", ""),
            "resolver_version": getattr(precedente, "resolver_version", ""),
            "reason": str(getattr(precedente, "reason", "") or "")[:300],
        }
        assegnazione = _sostituisci(nuova, metadata={**dict(nuova.metadata or {}), "voce_lex_precedente": storico})
        if not _voce_lex(precedente) and getattr(precedente, "status", "") != "review_required":
            return assegnazione, review
        return assegnazione, DocumentCatalogReview(
            id=new_id("catalog-review"), tenant_id=nuova.tenant_id,
            fascicolo_id=nuova.fascicolo_id, assignment_id="",
            state="resolved", reason_code="struttura_busta_verificata", reason=PROVA_BUSTA_PCT,
            resolved_by=nuova.updated_by or "catalog-pipeline", resolution_note=PROVA_BUSTA_PCT,
            created_at=now, resolved_at=now,
        )

    voce_lex = str(getattr(precedente, "document_label", "") or "").strip()
    if (not _voce_lex(precedente) or nuova.status != "proposed" or int(nuova.confidence or 0) < CONFIDENZA_REGOLA_SICURA
            or voce_lex.casefold() == str(nuova.document_label or "").strip().casefold()):
        return nuova, review
    spiegazione = (f"Da verificare: la seconda lettura Lex aveva proposto «{voce_lex}», le regole aggiornate leggono "
                   f"«{nuova.document_label}». Conferma la voce corretta.")
    assegnazione = _sostituisci(
        nuova, status="review_required", source_state="review_required", confidence=min(int(nuova.confidence or 0), 69),
        reason=f"{spiegazione} {nuova.reason}".strip(),
        metadata={**dict(nuova.metadata or {}), "automatic_classification": False, "voce_lex_precedente": {
            "document_label": voce_lex, "document_section": getattr(precedente, "document_section", ""),
            "resolver_version": getattr(precedente, "resolver_version", ""), "reason": str(getattr(precedente, "reason", "") or "")[:300],
        }},
    )
    revisione = DocumentCatalogReview(
        id=new_id("catalog-review"), tenant_id=nuova.tenant_id, fascicolo_id=nuova.fascicolo_id, assignment_id="",
        state="open", reason_code="lex_contraddetta_da_regola", reason=spiegazione, resolved_by=None,
        resolution_note=None, created_at=now, resolved_at=None,
    )
    return assegnazione, revisione


def _source_snapshot_matches(
    current: dict[str, Any],
    *,
    official_url: str,
    verification_status: str,
    snapshot_sha256: str | None,
    last_verified_at: str | None,
    source_metadata: dict[str, Any],
) -> bool:
    import json

    return (
        str(current.get("official_url") or "") == official_url
        and str(current.get("verification_status") or "") == verification_status
        and (current.get("snapshot_sha256") or None) == (snapshot_sha256 or None)
        and (current.get("last_verified_at") or None) == (last_verified_at or None)
        and str(current.get("source_metadata_json") or "") == json.dumps(source_metadata, ensure_ascii=False)
    )


def _fascicolo_context(fascicolo: Any) -> dict[str, Any]:
    return fascicolo_catalog_context(fascicolo)


__all__ = ["CatalogPipelineResult", "FascicoloDocumentCatalogPipeline"]
