from __future__ import annotations

import io
from pathlib import Path

from pct.fascicoli import TipoDocumento, TipoFascicolo
from tests.test_applicazioni import _crea_operatore, _login
from tests.test_web_bootstrap import _cfg_web, _write_studio_config
from web.app import create_app
from web.helpers import get_fascicoli


def _app(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    app.config["API_KEY"] = "react-editor-test-key"
    return app


def _seed_documento_editabile(app):
    with app.test_request_context("/"):
        core_loader = (app.extensions.get("core_runtime") or {}).get("get_fascicoli")
        fascicoli = core_loader() if callable(core_loader) else get_fascicoli()
        fascicolo = fascicoli.nuovo(
            "Opposizione a decreto ingiuntivo",
            TipoFascicolo.CIVILE,
            nome_cliente="Cliente Reale",
            tribunale="Tribunale di Palmi",
            numero_rg="1025/2026",
        )
        documento = fascicoli.aggiungi_documento(
            fascicolo.id,
            "bozza_comparsa.txt",
            TipoDocumento.ATTO_GIUDIZIARIO,
            b"Comparsa di costituzione\nConclusioni",
            note="Bozza redazionale",
            tags=["bozza", "atto"],
            caricato_da="operatore",
        )
    return fascicolo, documento


def _seed_documento_pdf(app):
    with app.test_request_context("/"):
        core_loader = (app.extensions.get("core_runtime") or {}).get("get_fascicoli")
        fascicoli = core_loader() if callable(core_loader) else get_fascicoli()
        fascicolo = fascicoli.nuovo(
            "Ricorso per cassazione",
            TipoFascicolo.CIVILE,
            nome_cliente="Cliente Reale",
            tribunale="Corte Suprema di Cassazione",
            numero_rg="14732/2025",
        )
        documento = fascicoli.aggiungi_documento(
            fascicolo.id,
            "sentenza_cassazione.pdf",
            TipoDocumento.SENTENZA,
            b"%PDF-1.4\n% test\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF",
            note="Documento PDF originale",
            tags=["sentenza"],
            caricato_da="operatore",
            # Senza provenienza il PDF resta in sola consultazione, ed e'
            # giusto cosi': la modifica e' riservata a quelli dello studio.
            # Un documento di prova che non la dichiara non prova niente.
            fonte_documento="CARICAMENTO_STUDIO",
        )
    return fascicolo, documento


def _pdf_valido_testo(testo: str = "Documento PDF originale") -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.drawString(72, 760, testo)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _seed_documento_pdf_valido(app):
    with app.test_request_context("/"):
        core_loader = (app.extensions.get("core_runtime") or {}).get("get_fascicoli")
        fascicoli = core_loader() if callable(core_loader) else get_fascicoli()
        fascicolo = fascicoli.nuovo(
            "Ricorso PDF modificabile",
            TipoFascicolo.CIVILE,
            nome_cliente="Cliente Reale",
            tribunale="Tribunale di Palmi",
            numero_rg="811/2026",
        )
        documento = fascicoli.aggiungi_documento(
            fascicolo.id,
            "ricorso_originale.pdf",
            TipoDocumento.ATTO_GIUDIZIARIO,
            _pdf_valido_testo(),
            note="PDF originale valido",
            tags=["atto"],
            caricato_da="operatore",
            fonte_documento="CARICAMENTO_STUDIO",
        )
    return fascicolo, documento


def _seed_documento_eml(app):
    raw = (
        b"From: Cancelleria <cancelleria@example.test>\r\n"
        b"To: Studio <studio@example.test>\r\n"
        b"Subject: Comunicazione fascicolo\r\n"
        b"Date: Mon, 25 May 2026 16:12:00 +0200\r\n"
        b"Message-ID: <pec-test@example.test>\r\n"
        b"MIME-Version: 1.0\r\n"
        b"Content-Type: multipart/mixed; boundary=\"iusentra\"\r\n"
        b"\r\n--iusentra\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\nTesto della comunicazione PEC.\r\n"
        b"--iusentra\r\n"
        b"Content-Type: text/plain; name=\"allegato.txt\"\r\n"
        b"Content-Disposition: attachment; filename=\"allegato.txt\"\r\n"
        b"\r\nAllegato testuale.\r\n"
        b"--iusentra--\r\n"
    )
    with app.test_request_context("/"):
        core_loader = (app.extensions.get("core_runtime") or {}).get("get_fascicoli")
        fascicoli = core_loader() if callable(core_loader) else get_fascicoli()
        fascicolo = fascicoli.nuovo(
            "Comunicazione PEC",
            TipoFascicolo.CIVILE,
            nome_cliente="Cliente Reale",
            tribunale="Tribunale di Palmi",
            numero_rg="3441/2025",
        )
        documento = fascicoli.aggiungi_documento(
            fascicolo.id,
            "pec_comunicazione.eml",
            TipoDocumento.COMUNICAZIONE,
            raw,
            note="Messaggio PEC",
            tags=["pec"],
            caricato_da="operatore",
        )
    return fascicolo, documento


def test_editor_documento_route_profonda_serve_shell_react(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_editabile(app)

    with app.test_client() as client:
        _login(client)
        response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/editor")

    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="iusentra-react-bootstrap"' in html
    assert "/static/react/" in html
    assert "https://esm.sh/@tiptap" not in html


def test_editor_documento_payload_react_usa_dati_reali(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_editabile(app)

    with app.test_client() as client:
        _login(client)
        response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti/{documento.id}/editor")

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["contracts"]["mock_fallback"] is False
    assert payload["contracts"]["writes"] == "operational_routes"
    assert payload["fascicolo"]["id"] == fascicolo.id
    assert payload["fascicolo"]["client"] == "Cliente Reale"
    assert payload["document"]["id"] == documento.id
    assert payload["document"]["name"] == "bozza_comparsa.txt"
    assert payload["document"]["editable"] is True
    assert payload["endpoints"]["loadHtml"] == f"/api/editor/{fascicolo.id}/{documento.id}/html"
    assert payload["endpoints"]["save"] == f"/api/editor/{fascicolo.id}/{documento.id}/salva"
    assert payload["endpoints"]["importFile"] == f"/api/editor/{fascicolo.id}/{documento.id}/importa"
    assert ".docx" in payload["capabilities"]["formats"]
    assert ".pdf" in payload["capabilities"]["formats"]
    assert payload["editorAI"]["enabled"] is True
    assert payload["editorAI"]["bootstrap"] == f"/api/v1/ui/fascicoli/{fascicolo.id}/editor-ai/bootstrap"
    assert payload["editorAI"]["generate"] == f"/api/v1/ui/fascicoli/{fascicolo.id}/editor-ai/genera"


def test_editor_documento_payload_pdf_usa_anteprima_nativa(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_pdf(app)

    with app.test_client() as client:
        _login(client)
        response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti/{documento.id}/editor")

    payload = response.get_json()
    assert response.status_code == 200
    assert payload["document"]["name"] == "sentenza_cassazione.pdf"
    assert payload["document"]["editable"] is False
    assert payload["document"]["pdfOverlayAllowed"] is True
    assert "Modifica PDF sicura" in payload["document"]["lockedReason"]
    assert payload["document"]["actions"]["preview"] == f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/visualizza"
    assert payload["warnings"] == []


def test_editor_pdf_non_viene_salvato_ricostruendolo_da_html(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_pdf(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/salva",
            json={"html": "<h1>Testo riscritto dall'editor</h1>"},
        )

    payload = response.get_json()
    assert response.status_code == 409
    assert payload["ok"] is False
    assert "non lo ricostruisce" in payload["errore"]


def test_rtf_nega_export_senza_permesso_di_lettura(tmp_path: Path, monkeypatch):
    from pct.editor_ai.validators import EditorAIPermissionDenied

    app = _app(tmp_path)
    fascicolo, documento = _seed_documento_editabile(app)

    def nega(_context):
        raise EditorAIPermissionDenied()

    monkeypatch.setattr("pct.editor_ai.validators.assert_user_can_read", nega)
    with app.test_client() as client:
        _crea_operatore(app)
        _login(client)
        risposta = client.post(f"/api/editor/{fascicolo.id}/{documento.id}/rtf", json={"html": "<p>Prova</p>"})
    assert risposta.status_code == 403
    assert risposta.get_json()["errore"] == "Operazione non autorizzata."


def test_export_editor_non_aggiunge_carta_intestata_non_presente(tmp_path: Path, monkeypatch):
    from docx import Document

    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_editabile(app)
    from pct.editor_export import esporta_documento_editor as esporta_reale
    conversioni = []

    def vietato(*args, **kwargs):
        raise AssertionError("L'export non deve inserire il timbro dello studio")

    def esporta(html, *, formato, titolo, **kwargs):
        assert not kwargs.get("studio_timbro")
        conversioni.append(formato)
        if formato == "docx":
            return esporta_reale(html, formato=formato, titolo=titolo, **kwargs)
        return b"documento controllato"

    monkeypatch.setattr("pct.studio_timbro.build_studio_timbro", vietato)
    monkeypatch.setattr("pct.editor_export.esporta_documento_editor", esporta)
    with app.test_client() as client:
        _login(client)
        url = f"/api/editor/{fascicolo.id}/{documento.id}"
        word = client.post(url + "/docx", json={"html": "<p>Contenuto controllato</p>"})
        assert word.status_code == 200
        contenuto = Document(io.BytesIO(word.data))
        assert [p.text for p in contenuto.paragraphs] == ["Contenuto controllato"]
        assert all(not p.text for sezione in contenuto.sections for p in sezione.header.paragraphs)
        for formato in ("pdf", "rtf"):
            response = client.post(url + "/" + formato, json={"html": "<p>Contenuto controllato</p>"})
            assert response.status_code == 200
            assert response.data == b"documento controllato"
    assert conversioni == ["docx", "pdf", "rtf"]


def test_timeout_pdf_chiude_il_gruppo_del_convertitore_e_risponde_503(tmp_path: Path, monkeypatch):
    import signal
    import subprocess
    from unittest.mock import MagicMock

    from pct import editor_export

    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_editabile(app)
    processo = MagicMock(pid=123456)
    processo.__enter__.return_value = processo
    processo.communicate.side_effect = subprocess.TimeoutExpired("libreoffice", 45)
    lancio = MagicMock(return_value=processo)
    termina = MagicMock()
    # Il convertitore è simulato: anche la sua presenza, perché la CI non installa LibreOffice
    # (CI del 25/12/2026, parte 3/12: senza questa riga la richiesta finiva in 500 prima del lancio).
    cerca = editor_export.shutil.which
    monkeypatch.setattr(editor_export.shutil, "which",
                        lambda nome, *a, **k: "/usr/bin/soffice" if nome in {"libreoffice", "soffice"} else cerca(nome, *a, **k))
    monkeypatch.setattr(editor_export.subprocess, "Popen", lancio)
    monkeypatch.setattr(editor_export.os, "killpg", termina, raising=False)

    with app.test_client() as client:
        _login(client)
        risposta = client.post(f"/api/editor/{fascicolo.id}/{documento.id}/pdf",
                               json={"html": "<p>Prova</p>"})
    assert risposta.status_code == 503
    assert "Riprova tra poco" in risposta.get_json()["errore"]
    assert lancio.call_args.kwargs["start_new_session"] == (editor_export.os.name == "posix")
    if editor_export.os.name == "posix":
        termina.assert_called_once_with(processo.pid, signal.SIGKILL)
    else:
        processo.kill.assert_called_once()


def test_editor_pdf_endpoint_restituisce_il_pdf_originale(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_pdf(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/pdf",
            json={"html": "<h1>Contenuto che non deve entrare nel PDF</h1>"},
        )

    assert response.status_code == 200
    assert response.data == b"%PDF-1.4\n% test\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    assert b"Contenuto che non deve entrare nel PDF" not in response.data


def test_editor_pdf_overlay_versiona_e_preserva_pdf_originale(tmp_path: Path):
    import fitz

    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_pdf_valido(app)

    with app.test_client() as client:
        _login(client)
        meta_response = client.get(f"/api/editor/{fascicolo.id}/{documento.id}/pdf-meta")
        page_response = client.get(f"/api/editor/{fascicolo.id}/{documento.id}/pdf-pagina/1.png")
        overlay_response = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/pdf-overlay",
            json={
                "annotations": [
                    {
                        "type": "text",
                        "page": 1,
                        "x": 0.12,
                        "y": 0.18,
                        "text": "Nota studio verificata",
                        "fontSizePt": 13,
                        "color": "#111827",
                    },
                    {
                        "type": "highlight",
                        "page": 1,
                        "x": 0.1,
                        "y": 0.2,
                        "width": 0.35,
                        "height": 0.04,
                        "fillColor": "#fef3c7",
                    },
                ]
            },
        )
        exported = client.post(f"/api/editor/{fascicolo.id}/{documento.id}/pdf", json={"html": "<p>ignorato</p>"})

    assert meta_response.status_code == 200
    assert meta_response.get_json()["pageCount"] == 1
    assert page_response.status_code == 200
    assert page_response.data.startswith(b"\x89PNG")
    payload = overlay_response.get_json()
    assert overlay_response.status_code == 200, payload
    assert payload["ok"] is True
    assert payload["annotations"] == 2
    assert payload["documento"]["versioni"] == 1
    assert exported.status_code == 200
    with fitz.open(stream=exported.data, filetype="pdf") as pdf:
        assert "Nota studio verificata" in pdf[0].get_text()


def test_editor_pdf_overlay_su_documento_portale_crea_una_copia_e_lascia_l_originale(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_pdf_valido(app)
    with app.test_request_context("/"):
        repo = get_fascicoli()
        stored = repo.get(fascicolo.id)
        stored_doc = next(doc for doc in stored.documenti if doc.id == documento.id)
        stored_doc.fonte_documento = "PORTALE_TELEMATICO"
        repo._salva()

    with app.test_client() as client:
        _login(client)
        payload_response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti/{documento.id}/editor")
        overlay_response = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/pdf-overlay",
            json={
                "annotations": [
                    {
                        "type": "text",
                        "page": 1,
                        "x": 0.12,
                        "y": 0.18,
                        "text": "Non deve entrare",
                    }
                ]
            },
        )

    payload = payload_response.get_json()
    assert payload_response.status_code == 200
    assert payload["document"]["pdfOverlayAllowed"] is True
    assert payload["document"]["pdfSoloCopia"] is True
    assert "originale resta intatto" in payload["document"]["lockedReason"]
    esito = overlay_response.get_json()
    assert overlay_response.status_code == 200, esito
    # Richiesta una «versione»: su una prova diventa comunque una copia.
    assert esito["destinazione"] == "copia" and esito["documento"]["id"] != documento.id
    with app.test_request_context("/"):
        originale = next(doc for doc in get_fascicoli().get(fascicolo.id).documenti if doc.id == documento.id)
    assert originale.hash_sha256 == documento.hash_sha256


def test_editor_pdf_importa_nuova_versione_senza_conversione_html(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_pdf_valido(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/importa",
            data={"documento": (io.BytesIO(_pdf_valido_testo("Nuova versione PDF")), "nuova_versione.pdf")},
            content_type="multipart/form-data",
        )

    payload = response.get_json()
    with app.test_request_context("/"):
        updated = get_fascicoli().get(fascicolo.id)
        updated_doc = next(doc for doc in updated.documenti if doc.id == documento.id)

    assert response.status_code == 200, payload
    assert payload["ok"] is True
    assert payload["documento"]["nome"] == "nuova_versione.pdf"
    assert payload["documento"]["editable"] is False
    assert updated_doc.nome == "nuova_versione.pdf"
    assert len(updated_doc.versioni) == 1


def test_editor_documento_payload_eml_usa_anteprima_email_originale(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_eml(app)

    with app.test_client() as client:
        _login(client)
        payload_response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/documenti/{documento.id}/editor")
        html_response = client.get(f"/api/editor/{fascicolo.id}/{documento.id}/html")
        preview_response = client.get(f"/fascicoli/{fascicolo.id}/documenti/{documento.id}/visualizza")

    payload = payload_response.get_json()
    html_payload = html_response.get_json()
    preview_html = preview_response.get_data(as_text=True)
    assert payload_response.status_code == 200
    assert payload["document"]["extension"] == "eml"
    assert payload["document"]["editable"] is False
    assert "originale resta intatto" in payload["document"]["lockedReason"].lower()
    assert payload["document"]["pdfOverlayAllowed"] is True and payload["document"]["pdfSoloCopia"] is True
    assert any("Formato EML" in warning for warning in payload["warnings"])
    assert html_response.status_code == 200
    assert html_payload["ok"] is True
    assert "Comunicazione fascicolo" in html_payload["html"]
    assert "Testo della comunicazione PEC" in html_payload["html"]
    assert html_payload["meta"]["tipo_originale"] == "eml"
    assert preview_response.status_code == 200
    assert "Email PEC / EML" in preview_html
    assert "allegato.txt" in preview_html


def test_editor_documento_importa_pdf_word_versiona_documento(tmp_path: Path):
    app = _app(tmp_path)
    _crea_operatore(app)
    fascicolo, documento = _seed_documento_editabile(app)

    with app.test_client() as client:
        _login(client)
        response = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/importa",
            data={"documento": (io.BytesIO(b"documento word importato"), "ricorso_importato.docx")},
            content_type="multipart/form-data",
        )

    payload = response.get_json()
    with app.test_request_context("/"):
        fascicoli = get_fascicoli()
        updated = fascicoli.get(fascicolo.id)
        updated_doc = next(doc for doc in updated.documenti if doc.id == documento.id)

    assert response.status_code == 200
    assert payload["ok"] is True
    assert payload["documento"]["nome"] == "ricorso_importato.docx"
    assert payload["documento"]["editable"] is True
    assert updated_doc.nome == "ricorso_importato.docx"
    assert updated_doc.versioni


def test_editor_documento_react_contract_statico():
    app_source = Path("frontend/src/App.tsx").read_text(encoding="utf-8")
    page_source = Path("frontend/src/components/DocumentEditorPage.tsx").read_text(encoding="utf-8")
    data_source = Path("frontend/src/documentEditorData.ts").read_text(encoding="utf-8")
    bridge_source = Path("web/services/react_document_editor_bridge.py").read_text(encoding="utf-8")
    route_source = Path("web/bootstrap/fascicoli_editor_routes.py").read_text(encoding="utf-8")

    assert "DocumentEditorPage" in app_source
    assert "isDocumentEditorPage?<DocumentEditorPage/>" in app_source
    assert "Editor di atti e documenti" in page_source
    assert "Font testo" in page_source
    assert "Dimensione testo" in page_source
    assert "Interlinea" in page_source
    assert "Anteprima PDF fedele all\\'originale" not in page_source
    assert 'aria-label="Comandi documento"' in page_source
    assert "Modifica PDF sicura" in page_source
    assert "Salva versione PDF" in page_source
    assert "Messaggio EML consultabile" in page_source
    assert "EML originale" in page_source
    assert "PDF nativo" in page_source
    assert "Dati reali" in page_source
    assert "Nuovo atto con Lex" in page_source
    assert "Fonti usate" in page_source
    assert "Dati da completare" in page_source
    assert "Modifiche proposte da Lex" in page_source
    assert "href=\"#\"" not in page_source
    assert "#lex" not in page_source
    assert "contentEditable={editorEnabled && !draftBusy && !pdfBusy}" in page_source
    assert "Payload reale" not in page_source
    assert "https://esm.sh" not in page_source
    assert "editorAI" in data_source
    assert "importFile" in data_source
    assert "pdfOverlay" in data_source
    assert "/api/v1/ui/fascicoli/${encodeURIComponent(idFascicolo)}/documenti/${encodeURIComponent(idDocumento)}/editor" in data_source
    assert "build_react_document_editor_payload" in bridge_source
    assert "editorAI" in bridge_source
    assert "/importa" in bridge_source
    assert "/pdf-overlay" in bridge_source
    assert 'render_react_shell_response(f"fascicoli/{id_fasc}/documenti/{id_doc}/editor")' in route_source


def _percorso_pdf(app, id_fasc: str, id_doc: str) -> Path:
    """Il file del documento cosi' com'e' sul disco, cifrato e tutto."""
    with app.test_request_context("/"):
        core_loader = (app.extensions.get("core_runtime") or {}).get("get_fascicoli")
        fascicoli = core_loader() if callable(core_loader) else get_fascicoli()
        return Path(fascicoli.percorso_documento(id_fasc, id_doc))


def test_editor_pdf_overlay_crea_una_copia_e_lascia_intatto_l_originale(tmp_path: Path):
    """La copia e' un documento nuovo: l'originale resta quello che era.

    Sovrascrivere va bene finche' si aggiunge un timbro. Per una versione con
    gli omissis, o per una copia da mandare a qualcuno, l'originale deve
    restare dov'e' — e con lo stesso nome, in un fascicolo, non si capisce piu'
    quale delle due porta le coperture.
    """
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    fascicolo, documento = _seed_documento_pdf_valido(app)
    prima = _percorso_pdf(app, fascicolo.id, documento.id).read_bytes()

    with app.test_client() as client:
        _crea_operatore(app)
        _login(client)
        risposta = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/pdf-overlay",
            json={
                "destinazione": "copia",
                "annotations": [
                    {"type": "cover", "page": 1, "x": 0.1, "y": 0.2,
                     "width": 0.4, "height": 0.05, "fillColor": "#ffffff"},
                ],
            },
        )
        payload = risposta.get_json()
        assert risposta.status_code == 200, payload
        assert payload["ok"] is True
        assert payload["destinazione"] == "copia"

        nome_copia = payload["documento"]["nome"]
        assert nome_copia == "ricorso_originale (copia).pdf", nome_copia
        assert payload["documento"]["id"] != documento.id, "la copia e' un documento suo"

        # l'originale non e' stato toccato
        assert _percorso_pdf(app, fascicolo.id, documento.id).read_bytes() == prima

        # e una seconda copia non si chiama come la prima
        seconda = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/pdf-overlay",
            json={"destinazione": "copia", "annotations": [
                {"type": "cover", "page": 1, "x": 0.1, "y": 0.3,
                 "width": 0.2, "height": 0.05},
            ]},
        )
        assert seconda.get_json()["documento"]["nome"] == "ricorso_originale (copia 2).pdf"


def test_editor_pdf_overlay_scarica_la_copia_senza_toccare_il_fascicolo(tmp_path: Path):
    """A volte la copia serve solo sul computer, e nel fascicolo non deve entrare."""
    import fitz

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    fascicolo, documento = _seed_documento_pdf_valido(app)
    prima = _percorso_pdf(app, fascicolo.id, documento.id).read_bytes()

    with app.test_client() as client:
        _crea_operatore(app)
        _login(client)
        risposta = client.post(
            f"/api/editor/{fascicolo.id}/{documento.id}/pdf-overlay",
            json={
                "destinazione": "scarica",
                "annotations": [
                    {"type": "text", "page": 1, "x": 0.1, "y": 0.5,
                     "text": "Copia di lavoro", "fontSizePt": 12, "color": "#111827"},
                ],
            },
        )

    assert risposta.status_code == 200
    assert risposta.mimetype == "application/pdf"
    assert "ricorso_originale (copia).pdf" in (risposta.headers.get("Content-Disposition") or "")
    with fitz.open(stream=risposta.data, filetype="pdf") as pdf:
        assert "Copia di lavoro" in pdf[0].get_text()

    # nel fascicolo non e' cambiato niente
    assert _percorso_pdf(app, fascicolo.id, documento.id).read_bytes() == prima
    with app.test_request_context("/"):
        core_loader = (app.extensions.get("core_runtime") or {}).get("get_fascicoli")
        fascicoli = core_loader() if callable(core_loader) else get_fascicoli()
        assert len(fascicoli.get(fascicolo.id).documenti) == 1


def test_editor_lingua_e_rtf_richiedono_conferma_csrf(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    fascicolo, documento = _seed_documento_editabile(app)
    monkeypatch.setattr("pct.editor_export.esporta_documento_editor", lambda *args, **kwargs: b"RTF controllato")
    monkeypatch.setattr("pct.editor_language.controlla_ortografia", lambda testo: [])
    with app.test_client() as client:
        _crea_operatore(app)
        _login(client)
        app.config["ENABLE_BROWSER_CSRF"] = True
        with client.session_transaction() as session:
            session["_csrf_token"] = "token-editor-controllato"
        for azione, payload in (("lingua", {"testo": "Documento", "azione": "ortografia"}),
                                ("rtf", {"html": "<p>Documento</p>"})):
            url = f"/api/editor/{fascicolo.id}/{documento.id}/{azione}"
            assert client.post(url, json=payload).status_code == 400
            response = client.post(url, json=payload, headers={"X-CSRF-Token": "token-editor-controllato"})
            assert response.status_code == 200


def test_conferma_del_salvataggio_pdf_resta_a_video():
    """Prova a vista del 25/12/2026 sul fascicolo di collaudo dell'editor: dopo «Salva versione PDF» il messaggio del
    server («PDF salvato come nuova versione…») veniva sostituito subito da «PDF pronto per modifiche sicure a overlay.»
    ricaricando le pagine del PDF, e l'avvocato non vedeva la conferma. Il ricaricamento ora mostra l'esito ricevuto.
    I testi sono in italiano: niente «overlay» a video (regola «UI italiana» di CLAUDE.md)."""
    sorgente = Path("frontend/src/components/DocumentEditorPage.tsx").read_text(encoding="utf-8")

    assert "const loadPdfMeta = useCallback(async (esito?: string) =>" in sorgente
    assert "esito || 'PDF pronto per le modifiche.'" in sorgente
    assert "if (destinazione !== 'copia') await loadPdfMeta(salvato)" in sorgente
    assert "come overlay" not in sorgente and "a overlay." not in sorgente
    assert "il riquadro è quello che disegni" in sorgente
    rotte = Path("web/bootstrap/fascicoli_editor_routes.py").read_text(encoding="utf-8")
    assert "la precedente resta tra le versioni del documento" in rotte
    assert "interventi overlay" not in rotte and "a overlay." not in rotte
