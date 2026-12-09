"""Prove PEC verificate e correnti: un tentativo e un destinatario alla volta."""
from __future__ import annotations

import re
from collections import Counter

from pct.pec_notification_presidio.fascicolo_proof_fields import (
    _act_bindings, _correlation_id, _recipient_pec, _same_recipient,
    _sent_message_id, _stage, _token,
)


def _sha(value):
    text = str(value or "").lower()
    return text if re.fullmatch(r"[a-f0-9]{64}", text) else ""


def _mid(value):
    return _token(value, message_id=True)


def _recipient(item):
    return {"pec_address": item.get("pec") or item.get("destinatario"),
            "fiscal_id": item.get("codice_fiscale")}


def _receipt_for_attempt(receipt, message):
    return bool(receipt.get("riferimento") and _sha(receipt.get("sha256"))
                and _mid(receipt.get("message_id")) == message)


def select_saved_proof(row, documents, recipients, shipments):
    """Nessun testo libero certifica una consegna; usa soltanto il DTO verificato."""
    required = [r for r in recipients if bool(r.get("required", True))]
    role_order = ("notified_act", "portal_original", "office_pec_copy")
    acts = next(([d for d in documents if d.get("document_role") == role]
                 for role in role_order if any(d.get("document_role") == role for d in documents)), [])
    expected_hashes = {_sha(d.get("content_sha256")) for d in acts} - {""}
    if not expected_hashes or len(expected_hashes) != len({_sha(d.get("content_sha256")) for d in acts}):
        return {"events": [], "complete": False, "reason": "atto_corrente_non_identificato"}
    counts = Counter(_recipient_pec(r) for r in required)
    candidates = {str(r["id"]): [] for r in required}
    source_day = str(row.get("source_effective_at") or "")[:10]
    for shipment in shipments:
        if shipment.get("corrente") is not True or shipment.get("tipo_verifica") != "ricevute_gestore":
            continue
        invio, rac = shipment.get("invio") or {}, shipment.get("accettazione") or {}
        message = _mid(invio.get("message_id"))
        if not message or _mid(shipment.get("msgid")) != message:
            continue
        hashes = {_sha(a.get("sha256")) for a in shipment.get("atti") or []} - {""}
        if not expected_hashes.issubset(hashes):
            continue
        day = str(rac.get("data") or "")[:10]
        if source_day and (not day or day < source_day):
            continue
        if not _receipt_for_attempt(rac, message):
            continue
        positive = [dict(delivery, stato="consegnato") for delivery in shipment.get("consegne") or []
                    if delivery.get("prova_completa") is True and _receipt_for_attempt(delivery, message)]
        negative = []
        for outcome in shipment.get("esiti_destinatari") or []:
            if outcome.get("stato") not in {"negativo", "discordante"} or outcome.get("ancore_verificate") is not True:
                continue
            verified = [r for r in outcome.get("ricevute") or []
                        if r.get("verifica_crittografica") is True and _receipt_for_attempt(r, message)]
            if verified and any(r.get("tipo") in {"errore-consegna", "non-accettazione"} for r in verified):
                negative.append(dict(outcome, destinatario=outcome.get("pec"), ricevute=verified))
        for recipient in required:
            bound = _mid(recipient.get("sent_message_id"))
            if bound and bound != message:
                continue
            for delivery in positive + negative:
                if not _same_recipient(recipient, _recipient(delivery),
                                       shared_pec=counts[_recipient_pec(recipient)] > 1):
                    continue
                candidates[str(recipient["id"])].append({
                    "recipient_id": str(recipient["id"]), "original_message_id": message,
                    "state": delivery["stato"], "sent": invio, "rac": rac, "delivery": delivery,
                    "notification_id": str(shipment.get("identificativo") or ""),
                    "source_fingerprint": str(shipment.get("impronta_fonti") or ""),
                    "act_hashes": sorted(expected_hashes),
                })
    selected = []
    for recipient in required:
        options = candidates[str(recipient["id"])]
        if not options:
            continue
        # La discordanza nello stesso invio prevale sulla sua RdAC, non su un altro invio.
        conflicts = {item["original_message_id"] for item in options if item["state"] == "discordante"}
        negatives = {item["original_message_id"] for item in options if item["state"] == "negativo"}
        positives = {item["original_message_id"] for item in options if item["state"] == "consegnato"}
        conflicts |= positives.intersection(negatives)
        evidence_by_attempt = {}
        for item in options:
            bucket = evidence_by_attempt.setdefault(item["original_message_id"], {})
            delivery = item["delivery"]
            evidence = list(delivery.get("ricevute") or [])
            if delivery.get("prova_completa") is True:
                evidence.append({k: v for k, v in delivery.items() if k != "ricevute"})
            for receipt in evidence:
                bucket[(receipt.get("riferimento"), receipt.get("sha256"))] = receipt
        for item in options:
            if item["original_message_id"] in conflicts:
                item["state"] = "discordante"
                item["delivery"] = {**item["delivery"],
                                    "ricevute": list(evidence_by_attempt[item["original_message_id"]].values()),
                                    "motivo": "Ricevute definitive discordanti dello stesso invio."}
        # Il destinatario già associato a un tentativo non cambia silenziosamente invio.
        options.sort(key=lambda item: (
            item["state"] == "discordante",
            str(item["delivery"].get("data") or item["rac"].get("data") or ""),
            item["original_message_id"]), reverse=True)
        selected.append(options[0])
    complete = bool(required) and len(selected) == len(required) and all(
        item["state"] == "consegnato" for item in selected)
    return {"events": selected, "complete": complete,
            "reason": "prova_corrente_per_destinatario" if selected else "nessuna_prova_corrente_concordante"}


def proof_deposit_ids(documents, events):
    """Il deposito è una prova distinta e deve coprire tutti i tentativi utilizzati."""
    attempts = {item["original_message_id"] for item in events}
    if not attempts:
        return []
    covered, found = set(), []
    for document in documents:
        if not isinstance(document, dict) or _stage(document) != "proof_deposit" or not document.get("id"):
            continue
        message = _sent_message_id(document, "proof_deposit")
        correlation = _correlation_id(document)
        bindings = _act_bindings(document)
        matching = [item for item in events if (
            message == item["original_message_id"]
            or bool(correlation and correlation == _token(item["notification_id"])))
            and (not bindings or bindings.intersection(f"sha256:{h}" for h in item["act_hashes"]))]
        if not matching:
            continue
        found.append(str(document["id"]))
        covered.update(item["original_message_id"] for item in matching)
    return sorted(set(found)) if covered == attempts else []
