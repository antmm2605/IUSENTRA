"""Prove SQL di esecuzione: identità dell'atto e date certificate restano distinte."""
from __future__ import annotations

import hashlib
import json
from typing import Iterable, Mapping


def _id(value):
    return "".join(str(value or "").strip().strip("<>").split())


def prove_salvate_per_atto(spedizioni: Iterable[dict], documenti: Mapping[str, object]) -> list[dict]:
    """Nessuna lettura di file; i digest degli atti devono ancora coincidere."""
    proofs = []
    for shipment in spedizioni:
        message_id = _id(shipment.get("msgid") or shipment.get("invio", {}).get("message_id"))
        if not message_id:
            continue
        current = shipment.get("corrente") is True
        complete = shipment.get("provata") is True and current
        deliveries = list(shipment.get("consegne") or ())
        relata = dict(shipment.get("relata") or {})
        for act in shipment.get("atti") or ():
            document_id = str(act.get("documento_id") or "")
            document = documenti.get(document_id)
            if document is None:
                continue
            digests = {str(getattr(document, field, "") or "").lower()
                       for field in ("hash_contenuto_sha256", "hash_sha256")} - {""}
            digest = str(act.get("sha256") or "").lower()
            if not digest or digest not in digests:
                continue
            receipt_ids = [str(shipment.get("accettazione", {}).get("riferimento") or "")]
            receipt_ids.extend(str(row.get("riferimento") or "") for row in deliveries)
            proofs.append({
                "documento_id": str(relata.get("documento_id") or shipment.get("invio", {}).get("riferimento") or ""),
                "atto_documento_id": document_id, "atto_sha256": digest,
                "atto": str(act.get("titolo") or act.get("file") or ""),
                "message_id": message_id, "tentativo_id": "message:" + message_id,
                "spedizione": str(shipment.get("identificativo") or message_id),
                "data": str(shipment.get("accettazione", {}).get("data") or "")[:10],
                "accettazione": dict(shipment.get("accettazione") or {}),
                "data_consegna": str(shipment.get("data_consegna") or ""),
                "data_consegna_univoca": bool(shipment.get("data_consegna")),
                "relata": bool(relata), "consegna": bool(deliveries),
                "verificata": complete, "provata": complete, "corrente": current,
                "tipo_verifica": "ricevute_gestore",
                "verifica_crittografica": complete,
                "destinatari": list(relata.get("destinatari") or ()),
                "destinatari_pec": list(shipment.get("destinatari") or ()),
                "consegne": deliveries, "esiti_destinatari": list(shipment.get("esiti_destinatari") or ()),
                "ricevute": sorted(set(receipt_ids) - {""}),
                "fonti": dict(shipment.get("fonti") or {}),
                "impronta_fonti": str(shipment.get("impronta_fonti") or ""),
                "tenant": str(shipment.get("tenant") or ""),
                "fascicolo_id": str(shipment.get("fascicolo_id") or ""),
                "riferimento": str(shipment.get("riferimento") or ""),
                "revisione_sql": str(shipment.get("revisione_sql") or ""),
                "motivo": str(shipment.get("motivo") or ""),
                # La prova del trasporto non sostituisce la verifica degli elenchi
                # e delle condizioni giuridiche della specifica decorrenza.
                "idonea_calcolo_termini": False,
            })
    return proofs


def combina_prove(testuali, sql):
    """Il riscontro proprietario prevale sulle euristiche dello stesso tentativo."""
    owned = {(_id(proof.get("message_id")), proof.get("atto_documento_id")) for proof in sql}
    result = [proof for proof in testuali
              if (_id(proof.get("message_id")), proof.get("atto_documento_id")) not in owned]
    return [*sql, *result]


def prova_completamento(obbligo):
    proof = dict(obbligo.get("prova_esecuzione") or {})
    copies = {str(obbligo.get("documentoId") or "")}
    copies.update(str(item.get("documentoId") or "") for item in obbligo.get("fonti_documentali") or ())
    if (obbligo.get("stato") != "notificato" or proof.get("tipo_verifica") != "ricevute_gestore"
            or not all(proof.get(key) is True for key in ("verificata", "provata", "corrente", "verifica_crittografica"))
            or proof.get("atto_documento_id") not in copies
            or not proof.get("atto_sha256") or not proof.get("message_id") or not proof.get("impronta_fonti")
            or not proof.get("tenant") or not proof.get("fascicolo_id") or not proof.get("riferimento")
            or not proof.get("revisione_sql") or not proof.get("consegne") or not proof.get("ricevute")):
        return None
    if any(row.get("prova_completa") is not True for row in proof["consegne"]):
        return None
    return proof


def identita_prova(proof):
    data = {key: proof.get(key) for key in
            ("atto_documento_id", "atto_sha256", "message_id", "ricevute", "consegne", "impronta_fonti")}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def data_calcolo(prova):
    """Una data di invio non diventa la decorrenza del destinatario."""
    if prova.get("tipo_verifica") in {"correlazione_testuale", "ricevute_gestore"}:
        if not prova.get("idonea_calcolo_termini") or not prova.get("data_consegna_univoca"):
            return ""
        return str(prova.get("data_consegna") or "")[:10]
    return str(prova.get("data_consegna") or prova.get("data") or "")[:10]
