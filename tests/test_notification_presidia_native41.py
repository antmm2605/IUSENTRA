"""Prove native dal core corrente fino al presidio, senza EML/PDF in lettura."""
from contextlib import contextmanager
import hashlib
import json
from types import SimpleNamespace

import pytest
from flask import Flask, g

from pct.fascicoli import Documento, Fascicolo, TipoDocumento, TipoFascicolo
from pct.pec_notification_presidio import NotificationPresidioRepository, NotificationPresidioService
from pct.registro_letture import Oggetto, RegistroLetture
from pct.registro_notifiche_storiche import registra_esiti, registra_spedizioni, concludi_transazione
from pct.storage import StudioDB
from pct.storage_postgres import PostgresStudioDB
from tests.test_notifiche_pec_storiche_sql import core
from tests.test_notifiche_pec_storiche_registro import spedizione, _prova, _sha
from tests.pec_ricevute_ca_di_prova import STUDIO


def test_dto_verificato_sql_arriva_al_presidio_senza_originali(core, spedizione, tmp_path, monkeypatch):
    from web.services.notification_presidia_fascicolo_reconciliation import reconcile_presidio_with_fascicolo_notification_proof
    from web.services import studio_readonly, registro_letture_runtime

    tenant, fid = "studio-prove", "F1"
    esiti = _prova(spedizione)
    fonti = {**spedizione.documenti, "INV": _sha(spedizione.invio),
             **{k: _sha(v) for k, v in spedizione.ricevute.items()}}
    assert registra_spedizioni(core.conn, tenant=tenant, fascicolo_id=fid,
                               casella=STUDIO, spedizioni=esiti)["creati"] == 1
    registra_esiti(core.conn, tenant=tenant, fascicolo_id=fid, versione="sintetica",
                   ricevute=[], spedizioni=esiti, fonti=fonti, casella=STUDIO)
    docs = [Documento(id=key, nome=key + ".pdf", percorso=key + ".pdf", tipo=TipoDocumento.ALLEGATO,
                      hash_sha256=hashlib.sha256(("archivio:" + key).encode()).hexdigest(),
                      hash_contenuto_sha256=digest) for key, digest in fonti.items()]
    case = Fascicolo(id=fid, numero="2026/1", titolo="Prova sintetica",
                     tipo=TipoFascicolo.CIVILE, documenti=docs)
    core.conn.execute("CREATE TABLE fascicoli (id TEXT PRIMARY KEY, documenti_json TEXT, attivita_json TEXT, dati_json TEXT)")
    core.conn.execute("INSERT INTO fascicoli VALUES (?,?,?,?)",
                      (fid, json.dumps([d.to_dict() for d in docs]), "[]", json.dumps(case.to_dict())))
    concludi_transazione(core.conn)
    registry = RegistroLetture(tmp_path / "letture.db")
    registry.registra_inventario("single-studio", fid, [
        Oggetto("documento", d.id, sha256=d.hash_contenuto_sha256, sha256_archivio=d.hash_sha256) for d in docs])
    repo = NotificationPresidioRepository(tmp_path / "pec.db", tenant_id=tenant)
    people = [{"pec_address": d["destinatario"], "fiscal_id": d.get("codice_fiscale", ""), "name": "Ente sintetico"}
              for d in esiti[0].consegne]
    created = NotificationPresidioService(repo).create_candidate({
        "fascicolo_id": fid, "source_message_id": "ordine-sintetico",
        "source_effective_at": "2000-01-01T00:00:00+01:00", "live_pec_operational_event": True,
        "trigger_type": "EXPLICIT_NOTIFICATION_ORDER", "notification_case": "notifica_l53",
        "rulepack_version": "test", "proof_deposit_required": True,
        "documents": [{"content_sha256": a["sha256"], "document_role": "notified_act",
                       "document_version": "1", "original_filename": "Atto.pdf"} for a in esiti[0].atti],
        "recipients": people})
    anchor = str(tmp_path / "fascicoli.json")
    mailbox = tmp_path / "casella.json"
    mailbox.write_text("[]", encoding="utf-8")
    app = Flask(__name__)
    app.config.update(FASCICOLI_DB=anchor, EMAIL_CASELLA_DB=str(mailbox), MULTI_TENANT=False,
                      REGISTRO_LETTURE_DB=str(tmp_path / "letture.db"))
    app.extensions["core_runtime"] = {"get_config_studio": lambda: SimpleNamespace(
        config=SimpleNamespace(pec=SimpleNamespace(indirizzo=STUDIO)))}

    @contextmanager
    def native_reader(_anchor):
        reader = (PostgresStudioDB(core.backend.dsn, initialize_schema=False, readonly=True) if core.postgres
                  else StudioDB(str(core.path), initialize_schema=False, readonly=True))
        try:
            yield reader
        finally:
            reader.chiudi()
    monkeypatch.setattr(studio_readonly, "request_studio_reader", native_reader)
    monkeypatch.setattr(registro_letture_runtime, "tenant_corrente", lambda: "single-studio")
    def forbidden(*args, **kwargs):
        raise AssertionError("Il consumatore ha riaperto un originale o inizializzato schema")
    monkeypatch.setattr("web.services.notifiche_pec_storiche_runtime.IndiceCasella.raw", forbidden)
    monkeypatch.setattr("pct.registro_notifiche_storiche.assicura_schema", forbidden)
    try:
        with app.test_request_context("/comando-presidi", method="POST"):
            g.tenant_context_slug = tenant
            first = reconcile_presidio_with_fascicolo_notification_proof(repo, created["id"], actor="test")
            assert first["ok"] and first["status"] == "PROOF_TO_DEPOSIT", first
            assert repo.recipient_counts(created["id"])["recipients_delivered"] == len(people)
            assert not reconcile_presidio_with_fascicolo_notification_proof(repo, created["id"], actor="test")["changed"]
            # La fonte sostituita non può alimentare un'altra nuova proposta.
            docs[0].hash_sha256 = "f" * 64
            core.conn.execute("UPDATE fascicoli SET documenti_json=? WHERE id=?",
                              (json.dumps([d.to_dict() for d in docs]), fid))
            concludi_transazione(core.conn)
            from web.services.notification_presidia_proof_source import saved_proof_source
            owner = SimpleNamespace(tenant_id=tenant, fascicoli_db_path=anchor)
            assert not saved_proof_source(owner, fid)["shipments"][0]["corrente"]
    finally:
        repo.close()
        registry.close()


def test_matcher_catalogo_pec_cf_e_deposito_distinto():
    from pct.pec_notification_presidio.fascicolo_proof import proof_from_records
    digest = "a" * 64
    common = {"notification_id": "n1", "data": "2026-12-08", "content_sha256": digest}
    documents = [dict(common, document_role=role, id=role)
                 for role in ("notified_act", "relata")]
    person = {"pec_address": "ente@example.test", "fiscal_id": "12345678901",
              "recipient_identity_key": "hash-interno-db"}
    activities = [dict(common, notification_stage=kind, sent_message_id="S1", **person,
                       legal_basis="L. 53/1994") for kind in ("notification_sent", "RAC", "RdAC")]
    options = dict(source_effective_at="2026-12-01", source_message_id="ordine",
                   candidate_documents=[{"content_sha256": digest}], candidate_recipients=[person])
    assert proof_from_records(documents, activities, **options)["complete_proof"]
    assert not proof_from_records(documents, activities, require_deposit=True, **options)
    documents.append(dict(common, id="deposito", document_role="proof_deposit_receipt"))
    assert proof_from_records(documents, activities, require_deposit=True, **options)["proof_deposit_ids"] == ["deposito"]
    # Una ricevuta di un altro invio non è la consegna di S1.
    activities[-1]["sent_message_id"] = "s1"
    assert not proof_from_records(documents, activities, **options)


def test_loader_non_inventa_proprietario_e_non_confonde_guasti_con_assenza(tmp_path):
    import sqlite3
    from pct.pec_notification_presidio.fascicolo_proof import notification_complete_proof
    owner = SimpleNamespace(tenant_id="t", fascicoli_db_path=tmp_path / "mirror.json")
    assert notification_complete_proof(owner, fascicolo_id="F1", source_effective_at="2026-12-01",
                                       source_message_id="ordine")["reason"] == "proprietario_sql_non_risolto"
    assert list(tmp_path.iterdir()) == []
    path = tmp_path / "owner.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE altro(id TEXT)")
    owner.fascicoli_db_path = path
    with pytest.raises(sqlite3.OperationalError):
        notification_complete_proof(owner, fascicolo_id="F1", source_effective_at="2026-12-01",
                                    source_message_id="ordine")
