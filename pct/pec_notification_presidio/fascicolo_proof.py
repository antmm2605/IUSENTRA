"""Correlazione di prove già archiviate, distinta dal deposito della prova."""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from .fascicolo_proof_fields import (
    _act_bindings, _correlation_id, _has_l53_basis, _recipient_cf,
    _recipient_identity, _recipient_pec, _same_recipient, _sent_message_id,
    _stage, _token, clean_text,
)
from .fascicolo_proof_source import FonteNotificaNonDisponibile, contenuti_fascicolo, fascicolo_sql


def _covered(records, recipient, *, shared_pec=False):
    current_message = _token(recipient.get("sent_message_id"), message_id=True)
    answers = []
    for stage, sent, _ in records:
        if stage != "sent" or not _has_l53_basis(sent):
            continue
        message = _sent_message_id(sent, stage)
        if not message or (current_message and current_message != message):
            continue
        if not _same_recipient(recipient, sent, shared_pec=shared_pec):
            continue
        racs = [item for kind, item, _ in records if kind == "rac"
                and _sent_message_id(item, kind) == message]
        delivered = [item for kind, item, _ in records if kind == "rdac"
                     and _sent_message_id(item, kind) == message
                     and _same_recipient(recipient, item, shared_pec=shared_pec)]
        failures = [item for kind, item, _ in records if kind == "failure"
                    and _sent_message_id(item, kind) == message
                    and (not _recipient_identity(item)
                         or _same_recipient(recipient, item, shared_pec=shared_pec))]
        if racs and delivered and not failures:
            answers.append({"recipient": recipient, "sent": sent, "rac": racs[0],
                            "rdac": delivered[0], "sent_message_id": message})
    return answers


def proof_from_records(
    documents: Iterable[dict[str, Any]], activities: Iterable[dict[str, Any]], *,
    source_effective_at: Any, source_message_id: str,
    candidate_documents: Iterable[dict[str, Any]] = (),
    candidate_recipients: Iterable[dict[str, Any]] = (),
    require_deposit: bool = False,
) -> dict[str, Any]:
    source_day = clean_text(source_effective_at, 40)[:10]
    source = _token(source_message_id, message_id=True)
    bindings = {f"msg:{source}"} if source else set()
    for item in candidate_documents:
        if isinstance(item, dict):
            bindings.update(_act_bindings(item))
    expected = [dict(r) for r in candidate_recipients if isinstance(r, dict) and bool(r.get("required", True))]
    if any(not _recipient_identity(r) for r in expected):
        return {}
    groups = {}
    for source_kind, items in (("documento", documents), ("attività", activities)):
        for item in items:
            if not isinstance(item, dict):
                continue
            day = clean_text(next((item.get(key) for key in (
                "data_documento", "data_notifica", "data", "data_inizio", "created_at", "creato_il")
                if item.get(key)), ""), 40)[:10]
            if not day or not source_day or day < source_day:
                continue
            correlation, stage = _correlation_id(item), _stage(item)
            if correlation and stage:
                groups.setdefault(correlation, []).append((stage, item, source_kind))
    for correlation, records in groups.items():
        stages = {stage for stage, _, _ in records}
        if not {"act", "relata", "sent", "rac", "rdac"}.issubset(stages):
            continue
        acts = set().union(*(_act_bindings(item) for stage, item, _ in records if stage == "act"))
        relates = set().union(*(_act_bindings(item) for stage, item, _ in records if stage == "relata"))
        common = acts.intersection(relates, bindings)
        if not common:
            continue
        recipients = expected or [item for stage, item, _ in records if stage == "sent"]
        if not recipients or any(not _recipient_identity(r) for r in recipients):
            continue
        counts = Counter(_recipient_pec(r) for r in recipients)
        selected = []
        for recipient in recipients:
            matched = _covered(records, recipient, shared_pec=counts[_recipient_pec(recipient)] > 1)
            if not matched:
                break
            selected.append(matched[0])
        if len(selected) != len(recipients):
            continue
        # Le persone presenti nell'invio, ma non nel candidato, non scompaiono.
        sent_people = [item for stage, item, _ in records if stage == "sent"]
        if any(not _covered(records, person) for person in sent_people):
            continue
        deposit_ids = sorted({str(item["id"]) for stage, item, kind in records
                              if stage == "proof_deposit" and kind == "documento" and item.get("id")})
        if require_deposit and not deposit_ids:
            continue
        sent_ids = sorted({proof["sent_message_id"] for proof in selected})
        identities = sorted({_recipient_identity(r) for r in recipients})
        return {
            "complete_proof": True, "proof_kind": "catalogo_correlato",
            "proof_deposit_ids": deposit_ids, "notification_id": correlation,
            "sent_message_id": sent_ids[0], "sent_message_ids": sent_ids,
            "recipient_identity": identities[0], "recipient_identities": identities,
            "recipient_proofs": selected, "act_binding": sorted(common)[0],
            "reason": "Stessa notifica correlata: atto, relata, invio L. 53/1994, RAC e RdAC "
                      "del singolo tentativo per tutti i destinatari attesi.",
            "evidence": [f"{kind}:{stage}:{correlation}" for stage, _, kind in records
                         if stage in {"act", "relata", "sent", "rac", "rdac"}][:8],
        }
    return {}


def notification_complete_proof(
    audit, *, fascicolo_id: str, source_effective_at: Any, source_message_id: str,
    candidate_documents: Iterable[dict[str, Any]] = (),
    candidate_recipients: Iterable[dict[str, Any]] = (),
    require_deposit: bool = False,
) -> dict[str, Any]:
    try:
        with fascicolo_sql(audit, fascicolo_id) as (_, row):
            documents, activities = contenuti_fascicolo(row)
    except FonteNotificaNonDisponibile as exc:
        return {"complete_proof": False, "reason": exc.codice}
    return proof_from_records(
        documents, activities, source_effective_at=source_effective_at,
        source_message_id=source_message_id, candidate_documents=candidate_documents,
        candidate_recipients=candidate_recipients, require_deposit=require_deposit)
