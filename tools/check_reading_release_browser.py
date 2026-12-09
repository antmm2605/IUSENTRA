#!/usr/bin/env python3
"""Guardrail browser41: Flask nativo, fonti sintetiche e nessun invio PEC.

La prova automatizzata non sostituisce l'accettazione sulla macchina dell'utente.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def _pdf(label: str) -> bytes:
    from reportlab.pdfgen import canvas
    buffer = io.BytesIO()
    document = canvas.Canvas(buffer, invariant=1)
    document.drawString(60, 780, label)
    document.save()
    return buffer.getvalue()


def _register(native, frozen, rows):
    from pct.pec_notification_presidio import (
        NotificationPresidioService, NotificationReceiptEnvelope, PecNotificationReconciler, ReceiptKind,
    )
    first = rows[0]
    notification = frozen["snapshotManifest"]["notificationId"]
    recipients = frozen["deliveryPlan"]["recipients"]
    candidate = NotificationPresidioService(native).create_candidate({
        "fascicolo_id": frozen["fascicoloId"], "source_message_id": first["messageId"],
        "source_effective_at": first["sentAt"], "event_or_order_at": first["sentAt"],
        "source_order_or_event_id": notification, "trigger_type": "EXPLICIT_NOTIFICATION_ORDER",
        "notification_case": "notifica_l53", "rulepack_version": "browser-fixture-only",
        "priority": "P1", "confidence": 1.0, "live_pec_operational_event": True,
        "notification_instance_document_key": notification, "channel": "pec",
        "documents": frozen["documents"],
        "recipients": [{"name": item["name"], "fiscal_id": item["fiscalId"],
                        "pec_address": item["pec"], "required": True} for item in recipients],
    })
    outcome = PecNotificationReconciler(native).process(
        NotificationReceiptEnvelope(
            kind=ReceiptKind.SENT, message_id=first["messageId"], presidio_id=candidate["id"],
            recipient_address=recipients[0]["pec"], recipient_fiscal_id=recipients[0]["fiscalId"],
            occurred_at=first["sentAt"]),
        actor="synthetic-browser")
    return {"presidioId": candidate["id"], "status": outcome["status"]}


def _plan(native, actor, fid, documents, notification, *, confirmed=True):
    from tests.test_local_pec_snapshots import context, result
    from web.services.local_pec_snapshot_runtime import prepare_local_pec_snapshot, confirm_local_pec_snapshot

    value = context(body=documents[0][1])
    value["fascicoloId"] = fid
    value["fascicoloLabel"] = "Originali notificati sintetici"
    for key in ("payload", "resultPayload", "deliveryPlan"):
        value[key]["notificationId"] = notification
    message = value["localMessages"][0]
    message["notificationId"] = notification
    value["attachments"], value["documents"], message["payload"]["attachments"] = [], [], []
    for number, (doc, body) in enumerate(documents):
        digest = hashlib.sha256(body).hexdigest()
        filename = f"atto-{number + 1}.pdf"
        attachment = {
            "id": f"atto-{number + 1}", "documentId": doc.id, "filename": filename,
            "mime_type": "application/pdf", "sha256": digest, "size_bytes": len(body),
            "role": "notified_act", "content_base64": base64.b64encode(body).decode("ascii"),
            "studioTelematicoDisplayName": f"Atto {number + 1} (originale notificato).pdf",
        }
        message["payload"]["attachments"].append(attachment)
        value["attachments"].append({key: val for key, val in attachment.items() if key != "content_base64"})
        value["documents"].append({
            "document_role": "notified_act", "fascicolo_document_id": doc.id,
            "content_sha256": digest, "outer_sha256": digest,
            "original_filename": filename, "document_version": "sha256:" + digest,
        })
    plan = prepare_local_pec_snapshot(native, context=value, actor_id=actor)
    if confirmed:
        sent = result(plan, message_id=f"<{notification}@example.test>")
        sent["sendEvidence"]["notificationId"] = notification
        confirm_local_pec_snapshot(
            native, actor_id=actor, fascicolo_id=fid,
            plan_id=plan["resultPayload"]["snapshotPlanId"],
            plan_sha256=plan["resultPayload"]["snapshotPlanSha256"],
            notification_id=notification, results=[sent],
            register=lambda frozen, rows: _register(native, frozen, rows))
    plan_id = plan["resultPayload"]["snapshotPlanId"]
    return [{
        "snapshotPlanId": plan_id, "snapshotAttachmentId": f"atto-{number + 1}",
        "sha256": hashlib.sha256(body).hexdigest(), "size": len(body),
        "downloadPath": (f"/api/v1/ui/notifiche-legali/originali-notificati/{plan_id}/atto-{number + 1}"
                         f"?fascicolo_id={fid}"),
    } for number, (_, body) in enumerate(documents)]


def _seed(root):
    from flask import g
    from pct.clienti import TipoCliente
    from pct.condivisione import RuoloCondivisione
    from pct.fascicoli import TipoDocumento, TipoFascicolo
    from pct.pec_notification_presidio.repository import NotificationPresidioRepository
    from pct.pec_notification_presidio.local_send_schema import install
    from tests.test_global_search_api import _cfg_web, _crea_utente
    from tests.test_react_shell import _prepara_schema_documentale
    from web.app import create_app
    from web.blueprints import api_v1_react as api
    from web.helpers import get_clienti, get_fascicoli
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

    config = _cfg_web(root)
    config.update(SERVER_NAME=None, SESSION_COOKIE_SECURE=False, SESSION_COOKIE_DOMAIN=None,
                  PREFERRED_URL_SCHEME="http", MULTI_TENANT=False,
                  PEC_AUDIT_DB=str(root / "email" / "pec_audit.sqlite"),
                  NOTIFICATIONS_DB=str(root / "notifications.sqlite"),
                  REGISTRO_LETTURE_DB=str(root / "letture.sqlite"), LOCAL_AI_DB=str(root / "rag.sqlite"))
    app = create_app(config)
    _prepara_schema_documentale(app)
    reader = _crea_utente(app, username="lettore-originali", permessi={"fascicoli.leggi"})
    scope = {}

    @app.after_request
    def observe_native_scope(response):
        if getattr(g, "utente_corrente", None):
            paths = api._notifiche_runtime_paths_for_presidio()
            _, tenant = api._notifiche_tenant_ids_for_presidio()
            scope.update(path=Path(paths["PEC_AUDIT_DB"]).resolve(), tenant=tenant)
        return response

    with app.app_context():
        clients, cases = get_clienti(), get_fascicoli()
        shares = app.extensions["core_runtime"]["get_condivisioni"]()
        populated = clients.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Originali")
        empty = clients.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Vuoto")
        revocable = clients.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Revocabile")
        denied = clients.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Riservato")
        case_map = {
            key: cases.nuovo("Fascicolo sintetico " + key, TipoFascicolo.CIVILE, id_cliente=client.id)
            for key, client in (("populated", populated), ("empty", empty),
                                ("revocable", revocable), ("denied", denied))
        }
        for client in (populated, empty, revocable):
            shares.condividi(client.id, reader.id, reader.username, "Lettore sintetico",
                             RuoloCondivisione.LETTURA, "browser-fixture")
        bodies = [_pdf("Documento sintetico originale uno"), _pdf("Documento sintetico originale due")]
        documents = [
            cases.aggiungi_documento(case_map["populated"].id, nome_file=f"atto-{number + 1}.pdf",
                                     tipo=TipoDocumento.ALTRO, contenuto=body, caricato_da=reader.id)
            for number, body in enumerate(bodies)
        ]
        empty_doc = cases.aggiungi_documento(case_map["empty"].id, nome_file="preparato.pdf",
                                             tipo=TipoDocumento.ALTRO, contenuto=bodies[0])
        hidden_doc = cases.aggiungi_documento(case_map["denied"].id, nome_file="riservato.pdf",
                                              tipo=TipoDocumento.ALTRO, contenuto=bodies[0])
    with app.test_client() as client:
        login = client.post("/login", data={"username": reader.username, "password": "Operatore123!"})
        assert login.status_code == 302
        shell = client.get(f"/fascicoli/{case_map['populated'].id}")
        assert shell.status_code == 200
    assert scope["path"].is_relative_to(root.resolve()), "Verticale PEC fuori dalla fixture"
    native = NotificationPresidioRepository(scope["path"], tenant_id=scope["tenant"])
    with native.connection() as conn:
        install(conn)
    expected = []
    for number in range(28):
        selected = list(zip(documents, bodies)) if number == 0 else [(documents[0], bodies[0])]
        expected.extend(_plan(native, reader.id, case_map["populated"].id, selected, f"sintetica-{number:02}"))
    hidden = _plan(native, reader.id, case_map["denied"].id,
                   [(hidden_doc, bodies[0])], "sintetica-riservata")
    prepared_only = _plan(native, reader.id, case_map["empty"].id,
                          [(empty_doc, bodies[0])], "sintetica-solo-preparata", confirmed=False)
    with app.app_context():
        cases = get_fascicoli()
        for number, doc in enumerate(documents):
            cases.sostituisci_documento(
                case_map["populated"].id, doc.id, nome_file=f"atto-{number + 1}.pdf",
                contenuto=_pdf(f"Revisione successiva non inviata {number + 1}"), caricato_da=reader.id)
    indexed = {}
    for name, count in (("populated", 2), ("empty", 1), ("denied", 1)):
        with app.test_request_context("/", method="POST"):
            summary = build_lex_indexing_summary_payload(
                case_map[name].id, process=True, apply_automations=False, aggiorna_catalogo=False,
                user_context={"skip_permission_check": True, "user_id": reader.id})
            assert summary["ready"] == count, summary
            indexed[name] = summary["ready"]
    return app, native, {
        "cases": {key: case.id for key, case in case_map.items()},
        "user": reader.username, "password": "Operatore123!", "expected": expected,
        "hidden": hidden, "prepared_only": prepared_only, "plan_count": 28,
    }, {"client": revocable.id, "reader": reader, "indexed": indexed}


def _fingerprints(root):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def _snapshot_fingerprints(native):
    with native.connection() as conn:
        rows = conn.execute(
            "SELECT sha256,content,size_bytes FROM pec_local_send_blobs WHERE tenant_id=? ORDER BY sha256",
            (native.tenant_id,)).fetchall()
        return [(str(row[0]), hashlib.sha256(bytes(row[1])).hexdigest(), int(row[2])) for row in rows]


def _browser(app, native, fixture, state, output):
    from pct.condivisione import RuoloCondivisione

    operations = []
    marker_backup = output / "synthetic-schema-before-outage.sqlite"
    process = subprocess.Popen(
        ["node", str(ROOT / "tools/testing/reading_release_browser.mjs"), str(fixture)],
        cwd=ROOT / "frontend", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=(output / "browser-stderr.log").open("w", encoding="utf-8"),
        text=True, start_new_session=True, bufsize=1)
    messages = queue.Queue()

    def receive():
        for line in process.stdout:
            messages.put(line)
        messages.put(None)

    threading.Thread(target=receive, daemon=True).start()
    deadline = time.monotonic() + 220
    try:
        while time.monotonic() < deadline:
            try:
                line = messages.get(timeout=1)
            except queue.Empty:
                if process.poll() is not None:
                    break
                continue
            if line is None:
                break
            if not line.startswith("FIXTURE_ACTION="):
                print(line.rstrip(), flush=True)
                continue
            command = json.loads(line.partition("=")[2])
            action = command["action"]
            if action in ("revoke", "restore"):
                with app.app_context():
                    shares = app.extensions["core_runtime"]["get_condivisioni"]()
                    if action == "revoke":
                        assert shares.revoca(state["client"], state["reader"].id)
                    else:
                        user = state["reader"]
                        shares.condividi(state["client"], user.id, user.username, "Lettore sintetico",
                                         RuoloCondivisione.LETTURA, "browser-fixture")
            elif action == "schema-unavailable":
                with sqlite3.connect(native.db_path) as source, sqlite3.connect(marker_backup) as backup:
                    source.backup(backup)
                assert marker_backup.is_file() and marker_backup.stat().st_size > 0
                with native.connection() as conn:
                    assert conn.execute("SELECT version FROM pec_local_send_schema WHERE singleton=1").fetchone()
                    conn.execute("DELETE FROM pec_local_send_schema WHERE singleton=1")
            elif action == "schema-restore":
                with native.connection() as conn:
                    conn.execute("INSERT INTO pec_local_send_schema(singleton,version) VALUES(1,1)")
            else:
                raise ValueError("Azione di fixture non ammessa: " + str(action))
            operations.append(action)
            process.stdin.write(json.dumps({"id": command["id"], "ok": True}) + "\n")
            process.stdin.flush()
        if process.poll() is None:
            process.wait(timeout=max(1, deadline - time.monotonic()))
    except BaseException:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
        raise
    return process.returncode, operations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "artifacts/reading-release/browser")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    report = {"schema_version": 1, "synthetic_only": True, "business_api_mocked": False,
              "server": "http://127.0.0.1:8080", "github_sha": os.getenv("GITHUB_SHA", ""),
              "user_machine_acceptance": "non verificato su macchina reale", "ok": False, "passed": False}
    guard = {"active": False, "paths": set(), "attempts": []}

    def no_original_access(event, arguments):
        if event != "open" or not guard["active"] or not arguments:
            return
        path = arguments[0]
        if isinstance(path, (str, bytes, os.PathLike)):
            resolved = str(Path(os.fsdecode(path)).resolve())
            if resolved in guard["paths"]:
                guard["attempts"].append(resolved)
                raise AssertionError("GET/browser ha tentato di riaprire un originale sintetico")

    sys.addaudithook(no_original_access)
    try:
        manifest = ROOT / "web/static/react/.vite/manifest.json"
        report["react_manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory(prefix="iusentra-reading-browser-") as folder:
            root = Path(folder).resolve()
            os.environ["PCT_DATA_ROOT"] = str(root)
            os.environ["PCT_TENANTS_REGISTRY"] = str(root / "tenants.json")
            os.environ["PCT_LOCAL_AI_AUTO_BOOTSTRAP"] = "0"
            app, native, fixture_data, state = _seed(root)
            from tools.testing.reading_qualification_fixture import browser_qualification_seed
            fixture_data["qualification"] = browser_qualification_seed(app, root)
            originals = Path(app.config["FASCICOLI_DOCS"])
            before, immutable_before = _fingerprints(originals), _snapshot_fingerprints(native)
            guard["paths"] = set(before)
            fixture = root / "browser-fixture.json"
            fixture.write_text(json.dumps({**fixture_data, "base_url": report["server"],
                                           "output_dir": str(output)}), encoding="utf-8")
            from werkzeug.serving import make_server
            server = make_server("127.0.0.1", 8080, app, threaded=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            guard["active"] = True
            try:
                code, actions = _browser(app, native, fixture, state, output)
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
                guard["active"] = False
            after, immutable_after = _fingerprints(originals), _snapshot_fingerprints(native)
            native.close()
            receipt = json.loads((output / "browser.json").read_text(encoding="utf-8"))
            report.update(browser_exit=code, browser=receipt, fixture_actions=actions,
                          originals_unchanged=before == after, original_open_attempts=guard["attempts"],
                          original_files_checked=len(before), snapshot_blobs_unchanged=immutable_before == immutable_after,
                          snapshot_blobs_checked=len(immutable_before), native_index_ready=state["indexed"])
            report["passed"] = (code == 0 and receipt.get("passed") is True and before == after
                                and immutable_before == immutable_after and not guard["attempts"])
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["original_open_attempts"] = guard["attempts"]
    finally:
        guard["active"] = False
    report["ok"] = report["passed"]
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("READING_RELEASE_BROWSER_RECEIPT=" + json.dumps(report, sort_keys=True), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
