"""Riprende la consegna di un audit salvato: nessun OCR o ricostruzione dal documento."""
from __future__ import annotations

from pct.sentenza_economic_publication import atomic_publication, publication_key, revision

KIND = "sentenza_economic_analyzed"


def audit_from_saved(data):
    """Ricostruzione del DTO persistito, non una nuova analisi economica."""
    from pct.sentenza_economic_audit import (
        SentenzaEconomicAudit, SentenzaIdentityMatch, SentenzaEconomicExtraction,
        SpeseLiquidate, ContributoUnificatoAudit, EconomicAction,
    )
    data = dict(data)
    data["match"] = SentenzaIdentityMatch(**data["match"])
    sentence = dict(data["sentenza"])
    sentence["spese_liquidate"] = SpeseLiquidate(**sentence["spese_liquidate"])
    data["sentenza"] = SentenzaEconomicExtraction(**sentence)
    data["contributo_unificato"] = ContributoUnificatoAudit(**data["contributo_unificato"])
    data["azioni"] = [EconomicAction(**action) for action in data["azioni"]]
    return SentenzaEconomicAudit(**data)


def consegna_audit_salvato(saved, *, repo, tenant, actor_id="", validate_source=None):
    from web.services.sentenza_economic_runtime import _ACTION_BENEFICIARY_EVENTS, _credito_gemello

    if str(saved.get("tenant_id")) != str(tenant) or not saved.get("fascicolo_id"):
        raise ValueError("Audit economico di uno studio o fascicolo diverso.")
    fingerprint = revision(saved["audit"])
    source, fid = str(saved["id"]), str(saved["fascicolo_id"])
    with atomic_publication(repo, tenant, saved):
        if validate_source is not None:
            validate_source()
        receipt = repo.publication_receipt(tenant, KIND, source, fingerprint)
        if receipt is not None:
            ids = set(receipt.get("event_ids") or ())
            events = [event for event in repo.list_economic_events(tenant, fascicolo_id=fid)
                      if event["id"] in ids]
            return {"ok": True, "audit": saved, "eventi": events, "detail": saved["audit"],
                    "already_present": True, "delivery_reused": True,
                    "acknowledgement": "già presente", "reference": source}
        audit = audit_from_saved(saved["audit"])
        events = []
        for action in audit.azioni:
            if action.type not in _ACTION_BENEFICIARY_EVENTS:
                continue
            twin = _credito_gemello(repo, tenant, fid, saved, action)
            if twin is not None:
                events.append({**twin, "already_present": True, "changed": False})
                continue
            events.append(repo.add_economic_event(
                tenant, fascicolo_id=fid, event_type=action.type,
                source_type="sentenza_economic_audit", source_id=source,
                beneficiary_type=action.beneficiary_type, amount=action.amount,
                status="to_review", priority=action.priority,
                evidence=[{"label": action.label, "requires_confirmation": action.requires_confirmation}]))
        ids = sorted(event["id"] for event in events)
        if validate_source is not None:
            validate_source()
        signed = repo.record_decision_once(
            publication_id=publication_key(tenant, KIND, source, fingerprint),
            tenant_id=tenant, actor_id=actor_id, kind=KIND, subject_ref=fid,
            decision="verificato" if audit.safe_to_attach else "da_revisionare",
            rationale=(f"RG match={audit.match.rg_match}, safe_to_attach={audit.safe_to_attach}, "
                       f"beneficiario={audit.sentenza.spese_liquidate.beneficiario_credito}, "
                       f"cu={audit.contributo_unificato.status}"),
            evidence={"audit_id": source, "document_hash_sha256": saved["document_hash_sha256"], "eventi": ids})
        if validate_source is not None:
            validate_source()
        repo.complete_publication(tenant, KIND, source, fingerprint,
                                  details={"event_ids": ids, "decision_chain_hash": signed["chain_hash"]})
        return {"ok": True, "audit": saved, "eventi": events, "detail": saved["audit"],
                "delivery_completed": True}


def verifica_fatto_corrente(fatto, fascicolo_id, document_hash):
    """La fonte e il payload SQL devono essere ancora quelli letti dal produttore."""
    from pct.sentenza_economic_publication import SourcePublicationChanged
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    registry, tenant = registro_corrente(sola_lettura=True), tenant_corrente()
    source = registry.oggetto(tenant, str(fascicolo_id), fatto.tipo, fatto.oggetto_id)
    if (not source or not source.presente or source.impronta != fatto.sha256
            or str(fatto.fascicolo_id) != str(fascicolo_id)
            or document_hash not in {source.sha256, source.sha256_archivio}):
        raise SourcePublicationChanged("Il fatto economico non appartiene più alla fonte corrente.")
    current = next((row for row in registry.fatti(
        tenant, str(fascicolo_id), verifiche=("verificata", "corretta", "plausibile"))
        if row.id == fatto.id and row.tipo == fatto.tipo and row.oggetto_id == fatto.oggetto_id
        and row.sha256 == fatto.sha256 and row.campo == "controllo_economico"), None)
    if current is None or revision(current.prove) != revision(fatto.prove):
        raise SourcePublicationChanged("Il controllo economico SQL è cambiato prima della consegna.")
