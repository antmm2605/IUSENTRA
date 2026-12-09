"""Decisioni e consegne delle proposte, separate dalla lettura positiva della fonte."""
from __future__ import annotations

from contextlib import contextmanager
import json
import logging

from pct.registro_letture.controller_modello import FonteSuperata, PrenotazionePersa
from pct.registro_letture.modello import impronta_oggetto
from pct.sentenza_economic_publication import revision

LETTORE = "proposta_definizione"
ACK = "consegna_decisione"
logger = logging.getLogger(__name__)


def decisione_salvata(esito):
    decision = dict((esito or {}).get("decisione") or {})
    if not decision:
        cancelled = dict(((esito or {}).get("automatica") or {}).get("annullata") or {})
        if cancelled:
            decision = {"esito": "annullata", "da": cancelled.get("da", ""), "il": cancelled.get("il", "")}
    return decision if decision.get("esito") and decision.get("il") else {}


def _riga_corrente(registro, conn, tenant, fid, lettura):
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    key = (str(tenant), str(fid), lettura.tipo, lettura.oggetto_id)
    obj = conn.execute(
        "SELECT * FROM letture_oggetti WHERE tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=?" + lock,
        key).fetchone()
    row = conn.execute(
        "SELECT * FROM letture WHERE tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? "
        "AND sha256=? AND lettore=?" + lock, (*key, lettura.sha256, LETTORE)).fetchone()
    if (not obj or not obj["presente"] or impronta_oggetto(dict(obj)) != lettura.sha256
            or not row or row["stato"] != "letto"):
        raise FonteSuperata("La proposta non appartiene più alla revisione corrente del fascicolo.")
    return dict(row)


@contextmanager
def decisione_in_corso(registro, tenant, fid, lettura):
    """Blocca la fonte e la proposta prima degli effetti della decisione manuale."""
    with registro.pubblicazione_evento() as conn:
        row = _riga_corrente(registro, conn, tenant, fid, lettura)
        if json.loads(row["esito_json"] or "{}") != dict(lettura.esito or {}):
            raise ValueError("La proposta è stata decisa nel frattempo: ricaricare il fascicolo.")
        yield


def aggiorna_decisione(registro, tenant, fid, lettura, esito):
    """CAS dei soli metadati: nessuna nuova ricevuta e nessun cambio di letto_il."""
    desired = dict(esito)
    desired.pop(ACK, None)
    with registro.pubblicazione_evento() as conn:
        row = _riga_corrente(registro, conn, tenant, fid, lettura)
        if json.loads(row["esito_json"] or "{}") != dict(lettura.esito or {}):
            raise ValueError("La proposta è stata decisa nel frattempo: ricaricare il fascicolo.")
        conn.execute(
            "UPDATE letture SET esito_json=? WHERE id=? AND tenant_id=?",
            (json.dumps(desired, ensure_ascii=False, sort_keys=True), row["id"], str(tenant)))
        # Intento persistito insieme alla decisione, anche se il processo termina
        # prima del successivo aggiornamento di sintesi/cache e registro firmato.
        registro.accoda_evento(tenant, fid, presidi=True)


def decisioni_pendenti(registro, tenant, fid):
    current = {(o.tipo, o.oggetto_id, o.impronta) for o in registro.oggetti(tenant, fid) if o.presente}
    return [r for r in registro.letture(tenant, fid, lettore=LETTORE)
            if r.stato == "letto" and (r.tipo, r.oggetto_id, r.sha256) in current
            and (decision := decisione_salvata(r.esito))
            and (r.esito or {}).get(ACK) != revision(decision)]


def consegna_decisioni(registro, tenant, fid, callback):
    """Solo gli effetti mancanti delle decisioni già persistite, con fence del worker."""
    report = {"consegnate": 0, "errori": 0}
    for receipt in decisioni_pendenti(registro, tenant, fid):
        try:
            with registro.pubblicazione_evento() as conn:
                row = _riga_corrente(registro, conn, tenant, fid, receipt)
                outcome = json.loads(row["esito_json"] or "{}")
                decision = decisione_salvata(outcome)
                if not decision or outcome.get(ACK) == revision(decision):
                    continue
                rationale = ("Annullamento dell'avvocato della registrazione automatica dalla sentenza"
                             if decision["esito"] == "annullata" else
                             "Registrazione automatica dalla sentenza: identità e dispositivo certi; credito solo se certo"
                             if decision["esito"] == "automatica" else
                             "Decisione dell'avvocato sulla proposta di definizione")
                callback(fid, registro, decision, receipt.sha256, rationale=rationale)
                # Un'altra decisione o una fonte mutata non può ricevere questo ack.
                check = _riga_corrente(registro, conn, tenant, fid, receipt)
                if check["esito_json"] != row["esito_json"]:
                    raise ValueError("La decisione è cambiata durante la consegna.")
                outcome[ACK] = revision(decision)
                conn.execute("UPDATE letture SET esito_json=? WHERE id=? AND tenant_id=?",
                             (json.dumps(outcome, ensure_ascii=False, sort_keys=True), row["id"], str(tenant)))
            report["consegnate"] += 1
        except (FonteSuperata, PrenotazionePersa):
            raise
        except Exception:
            logger.exception("Consegna della decisione non completata per il fascicolo %s", fid)
            report["errori"] += 1
    return report


def fascicoli_con_consegne_pendenti(registro, tenant, *, limite):
    """Backlog SQL delle sole decisioni senza ack; non riapre fonti né proposte lette."""
    with registro.connection() as conn:
        cursor = conn.execute(
            "SELECT l.fascicolo_id,l.esito_json,l.sha256,o.sha256 AS corrente_sha,"
            "o.sha256_archivio,o.dimensione FROM letture l JOIN letture_oggetti o ON "
            "o.tenant_id=l.tenant_id AND o.fascicolo_id=l.fascicolo_id AND o.tipo=l.tipo AND o.oggetto_id=l.oggetto_id "
            "WHERE l.tenant_id=? AND l.lettore=? AND l.stato='letto' AND o.presente=1 "
            "AND (l.esito_json LIKE ? OR l.esito_json LIKE ?) AND l.esito_json NOT LIKE ? "
            "ORDER BY l.letto_il,l.fascicolo_id",
            (str(tenant), LETTORE, '%"decisione"%', '%"annullata"%', '%"consegna_decisione"%'))
        result = []
        for row in cursor.fetchall():
            source = {"sha256": row["corrente_sha"], "sha256_archivio": row["sha256_archivio"],
                      "dimensione": row["dimensione"]}
            if (row["sha256"] != impronta_oggetto(source)
                    or not decisione_salvata(json.loads(row["esito_json"] or "{}"))):
                continue
            if row["fascicolo_id"] not in result:
                result.append(row["fascicolo_id"])
            if len(result) >= limite:
                break
    return result


def fascicoli_con_fonti_da_esaminare(registro, tenant):
    """Checkpoint di fascicolo e lettura della singola revisione restano distinti.

    La SELECT controlla solo le impronte dell'inventario. I negativi già conclusi
    non rientrano qui: il loro recupero appartiene alla coda esplicita del controller.
    """
    with registro.connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT o.fascicolo_id FROM letture_oggetti o LEFT JOIN letture l ON "
            "l.tenant_id=o.tenant_id AND l.fascicolo_id=o.fascicolo_id AND l.tipo=o.tipo "
            "AND l.oggetto_id=o.oggetto_id AND l.lettore=? AND l.sha256=(CASE "
            "WHEN TRIM(o.sha256)<>'' THEN LOWER(TRIM(o.sha256)) "
            "WHEN TRIM(o.sha256_archivio)<>'' THEN 'archivio:' || LOWER(TRIM(o.sha256_archivio)) "
            "ELSE 'dimensione:' || CAST(CASE WHEN o.dimensione>0 THEN o.dimensione ELSE 0 END AS TEXT) END) "
            "WHERE o.tenant_id=? AND o.presente=1 AND o.tipo IN ('documento','allegato_pec') "
            "AND (l.id IS NULL OR l.stato='in_corso')",
            (LETTORE, str(tenant))).fetchall()
    return {row["fascicolo_id"] for row in rows}
