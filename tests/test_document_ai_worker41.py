"""Ingresso reale del worker presidi: indice nativo e originali sintetici contati."""
from pathlib import Path

from pct.fascicoli_osservatori import registra_osservatore, rimuovi_osservatore
from tests.test_archivio_letture_runtime import _app, _seed, _fascicolo, _pdf
from tests.test_archivio_letture_turni import _registro, _turno
from tests.test_document_ai_controller41 import trace_reads


def _solo_consumer_isolati(monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    for name in ("_consegna_ai_presidi", "_aggiorna_catalogo_sql", "_allinea_ocr",
                 "_norme_citate", "_proposte_definizione", "_analisi_economica_sentenze"):
        monkeypatch.setattr(runtime, name, lambda *a, **k: {})
    monkeypatch.setattr(runtime, "_allinea_obblighi_notifica", lambda *a, **k: ({}, []))
    monkeypatch.setattr(runtime, "_prepara_lettura", lambda *a, **k: True)
    monkeypatch.setattr(runtime, "_riallinea_notifiche_del_fascicolo", lambda *a, **k: {"ok": True})
    monkeypatch.setattr("web.services.discordanze_letture_runtime.verifica_discordanze_fascicolo", lambda *a, **k: {})
    monkeypatch.setattr("web.services.fascicolo_lettura_verifiche.esegui_verifiche", lambda *a, **k: {})


def test_primo_evento_presidi_usa_indice_vero_due_zero_uno_zero(tmp_path, monkeypatch):
    from web.services import archivio_letture_runtime as runtime
    from web.services.registro_letture_osservatore import osservatore_documenti
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload
    from pct.document_crypto import encrypt_doc

    app = _app(tmp_path)
    fid, changed, unchanged = _seed(app)
    _solo_consumer_isolati(monkeypatch)
    monkeypatch.setattr(runtime, "OGGETTI_PER_GIRO", 10)
    registry, tenant = _registro(app)
    with app.app_context():
        manager = app.extensions["core_runtime"]["get_fascicoli"]()
        files = {doc.id: Path(manager.documents_dir) / doc.percorso
                 for doc in _fascicolo(app, fid).documenti}
    calls = trace_reads(monkeypatch, files.values())

    def turn():
        registry.accoda_evento(tenant, fid, presidi=True)
        _turno(app, fid)
        state = registry.esito_evento(tenant, fid)
        assert state["stato"] == "idle" and not state["last_error"], state

    turn()
    assert sorted(calls) == sorted(path.name for path in files.values())
    assert len(registry.letture(tenant, fid, lettore="indice_documentale")) == 2
    assert all(item.stato == "letto" for item in registry.letture(tenant, fid, lettore="indice_documentale"))
    calls.clear()
    monkeypatch.setattr("pct.document_intelligence.pdf_inspector_engine.ENGINE_VERSION", "motore-successivo")
    turn()
    assert calls == []
    rimuovi_osservatore(osservatore_documenti)
    try:
        with app.app_context():
            manager.sostituisci_documento(
                fid, changed, "decreto.pdf",
                encrypt_doc(_pdf(["TRIBUNALE DI TORINO R.G. 777/2026",
                                  "Il Giudice rinvia l'udienza al 20/01/2027 alle ore 10:00.",
                                  "Si comunichi alle parti costituite a cura della cancelleria."])),
                caricato_da="Collaudo sintetico")
            files[changed] = Path(manager.documents_dir) / next(
                doc.percorso for doc in _fascicolo(app, fid).documenti if doc.id == changed)
    finally:
        registra_osservatore(osservatore_documenti)
    calls.clear()
    calls = trace_reads(monkeypatch, files.values())
    turn()
    assert calls == [files[changed].name] and files[unchanged].name not in calls
    calls.clear()
    turn()
    assert calls == []
    with app.test_request_context("/indice"):
        summary = build_lex_indexing_summary_payload(
            fid, process=False, user_context={"skip_permission_check": True, "user_id": "test"})
    assert summary["ready"] == 2 and summary["errors"] == 0


def test_summary_consultivo_reale_non_crea_schema_non_legge_originali(tmp_path, monkeypatch):
    from web.services import document_intelligence_runtime as runtime, storage_runtime
    from pct.document_intelligence.repository import DocumentAIRepository
    app = _app(tmp_path)
    fid, _, _ = _seed(app)
    with app.test_request_context("/indicizza", method="POST"):
        assert runtime.build_lex_indexing_summary_payload(
            fid, process=True, apply_automations=False, aggiorna_catalogo=False,
            user_context={"skip_permission_check": True, "user_id": "test"})["ready"] == 2

    def forbidden(*args, **kwargs):
        raise AssertionError("Consultazione ha aperto un originale o un repository scrivibile")

    original = Path.read_bytes
    with app.app_context():
        manager = app.extensions["core_runtime"]["get_fascicoli"]()
        originals = {Path(manager.documents_dir).joinpath(doc.percorso).resolve()
                     for doc in _fascicolo(app, fid).documenti}
    monkeypatch.setattr(runtime, "get_fascicoli", forbidden)
    monkeypatch.setattr(runtime, "get_request_studio_db", forbidden)
    monkeypatch.setattr(storage_runtime, "get_request_studio_db", forbidden)
    monkeypatch.setattr(DocumentAIRepository, "_ensure_sql_schema", forbidden)
    def no_original(path):
        if path.resolve() in originals:
            forbidden()
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", no_original)
    with app.test_request_context("/indice", method="GET"):
        summary = runtime.build_lex_indexing_summary_payload(
            fid, process=False, registra_se_pronto=True,
            user_context={"skip_permission_check": True, "user_id": "test"})
    assert summary["ready"] == 2 and summary["errors"] == 0
