"""Tentativi e ricevute discordanti: esercita il riconciliatore e SQL reali."""
import json

import pytest

from pct.pec_notification_presidio import NotificationReceiptEnvelope, PecNotificationReconciler, ReceiptKind
from pct.pec_notification_presidio.recipient_attempt import TentativoSuperato
from tests.test_notification_presidia_proofs41 import A, B, candidate, counts, presidio_repo, rows


def event(kind, message, *, original="", pid="", recipient=A, when="2026-12-08T10:00:00+01:00"):
    return NotificationReceiptEnvelope(
        kind=ReceiptKind(kind), message_id=message, original_message_id=original, presidio_id=pid,
        recipient_address=recipient.get("pec_address", ""), recipient_name=recipient.get("name", ""),
        recipient_fiscal_id=recipient.get("fiscal_id", ""), occurred_at=when,
        failure_reason="Mancata consegna sintetica", failure_attribution="uncertain")


def test_nuovo_invio_riparte_senza_usare_le_ricevute_del_fallito(presidio_repo):
    repo, pid = presidio_repo, candidate(presidio_repo)
    reconciler = PecNotificationReconciler(repo)
    reconciler.process(event("sent", "S1", pid=pid))
    reconciler.process(event("delivery_failure", "F1", original="S1"))
    assert repo.get_presidio(pid)["status"] == "DELIVERY_FAILED"
    reconciler.process(event("sent", "S2", pid=pid, when="2026-12-09T10:00:00+01:00"))
    [current] = rows(repo, pid)
    assert current["delivery_status"] == "pending" and current["failure_message_id"] == ""
    assert repo.get_presidio(pid)["status"] == "SENT_WAITING_RAC"
    reconciler.process(event("rac", "RAC2", original="S2", when="2026-12-09T10:01:00+01:00"))
    result = reconciler.process(event("rdac", "RDAC2", original="S2", when="2026-12-09T10:02:00+01:00"))
    assert result["status"] == "DELIVERY_COMPLETE"
    assert rows(repo, pid)[0]["rdac_message_id"] == "RDAC2"
    metadata = rows(repo, pid)[0]["evidence_json"]
    metadata = json.loads(metadata) if isinstance(metadata, str) else metadata
    assert metadata["previous_attempt"]["failure_message_id"] == "F1"
    assert repo.verify_transition_chain(pid)["ok"]


@pytest.mark.parametrize("order", [("rdac", "delivery_failure"), ("delivery_failure", "rdac")])
def test_esiti_discordanti_stesso_tentativo_non_dipendono_dall_ordine(presidio_repo, order):
    repo, pid = presidio_repo, candidate(presidio_repo)
    reconciler = PecNotificationReconciler(repo)
    reconciler.process(event("sent", "S1", pid=pid))
    reconciler.process(event("rac", "RAC1", original="S1"))
    for kind in order:
        reconciler.process(event(kind, kind + "-1", original="S1"))
    [current] = rows(repo, pid)
    assert current["rdac_message_id"] and current["failure_message_id"]
    assert current["delivery_status"] == "failed"
    assert current["failure_reason"].startswith("ricevute_discordanti:")
    assert repo.get_presidio(pid)["status"] == "NEEDS_REVIEW"
    assert repo.recipient_counts(pid)["recipients_conflicted"] == 1
    before = counts(repo, pid)
    for kind in order:
        reconciler.process(event(kind, kind + "-1", original="S1"))
    assert counts(repo, pid) == before


def test_ricevuta_vecchia_non_modifica_nuovo_tentativo_ne_sotto_race(presidio_repo):
    repo, pid = presidio_repo, candidate(presidio_repo)
    reconciler = PecNotificationReconciler(repo)
    reconciler.process(event("sent", "S1", pid=pid))
    reconciler.process(event("sent", "S2", pid=pid, when="2026-12-09T10:00:00+01:00"))
    [recipient] = rows(repo, pid)
    with pytest.raises(TentativoSuperato):
        repo.mark_recipient_event(recipient["id"], kind="rdac", message_id="old-RDAC",
                                  original_message_id="S1")
    assert not reconciler.process(event("rdac", "old-RDAC", original="S1"))["matched"]
    assert not reconciler.process(event("sent", "S1", pid=pid))["matched"]
    assert rows(repo, pid)[0]["sent_message_id"] == "S2"
    assert rows(repo, pid)[0]["delivery_status"] == "pending"


def test_rac_comune_e_rdac_distinte_coprono_i_destinatari(presidio_repo):
    repo, pid = presidio_repo, candidate(presidio_repo, recipients=[A, B])
    reconciler = PecNotificationReconciler(repo)
    for person in (A, B):
        reconciler.process(event("sent", "MULTI", pid=pid, recipient=person))
    reconciler.process(event("rac", "RAC-MULTI", original="MULTI", recipient={}))
    assert repo.recipient_counts(pid)["recipients_rac"] == 2
    result = reconciler.process(event("rdac", "RDAC-A", original="MULTI", recipient=A))
    assert result["status"] == "PARTIAL_DELIVERY"
    result = reconciler.process(event("rdac", "RDAC-B", original="MULTI", recipient=B))
    assert result["status"] == "DELIVERY_COMPLETE"


def test_pec_condivisa_non_sceglie_un_destinatario_arbitrario(presidio_repo):
    other = dict(B, pec_address=A["pec_address"])
    repo, pid = presidio_repo, candidate(presidio_repo, recipients=[A, other])
    reconciler = PecNotificationReconciler(repo)
    result = reconciler.process(event("sent", "AMBIGUOUS", pid=pid, recipient={"pec_address": A["pec_address"]}))
    assert not result["matched"]
    for person in (A, other):
        reconciler.process(event("sent", "SAME", pid=pid, recipient=person))
    assert not reconciler.process(event("rdac", "RDAC-UNKNOWN", original="SAME",
                                        recipient={"pec_address": A["pec_address"]}))["matched"]
    result = reconciler.process(event("rdac", "RDAC-A", original="SAME", recipient=A))
    assert result["status"] == "PARTIAL_DELIVERY"
    assert sum(row["delivery_status"] == "delivered" for row in rows(repo, pid)) == 1


def test_fallimento_transizione_annulla_anche_evento_e_ricevuta(presidio_repo, monkeypatch):
    repo, pid = presidio_repo, candidate(presidio_repo)
    reconciler = PecNotificationReconciler(repo)
    reconciler.process(event("sent", "S1", pid=pid))
    before = counts(repo, pid)

    def interrupted(*args, **kwargs):
        raise RuntimeError("Interruzione sintetica dopo la ricevuta")

    monkeypatch.setattr(repo, "transition", interrupted)
    with pytest.raises(RuntimeError, match="Interruzione"):
        reconciler.process(event("rac", "RAC1", original="S1"))
    assert rows(repo, pid)[0]["rac_status"] == "pending"
    assert counts(repo, pid) == before


def test_discordanza_non_riapre_una_decisione_terminale_ma_resta_visibile(presidio_repo):
    repo, pid = presidio_repo, candidate(presidio_repo)
    reconciler = PecNotificationReconciler(repo)
    reconciler.process(event("sent", "S1", pid=pid))
    reconciler.process(event("rac", "RAC1", original="S1"))
    reconciler.process(event("rdac", "RDAC1", original="S1"))
    repo.transition(pid, "PROOF_DEPOSITED", actor="test", reason="Deposito sintetico provato",
                    evidence={"proof": "synthetic"}, idempotency_key="deposit")
    repo.transition(pid, "CLOSED", actor="test", reason="Chiusura del presidio",
                    evidence={}, idempotency_key="close")
    reconciler.process(event("delivery_failure", "FAIL1", original="S1"))
    assert repo.get_presidio(pid)["status"] == "CLOSED"
    assert repo.get_presidio(pid)["human_review_required"]
    from web.services.notification_presidia_payloads import _recipient_status_label
    assert _recipient_status_label(rows(repo, pid)[0]) == "Ricevute discordanti: da verificare"
