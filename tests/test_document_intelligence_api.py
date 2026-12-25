import io
import zipfile
from pathlib import Path
from email.message import EmailMessage

from pct.document_intelligence.extraction import ExtractionResult, extract_text_from_document
from pct.document_intelligence.indexer import build_lex_indexing_summary
from pct.document_intelligence.models import DocumentAIPageText, DocumentAIRecord, utc_now
from pct.document_intelligence.sources import source_from_uploaded_document
from pct.document_intelligence.security import DocumentAIPermissionDenied
from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
from tests.test_applicazioni import _cfg_web, _crea_operatore, _login
from tests.test_react_shell import _prepara_schema_documentale
from web.app import create_app


def _app(tmp_path: Path):
    cfg = _cfg_web(tmp_path)
    app = create_app(cfg)
    _crea_operatore(app)
    # La consultazione dei documenti legge il catalogo SQL dello studio, preparato prima in modo governato
    # (web/services/studio_readonly.py): l'archivio solo JSON non basta più.
    _prepara_schema_documentale(app)
    return app


def _crea_fascicolo(app) -> str:
    # Si crea con l'archivio dello studio configurato nell'app (catalogo SQL), lo stesso che la consultazione legge.
    from web.helpers import get_fascicoli

    with app.app_context():
        return get_fascicoli().nuovo("Fascicolo Documenti AI", TipoFascicolo.CIVILE, nome_cliente="Cliente Test").id


def _aggiungi_documento(app, fascicolo_id: str, nome: str, tipo, dati: bytes):
    # Il documento entra dall'archivio dello studio dell'app, come in produzione.
    from web.helpers import get_fascicoli

    with app.app_context():
        return get_fascicoli().aggiungi_documento(fascicolo_id, nome, tipo, dati)


def _patch_extraction(monkeypatch, text: str = "Il documento contiene una clausola importante."):
    monkeypatch.setattr(
        "pct.document_intelligence.service.extract_text_from_document",
        lambda *_args: ExtractionResult(
            ok=True,
            text=text,
            pages=[DocumentAIPageText(page_number=1, text=text)],
            extraction_engine="test-engine",
        ),
    )


def _walk_strings(payload):
    if isinstance(payload, dict):
        for value in payload.values():
            yield from _walk_strings(value)
    elif isinstance(payload, list):
        for value in payload:
            yield from _walk_strings(value)
    elif isinstance(payload, str):
        yield payload


def test_document_ai_api_lista_mock_fallback_false(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        response = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["mock_fallback"] is False
    assert payload["documents"] == []
    assert payload["capabilities"]["generate_docx"] is False


def test_document_ai_api_stato_indicizzazione_lex(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        response = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/lex-indexing")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["mock_fallback"] is False
    assert payload["lex_indexing"]["total_documents"] == 0
    assert payload["lex_indexing"]["status"] == "ready"
    assert payload["lex_indexing"]["warnings"] == []


def test_catalogazione_documentale_sql_api_esegue_pipeline_e_revisione(tmp_path: Path, monkeypatch):
    _patch_extraction(monkeypatch, "RICORSO introduttivo con conclusioni e istanza di fissazione.")
    app = create_app({**_cfg_web(tmp_path), "STORAGE_MODE_DEFAULT": "SQLITE"})
    _crea_operatore(app)
    # Predisposizione esplicita: il caso controllato appartiene al backend SQL,
    # non a un JSON che la prima GET dovrebbe migrare implicitamente.
    from web.services.storage_runtime import get_request_studio_db
    from pct.document_intelligence.preparation import prepare_document_ai_schema
    with app.app_context():
        studio_db = get_request_studio_db(app.config["FASCICOLI_DB"])
        prepare_document_ai_schema(studio_db, app.config["FASCICOLI_DB"], backup_dir=tmp_path / 'backup')
    fascicoli = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
        studio_db=studio_db,
    )
    fascicolo = fascicoli.nuovo("Fascicolo catalogazione SQL", TipoFascicolo.CIVILE, nome_cliente="Cliente Test")
    fascicoli.aggiorna(
        fascicolo.id,
        profilo_deposito={
            "area": "Civile",
            "branca": "Civile ordinario",
            "sottobranca": "Introduttivi e difensivi",
            "rito": "Ordinario",
            "canale_telematico": "PCT",
        },
    )
    document = fascicoli.aggiungi_documento(
        fascicolo.id,
        "ricorso-introduttivo.pdf",
        TipoDocumento.RICORSO,
        b"%PDF-1.4\nricorso introduttivo\n%%EOF",
    )

    with app.test_client() as client:
        _login(client)
        initial = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/catalogazione-documentale")
        updated = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/catalogazione-documentale/aggiorna")
        reviewed = client.post(
            f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti-ai/{document.id}/catalogazione-documentale/revisione",
            json={"status": "confirmed", "evidence_acknowledged": True},
        )
        from web.blueprints import api_v1_documenti_ai as documenti_ai_api
        original_lex_indexing = documenti_ai_api.build_lex_indexing_summary_payload
        lex_process_flags: list[bool] = []

        def track_lex_indexing(*args, **kwargs):
            lex_process_flags.append(bool(kwargs.get("process")))
            return original_lex_indexing(*args, **kwargs)

        monkeypatch.setattr(documenti_ai_api, "build_lex_indexing_summary_payload", track_lex_indexing)
        repeated = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/catalogazione-documentale/aggiorna")

    assert initial.status_code == 200
    assert initial.get_json()["summary"]["waiting_for_index"] == 1
    assert updated.status_code == 200
    updated_payload = updated.get_json()
    #  Il documento entra in catalogo durante l'indicizzazione della stessa
    #  chiamata, quindi il passaggio di catalogazione lo trova gia' aggiornato
    #  e lo conta in `skipped_current`, non in `processed`. Verificare
    #  `processed` significherebbe presidiare un contatore interno invece del
    #  risultato: qui si controlla che l'atto risulti davvero catalogato e in
    #  attesa di conferma, che e' cio' che vede lo studio.
    assert updated_payload["summary"]["source_documents"] == 1
    # Direttiva del 10/11/2026 (pct/document_intelligence/certezza_lettura.py): riconosciuto dal contenuto con
    # affidabilità pari o superiore alla soglia, l'atto è catalogato in automatico, senza conferma chiesta.
    assert updated_payload["summary"]["catalogued"] == 1
    assert updated_payload["summary"]["proposed"] == 0
    assert updated_payload["summary"]["waiting_for_index"] == 0
    assert updated_payload["summary"]["errors"] == 0
    assignment = updated_payload["documents"][0]["assignment"]
    assert assignment["profile_id"] == "CIV-PCT"
    assert assignment["status"] == "catalogued"
    assert assignment["document_id"] == document.id
    assert reviewed.status_code == 200
    assert reviewed.get_json()["assignment"]["status"] == "confirmed"
    assert repeated.status_code == 200
    assert repeated.get_json()["summary"]["total"] == 1
    #  L'aggiornamento ripetuto costruisce il riepilogo dell'indicizzazione,
    #  che serve al payload qui sotto, ma non deve rileggere i documenti: cio'
    #  che conta e' che nessuna chiamata arrivi con process=True.
    assert lex_process_flags, "il riepilogo dell'indicizzazione non e' stato costruito"
    assert not any(lex_process_flags), "un aggiornamento ripetuto non deve rielaborare i documenti"
    assert repeated.get_json()["lex_indexing"]["ready"] == 1


def test_document_ai_api_indicizza_file_anomalo_gia_acquisito_con_best_effort(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)
    _aggiungi_documento(
        app,
        fascicolo_id,
        "allegato.exe",
        TipoDocumento.ALTRO,
        b"Documento gia acquisito nel fascicolo con termine udienza e scadenza da presidiare.",
    )

    with app.test_client() as client:
        _login(client)
        response = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/lex-indexing/aggiorna")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["lex_indexing"]["status"] == "ready"
    assert payload["lex_indexing"]["ready"] == 1
    assert payload["lex_indexing"]["errors"] == 0
    assert not any("formato non supportato" in warning.lower() for warning in payload["lex_indexing"]["warnings"])


def test_document_ai_api_indicizza_pdf_p7m_automaticamente_e_una_sola_volta(tmp_path: Path, monkeypatch):
    _patch_extraction(monkeypatch, "Provvedimento leggibile da PDF firmato.")
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)
    _aggiungi_documento(app, fascicolo_id, "Documento_33584995.pdf.p7m", TipoDocumento.ALTRO, b"%PDF-1.4\nprovvedimento")

    with app.test_client() as client:
        _login(client)
        # La lettura del GET non indicizza (nessuna lettura nella richiesta, registro
        # delle letture): indicizza l'aggiornamento, poi lo stato resta stabile.
        first = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/lex-indexing/aggiorna")
        second = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/lex-indexing")
        documents = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai")

    assert first.status_code == 200
    assert first.get_json()["lex_indexing"]["ready"] == 1
    assert first.get_json()["lex_indexing"]["errors"] == 0
    assert second.get_json()["lex_indexing"]["ready"] == 1
    indexed = documents.get_json()["documents"]
    assert len(indexed) == 1
    assert indexed[0]["original_filename"] == "Documento_33584995.pdf.p7m"


def test_lex_summary_preferisce_record_ready_a_vecchi_errori_stesso_hash():
    content = b"%PDF-1.4\natto"
    source = source_from_uploaded_document(
        tenant_id="tenant-a",
        fascicolo_id="fas-1",
        document_id="doc-fasc",
        filename="ScrittiDifensivi_29334341.pdf.p7m",
        content=content,
        source_type="documenti_fascicolo",
    )
    base = {
        "tenant_id": "tenant-a",
        "fascicolo_id": "fas-1",
        "original_filename": source.filename,
        "safe_filename": source.safe_filename,
        "file_type": source.file_type,
        "mime_type": source.mime_type or "application/pdf",
        "size_bytes": source.size_bytes,
        "sha256": source.sha256,
        "current_version_id": "ver-1",
        "page_count": 1,
        "created_by": "test",
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    records = [
        DocumentAIRecord(id="old-error", status="error", **base),
        DocumentAIRecord(id="new-ready", status="ready", **base),
    ]

    summary = build_lex_indexing_summary(sources=[source], records=records)

    assert summary.ready == 1
    assert summary.errors == 0
    assert summary.warnings == []


def test_document_ai_api_upload_validazioni(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        missing = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/upload")
        forbidden = client.post(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/upload",
            data={"file": (io.BytesIO(b"bad"), "malware.exe")},
            content_type="multipart/form-data",
        )

    assert missing.status_code == 400
    assert missing.get_json()["code"] == "validation_error"
    assert forbidden.status_code == 400


def test_document_ai_api_upload_testo_e_ricerca(tmp_path: Path, monkeypatch):
    _patch_extraction(monkeypatch)
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        upload = client.post(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/upload",
            data={"file": (io.BytesIO(b"docx-content"), "atto.docx")},
            content_type="multipart/form-data",
        )
        upload_payload = upload.get_json()
        document_id = upload_payload["document"]["id"]
        detail = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/{document_id}")
        text = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/{document_id}/testo")
        search = client.post(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/{document_id}/cerca",
            json={"query": "clausola", "max_results": 20},
        )

    assert upload.status_code == 201
    assert upload_payload["mock_fallback"] is False
    assert upload_payload["document"]["status"] == "ready"
    assert upload_payload["version"]["version_number"] == 1
    assert upload_payload["extraction"]["status"] == "completed"
    assert detail.status_code == 200
    assert detail.get_json()["versions"][0]["source"] == "upload"
    assert text.status_code == 200
    assert text.get_json()["status"] == "ready"
    assert search.status_code == 200
    assert search.get_json()["results"][0]["page_number"] == 1
    assert not any(str(tmp_path) in value for value in _walk_strings(upload_payload))


def test_document_ai_api_upload_txt_ed_eml_indicizzabili(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        txt_upload = client.post(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/upload",
            data={"file": (io.BytesIO("Nota interna per Lex".encode("utf-8")), "nota.txt")},
            content_type="multipart/form-data",
        )
        eml_upload = client.post(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/upload",
            data={
                "file": (
                    io.BytesIO(b"Subject: PEC prova\r\nFrom: cancelleria@example.test\r\n\r\nCorpo messaggio"),
                    "ricevuta.eml",
                )
            },
            content_type="multipart/form-data",
        )
        txt_text = client.get(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/{txt_upload.get_json()['document']['id']}/testo"
        )
        eml_text = client.get(
            f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/{eml_upload.get_json()['document']['id']}/testo"
        )

    assert txt_upload.status_code == 201
    assert eml_upload.status_code == 201
    assert txt_upload.get_json()["document"]["file_type"] == "txt"
    assert eml_upload.get_json()["document"]["file_type"] == "eml"
    assert "Nota interna per Lex" in txt_text.get_json()["text"]
    assert "PEC prova" in eml_text.get_json()["text"]


def test_document_ai_extraction_legge_pm7_zip_e_allegati_pec():
    pm7 = extract_text_from_document(
        b"Atto di opposizione leggibile da file firmato anomalo.",
        "atto_opposizione.pdf.pm7",
        "pdf",
    )
    assert pm7.ok
    assert "opposizione leggibile" in pm7.text
    assert pm7.extraction_engine.startswith("cades:")

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("ricorso.txt", "Ricorso con termine processuale da presidiare.")
    zipped = extract_text_from_document(zip_buffer.getvalue(), "ricorso.pdf.zip", "zip")
    assert zipped.ok
    assert "termine processuale" in zipped.text

    message = EmailMessage()
    message["Subject"] = "PEC con allegato zip"
    message["From"] = "cancelleria@example.test"
    message["To"] = "studio@example.test"
    message.set_content("Comunicazione con allegato compresso.")
    message.add_attachment(
        zip_buffer.getvalue(),
        maintype="application",
        subtype="zip",
        filename="allegato.pdf.zip",
    )
    eml = extract_text_from_document(message.as_bytes(), "messaggio.eml", "eml")
    assert eml.ok
    assert "PEC con allegato zip" in eml.text
    assert "Ricorso con termine processuale" in eml.text


def test_document_ai_api_documento_inesistente_e_query_vuota(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    with app.test_client() as client:
        _login(client)
        detail = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/missing")
        search = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai/missing/cerca", json={"query": ""})

    assert detail.status_code == 404
    assert detail.get_json()["code"] == "not_found"
    assert search.status_code == 400
    assert search.get_json()["mock_fallback"] is False


def test_document_ai_api_blocca_fascicolo_di_altro_tenant_prima_di_indicizzare(tmp_path: Path):
    from pct.tenant import GestioneTenant
    from tests.test_web_bootstrap import _cfg_web as _cfg_web_multi, _write_studio_config
    from web.services.tenant_legacy_bootstrap import bootstrap_legacy_tenant_runtime_data

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app({**_cfg_web_multi(tmp_path), "MULTI_TENANT": True, "STORAGE_MODE_DEFAULT": "JSON"})
    manager = GestioneTenant(app.config["TENANTS_REGISTRY"])
    studio_a = manager.crea("Studio Documenti A", "studio-documenti-a")
    studio_b = manager.crea("Studio Documenti B", "studio-documenti-b")
    manager.aggiorna(studio_a.slug, api_key="documenti-a-key")
    manager.aggiorna(studio_b.slug, api_key="documenti-b-key")
    bootstrap_legacy_tenant_runtime_data(app, tenant_slug=studio_a.slug)
    bootstrap_legacy_tenant_runtime_data(app, tenant_slug=studio_b.slug)

    paths_b = manager.percorsi_dati(studio_b.slug, reconcile_aliases=False)
    fascicoli_b = GestioneFascicoli(
        db_path=paths_b["FASCICOLI_DB"],
        documents_dir=paths_b["FASCICOLI_DOCS"],
        archive_dir=paths_b["FASCICOLI_ARCH"],
    )
    fascicolo_b = fascicoli_b.nuovo(
        "Fascicolo documenti solo Studio B",
        TipoFascicolo.CIVILE,
        nome_cliente="Cliente Studio B",
    )
    fascicoli_b.aggiungi_documento(
        fascicolo_b.id,
        "memoria-studio-b.txt",
        TipoDocumento.ATTO_GIUDIZIARIO,
        "Documento riservato dello Studio B.".encode("utf-8"),
    )

    headers_a = {"X-API-Key": "documenti-a-key", "X-Tenant-Slug": studio_a.slug}
    headers_b = {"X-API-Key": "documenti-b-key", "X-Tenant-Slug": studio_b.slug}

    with app.test_client() as client:
        lista_cross = client.get(f"/api/v1/ui/fascicoli/{fascicolo_b.id}/documenti-ai", headers=headers_a)
        stato_cross = client.get(f"/api/v1/ui/fascicoli/{fascicolo_b.id}/lex-indexing", headers=headers_a)
        aggiorna_cross = client.post(f"/api/v1/ui/fascicoli/{fascicolo_b.id}/lex-indexing/aggiorna", headers=headers_a)
        lista_owner = client.get(f"/api/v1/ui/fascicoli/{fascicolo_b.id}/documenti-ai", headers=headers_b)
        stato_owner = client.post(f"/api/v1/ui/fascicoli/{fascicolo_b.id}/lex-indexing/aggiorna", headers=headers_b)

    for response in (lista_cross, stato_cross, aggiorna_cross):
        assert response.status_code == 404
        payload = response.get_json()
        assert payload["mock_fallback"] is False
        assert payload["code"] == "not_found"

    assert lista_owner.status_code == 200
    assert lista_owner.get_json()["documents"] == []
    assert stato_owner.status_code == 200
    assert stato_owner.get_json()["lex_indexing"]["ready"] == 1


def test_document_ai_api_permesso_negato_restituisce_403(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    fascicolo_id = _crea_fascicolo(app)

    def denied(*_args, **_kwargs):
        raise DocumentAIPermissionDenied("Operazione non autorizzata")

    monkeypatch.setattr(
        "pct.document_intelligence.service.DocumentAIService.list_fascicolo_documents",
        denied,
    )

    with app.test_client() as client:
        _login(client)
        response = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/documenti-ai")

    assert response.status_code == 403
    assert response.get_json()["code"] == "permission_denied"


def test_document_ai_blueprint_registrato(tmp_path: Path):
    app = _app(tmp_path)
    assert "api_v1_documenti_ai" in app.blueprints
