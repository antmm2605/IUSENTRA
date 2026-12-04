from pathlib import Path

from pct.clienti import GestioneClienti, Indirizzo, Recapiti, TipoCliente
from pct.config_studio import GestioneConfigStudio
from pct.fascicoli import GestioneFascicoli, TipoDocumento, TipoFascicolo
from pct.storage import StudioDB
from tests.regia_test_utils import pdfa_bytes, prepara_busta
from tests.test_web_bootstrap import _cfg_web
from web.app import create_app
from web.services.storage_runtime import resolve_storage_runtime


def _cades_signed_payload(documento: bytes, *, complete_profile: bool = True) -> bytes:
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.x509.oid import NameOID

    from pct.firma_pkcs11 import _build_cades_bes, FirmaPKCS11

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CAdES")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(issuer)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(days=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    digest = hashes.Hash(hashes.SHA256())
    digest.update(documento)
    signed_attrs_der = FirmaPKCS11._build_signed_attrs(
        object.__new__(FirmaPKCS11),
        digest.finalize(),
        cert_der if complete_profile else None,
    )
    signature = key.sign(signed_attrs_der, padding.PKCS1v15(), hashes.SHA256())
    return _build_cades_bes(
        documento=documento,
        signature_bytes=signature,
        cert_der=cert_der,
        signed_attrs_der=signed_attrs_der,
        detached=False,
    )


def _app_with_fascicolo(tmp_path: Path):
    app = create_app(_cfg_web(tmp_path))
    app.config["API_KEY"] = "regia-test-key"
    clienti = GestioneClienti(db_path=app.config["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Cliente",
        cognome="Regia",
        codice_fiscale="RSSMRA80A01H501U",
    )
    cliente = clienti.aggiorna(
        cliente.id,
        recapiti=Recapiti(email="cliente.regia@example.test"),
        indirizzo_residenza=Indirizzo(via="Via Regia", civico="1", comune="Palmi", provincia="RC"),
    )
    gf = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )
    fascicolo = gf.nuovo(
        titolo="Regia API",
        tipo=TipoFascicolo.LAVORO,
        id_cliente=cliente.id,
        nome_cliente="Cliente Regia",
        oggetto="Impugnazione licenziamento",
        tribunale="Tribunale di Palmi",
        avvocato="Avv. Regia",
        codice_fiscale_cliente="RSSMRA80A01H501U",
        procedura_operativa_codice="PROC_LIC_IMP_001",
    )
    return app, gf, fascicolo


def _conferma_profilo_regia(app, client, fascicolo):
    prima = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/regia", headers={"X-API-Key": "regia-test-key"})
    assert prima.status_code == 200
    proposta = prima.get_json()
    assert proposta["page_state"] == "profilo_da_confermare"
    assert proposta["profile"]["candidate"]["code"] == "PROC_LIC_IMP_001"
    with app.app_context():
        assert app.extensions["core_runtime"]["get_practice_engine"]().get_profile_snapshot(fascicolo.id) is None

    conferma = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/regia/applica-profilo",
        json={"profile_code": "PROC_LIC_IMP_001", "reason": "Conferma esplicita di test del profilo procedurale."},
        headers={"X-API-Key": "regia-test-key"},
    )
    assert conferma.status_code == 200
    assert conferma.get_json()["ok"] is True
    with app.app_context():
        assert app.extensions["core_runtime"]["get_practice_engine"]().get_profile_snapshot(fascicolo.id)["code"] == "PROC_LIC_IMP_001"
    return conferma.get_json()["regia"]


def test_api_regia_payload_completo_e_mock_false(tmp_path):
    app, _gf, fascicolo = _app_with_fascicolo(tmp_path)
    client = app.test_client()
    payload = _conferma_profilo_regia(app, client, fascicolo)
    assert payload["mock_fallback"] is False
    assert payload["source"] == "repository reale"
    assert payload["header"]["title"] == "Regia API"
    assert payload["checklist"]
    assert payload["documentSlots"]
    # Fuori dalla fase di deposito i controlli della busta non bloccano il fascicolo:
    # si eseguono quando l'avvocato prepara la busta (D.M. 44/2011 artt. 12 e 14).
    assert payload["validation"]["status"] == "NON_IN_DEPOSITO"
    assert payload["validation"]["blockers"] == []
    assert payload["header"]["depositPhase"]["inDeposito"] is False
    delivery = payload["deposit"]["deliveryPolicy"]
    assert delivery["mode"] == "direct_pec"
    assert delivery["allowsDirectPec"] is True
    assert delivery["directPecReady"] is False
    assert delivery["requiresManualFinalUpload"] is False
    assert delivery["requiresGuidedCompletion"] is True
    assert delivery["packageKind"] == "pct_busta_enc"
    assert delivery["sendButtonLabel"] == "Completa trasporto"
    assert delivery["prepareButtonLabel"] == "Prepara controllo busta"
    assert delivery["immediateBatchSigning"] is True
    assert delivery["documentIndexGeneratedBySoftware"] is True
    assert "Atto.enc" in delivery["missingOperationalStep"]
    assert "AES256" in delivery["missingOperationalStep"]
    assert any("Atto.enc" in action and "AES256" in action for action in delivery["guidedNextActions"])


def test_api_regia_blocca_quando_la_busta_e_in_preparazione(tmp_path):
    app, _gf, fascicolo = _app_with_fascicolo(tmp_path)
    client = app.test_client()
    _conferma_profilo_regia(app, client, fascicolo)
    with app.app_context():
        gestore = app.extensions["core_runtime"]["get_fascicoli"]()
        prepara_busta(gestore, gestore.get(fascicolo.id))

    risposta = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/regia", headers={"X-API-Key": "regia-test-key"})
    assert risposta.status_code == 200
    payload = risposta.get_json()
    assert payload["header"]["depositPhase"]["inDeposito"] is True
    assert payload["validation"]["status"] == "BLOCCANTE"
    assert payload["validation"]["blockers"]


def test_api_predeposito_non_blocca_dati_commerciali_o_referente(tmp_path):
    app, _gf, fascicolo = _app_with_fascicolo(tmp_path)
    client = app.test_client()
    _conferma_profilo_regia(app, client, fascicolo)

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/predeposito/check",
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    payload = response.get_json()
    blocker_keys = {item["key"] for item in payload["blockers"]}
    warning_keys = {item["key"] for item in payload["warnings"]}
    commercial_or_organizational = {
        "avvocato_referente_presente",
        "preventivo_accettato",
        "conferimento_firmato",
        "pagamento_acconto_registrato",
    }

    assert commercial_or_organizational.isdisjoint(blocker_keys)
    assert {"preventivo_accettato", "conferimento_firmato", "pagamento_acconto_registrato"}.issubset(warning_keys)


def test_api_regia_economia_espone_link_operativi(tmp_path):
    app, _gf, fascicolo = _app_with_fascicolo(tmp_path)
    client = app.test_client()
    _conferma_profilo_regia(app, client, fascicolo)
    response = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/regia", headers={"X-API-Key": "regia-test-key"})
    assert response.status_code == 200
    economics = response.get_json()["economics"]
    assert economics["preventivoHref"].startswith("/preventivi/nuovo?")
    assert f"id_fascicolo={fascicolo.id}" in economics["preventivoHref"]
    assert economics["conferimentoHref"].startswith("/preventivi/conferimento/nuovo?")
    assert f"id_fascicolo={fascicolo.id}" in economics["conferimentoHref"]
    assert economics["proformaHref"].startswith("/fatturazione/nuova?")
    assert f"id_fascicolo={fascicolo.id}" in economics["proformaHref"]
    assert economics["paymentHref"] == economics["proformaHref"]


def test_api_slot_predeposito_deposito_ricevuta_evidence_pack(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    doc = gf.aggiungi_documento(fascicolo.id, "atto.pdf", TipoDocumento.ATTO_GIUDIZIARIO, pdfa_bytes(), firmato=True)
    procura = gf.aggiungi_documento(fascicolo.id, "procura.pdf", TipoDocumento.PROCURA, pdfa_bytes(), firmato=True)
    client = app.test_client()
    headers = {"X-API-Key": "regia-test-key"}
    _conferma_profilo_regia(app, client, fascicolo)

    link = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/document-slots/ATTO_PRINCIPALE/link",
        json={"document_id": doc.id},
        headers=headers,
    )
    assert link.status_code == 200
    assert link.get_json()["mock_fallback"] is False
    client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/document-slots/PROCURA/link", json={"document_id": procura.id}, headers=headers)
    validate = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/document-slots/ATTO_PRINCIPALE/validate", headers=headers)
    assert validate.status_code == 200
    check = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/predeposito/check", headers=headers)
    assert check.status_code == 200
    prepare = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi/prepara", headers=headers)
    assert prepare.status_code == 200
    deposito_id = prepare.get_json()["session"]["id"]
    send = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi/invia", json={"deposito_id": deposito_id}, headers=headers)
    assert send.status_code == 409
    assert send.get_json()["mock_fallback"] is False
    receipt = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi/{deposito_id}/importa-ricevuta",
        json={"receipt_type": "ESITO_CANCELLERIA", "status": "accettato", "positive": True, "message": "Esito cancelleria positivo"},
        headers=headers,
    )
    assert receipt.status_code == 200
    assert receipt.get_json()["session"]["status"] == "ACQUISITO"
    timeline = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi/{deposito_id}/timeline", headers=headers)
    assert timeline.status_code == 200
    assert timeline.get_json()["timeline"]
    evidence = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi/{deposito_id}/evidence-pack", headers=headers)
    assert evidence.status_code == 200
    assert evidence.mimetype == "application/zip"


def test_api_regia_blocca_requisiti_prima_della_conferma_profilo(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    documento = gf.aggiungi_documento(fascicolo.id, "atto.pdf", TipoDocumento.ATTO_GIUDIZIARIO, pdfa_bytes(), firmato=True)
    response = app.test_client().post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/document-slots/ATTO_PRINCIPALE/link",
        json={"document_id": documento.id},
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 409
    assert response.get_json()["errore"] == "Profilo pratica da confermare prima di collegare documenti ai requisiti."
    with app.app_context():
        assert app.extensions["core_runtime"]["get_practice_engine"]().get_profile_snapshot(fascicolo.id) is None


def test_api_deposito_rispetta_il_ruolo_scelto_contro_il_catalogo(tmp_path):
    """Il catalogo propone, l'avvocato decide: il ruolo che arriva non si riscrive."""

    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    # Il nome lo fa riconoscere come atto principale dal catalogo.
    documento = gf.aggiungi_documento(
        fascicolo.id, "ricorso lavoro.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False
    )
    client = app.test_client()
    headers = {"X-API-Key": "regia-test-key"}
    _conferma_profilo_regia(app, client, fascicolo)

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "documents": [
                {"document_id": documento.id, "selected": True, "role": "allegato", "already_signed": False},
            ]
        },
        headers=headers,
    )

    assert response.status_code == 200
    righe = response.get_json()["updatedDocuments"]
    riga = next(item for item in righe if item["documentId"] == documento.id)
    assert riga["role"] == "allegato", "il ruolo scelto dall'avvocato non puo' essere sovrascritto dal catalogo"


def test_api_deposito_propone_il_ruolo_solo_se_nessuno_ha_scelto(tmp_path):
    """Senza un ruolo indicato la proposta del catalogo resta utile."""

    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    documento = gf.aggiungi_documento(
        fascicolo.id, "ricorso lavoro.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False
    )
    client = app.test_client()
    headers = {"X-API-Key": "regia-test-key"}
    _conferma_profilo_regia(app, client, fascicolo)

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={"documents": [{"document_id": documento.id, "selected": True, "already_signed": False}]},
        headers=headers,
    )

    assert response.status_code == 200
    righe = response.get_json()["updatedDocuments"]
    riga = next(item for item in righe if item["documentId"] == documento.id)
    assert riga["role"] == "atto_principale"


def test_api_deposito_forza_la_rt_pagopa_come_ricevuta_pagamento(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    ricevuta = gf.aggiungi_documento(
        fascicolo.id,
        "RT-330008103520209603.xml",
        TipoDocumento.ALLEGATO,
        (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<RT><datiPagamento><codiceEsitoPagamento>0</codiceEsitoPagamento>'
            b'<identificativoUnivocoVersamento>330008103520209603</identificativoUnivocoVersamento>'
            b'</datiPagamento></RT>'
        ),
        firmato=False,
    )
    client = app.test_client()
    _conferma_profilo_regia(app, client, fascicolo)

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "documents": [{
                "document_id": ricevuta.id,
                "selected": True,
                "role": "allegato",
                "studio_document_type": "",
            }],
        },
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    riga = next(item for item in response.get_json()["updatedDocuments"] if item["documentId"] == ricevuta.id)
    assert riga["studioDocumentType"] == "RicevutaPagamento"


def test_api_deposito_non_accetta_un_xml_generico_come_ricevuta_pagamento(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    allegato = gf.aggiungi_documento(
        fascicolo.id,
        "dati.xml",
        TipoDocumento.ALLEGATO,
        b'<?xml version="1.0" encoding="UTF-8"?><Documento><Dato>test</Dato></Documento>',
        firmato=False,
    )
    client = app.test_client()
    _conferma_profilo_regia(app, client, fascicolo)

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "documents": [{
                "document_id": allegato.id,
                "selected": True,
                "role": "allegato",
                "studio_document_type": "RicevutaPagamento",
            }],
        },
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 400
    assert "non è una RT pagoPA XML leggibile" in response.get_json()["errore"]


def test_api_deposito_classifica_documenti_collega_slot_e_metadati(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    atto = gf.aggiungi_documento(fascicolo.id, "ricorso lavoro.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    procura = gf.aggiungi_documento(fascicolo.id, "procura.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    prova = gf.aggiungi_documento(fascicolo.id, "contratto 24-25.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    fuori = gf.aggiungi_documento(fascicolo.id, "comunicazione cancelleria.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    client = app.test_client()
    headers = {"X-API-Key": "regia-test-key"}
    _conferma_profilo_regia(app, client, fascicolo)

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "documents": [
                {"document_id": atto.id, "selected": True, "role": "atto_principale", "already_signed": False},
                {"document_id": procura.id, "selected": True, "role": "procura", "already_signed": True},
                {"document_id": prova.id, "selected": True, "role": "allegato_prova", "already_signed": False},
                {"document_id": fuori.id, "selected": False, "role": "fuori_busta", "already_signed": False},
            ]
        },
        headers=headers,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["mock_fallback"] is False
    assert payload["selectedCount"] == 3
    assert "ATTO_PRINCIPALE" in payload["linkedSlots"]
    assert "PROCURA" in payload["linkedSlots"]
    assert any(slot for slot in payload["linkedSlots"] if slot not in {"ATTO_PRINCIPALE", "PROCURA"})
    assert any(row["role"] == "allegato" for row in payload["updatedDocuments"] if row["documentId"] == prova.id)
    assert payload["regia"]["documentSlots"]

    with app.app_context():
        storage = resolve_storage_runtime(anchor_path=app.config["FASCICOLI_DB"])
        studio_db = StudioDB.get(storage.studio_db_path) if storage.uses_sqlite else None
    aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
        studio_db=studio_db,
    )._get_o_errore(fascicolo.id)
    docs = {doc.id: doc for doc in aggiornato.documenti}
    assert docs[atto.id].tipo == TipoDocumento.ATTO_GIUDIZIARIO
    assert docs[procura.id].tipo == TipoDocumento.PROCURA
    assert docs[prova.id].tipo == TipoDocumento.ALLEGATO
    assert docs[procura.id].firmato_digitalmente is False
    assert docs[fuori.id].tipo == TipoDocumento.ALTRO


def test_api_deposito_salva_qualifica_professionista_nel_fascicolo_e_nello_studio(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    atto = gf.aggiungi_documento(fascicolo.id, "ricorso.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    client = app.test_client()

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "tipo_deposito_telematico_key": "Introduttivi_SICID::Ricorso",
            "datiatto_extra": {"professionista_ruolo": "AVV."},
            "documents": [{"document_id": atto.id, "selected": True, "role": "atto_principale"}],
        },
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )._get_o_errore(fascicolo.id)
    preparazione = aggiornato.profilo_deposito["preparazione_busta"]
    assert preparazione["datiatto_extra"]["professionista_ruolo"] == "AVV."
    assert GestioneConfigStudio(app.config["STUDIO_CONFIG"]).config.studio.deposito_telematico_role == "AVV."


def test_api_deposito_rifiuta_qualifica_non_prevista_dal_decompilato(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    atto = gf.aggiungi_documento(fascicolo.id, "ricorso.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    response = app.test_client().post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "tipo_deposito_telematico_key": "Introduttivi_SICID::Ricorso",
            "datiatto_extra": {"professionista_ruolo": "RUOLO_INVENTATO"},
            "documents": [{"document_id": atto.id, "selected": True, "role": "atto_principale"}],
        },
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 400
    assert response.get_json()["errore"] == "La qualifica del professionista non è valida per il tipo di deposito selezionato."


def test_preparazione_deposito_salva_una_sola_riga_in_unica_transazione(tmp_path, monkeypatch):
    studio_db = StudioDB.get(str(tmp_path / "studio.db"))
    gf = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli" / "fascicoli.json"),
        documents_dir=str(tmp_path / "fascicoli" / "documenti"),
        archive_dir=str(tmp_path / "fascicoli" / "archivio"),
        studio_db=studio_db,
    )
    fascicolo = gf.nuovo(titolo="Deposito atomico", tipo=TipoFascicolo.LAVORO)
    documento = gf.aggiungi_documento(
        fascicolo.id,
        "ricorso.pdf",
        TipoDocumento.ALTRO,
        pdfa_bytes(),
        firmato=False,
    )
    calls: list[tuple[str, int, bool]] = []
    original_salva_tabella = studio_db.salva_tabella

    def _record_salva_tabella(table, rows, inserter, delete_all=True):
        calls.append((table, len(rows), bool(delete_all)))
        return original_salva_tabella(table, rows, inserter, delete_all=delete_all)

    monkeypatch.setattr(studio_db, "salva_tabella", _record_salva_tabella)

    aggiornato = gf.aggiorna_preparazione_deposito(
        fascicolo.id,
        document_updates=[{"id_doc": documento.id, "tipo": TipoDocumento.ATTO_GIUDIZIARIO.value}],
        profilo_deposito={"preparazione_busta": {"tipo_deposito_telematico_key": "OpposizioneDILavoro"}},
    )

    # Una sola riga del fascicolo nella transazione SQL; la seconda scrittura è
    # la conferma (post-commit) della consegna al mirror storico incrementale
    # (pct/fascicoli_sql_mirror.deliver), che toglie la riga pendente da _meta.
    assert calls == [("fascicoli", 1, False), ("_meta", 1, False)]
    assert studio_db.fetchall_readonly(
        "SELECT chiave FROM _meta WHERE chiave LIKE 'fascicoli-mirror:%'"
    ) == []
    assert aggiornato.documenti[0].tipo == TipoDocumento.ATTO_GIUDIZIARIO
    assert aggiornato.profilo_deposito["preparazione_busta"]["tipo_deposito_telematico_key"] == "OpposizioneDILavoro"
    ricaricato = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli" / "fascicoli.json"),
        documents_dir=str(tmp_path / "fascicoli" / "documenti"),
        archive_dir=str(tmp_path / "fascicoli" / "archivio"),
        studio_db=studio_db,
    )._get_o_errore(fascicolo.id)
    assert ricaricato.documenti[0].tipo == TipoDocumento.ATTO_GIUDIZIARIO
    assert ricaricato.profilo_deposito == aggiornato.profilo_deposito


def test_api_deposito_classifica_documenti_non_richiede_firma_su_contenitore_p7m(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    p7m = gf.aggiungi_documento(fascicolo.id, "Procura.PDF.p7m", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)
    client = app.test_client()

    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={
            "documents": [
                {
                    "document_id": p7m.id,
                    "selected": True,
                    "role": "procura",
                    "already_signed": False,
                    "requires_signature": True,
                }
            ]
        },
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    payload = response.get_json()
    row = next(item for item in payload["updatedDocuments"] if item["documentId"] == p7m.id)
    assert row["alreadySigned"] is True
    assert row["requiresSignature"] is False

    aggiornato = GestioneFascicoli(
        db_path=app.config["FASCICOLI_DB"],
        documents_dir=app.config["FASCICOLI_DOCS"],
        archive_dir=app.config["FASCICOLI_ARCH"],
    )._get_o_errore(fascicolo.id)
    doc = next(item for item in aggiornato.documenti if item.id == p7m.id)
    assert doc.firmato_digitalmente is False

def test_api_deposito_classifica_documenti_non_cade_se_profilo_da_confermare(tmp_path, monkeypatch):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    atto = gf.aggiungi_documento(fascicolo.id, "atto da confermare.pdf", TipoDocumento.ALTRO, pdfa_bytes(), firmato=False)

    resolver_payload = {
        "profile": None,
        "confidence": 0.0,
        "reason": "profilo non determinabile automaticamente",
        "alternatives": [],
        "needs_manual_confirmation": True,
    }

    def _no_profile(*_args, **_kwargs):
        return None, resolver_payload

    monkeypatch.setattr("web.blueprints.api_v1_react.ensure_profile_for_fascicolo", _no_profile)
    monkeypatch.setattr("pct.practice_engine.evaluator.ensure_profile_for_fascicolo", _no_profile)

    client = app.test_client()
    response = client.post(
        f"/api/v1/ui/fascicoli/{fascicolo.id}/deposito/classifica-documenti",
        json={"documents": [{"document_id": atto.id, "selected": True, "role": "atto_principale"}]},
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["mock_fallback"] is False
    assert payload["selectedCount"] == 1
    assert payload["linkedSlots"] == []
    assert payload["regia"]["page_state"] == "profilo_da_confermare"
    assert "Classificazione deposito salvata" in payload["message"]


def test_api_fascicolo_mostra_p7m_solo_con_firma_reale(tmp_path):
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    firmato = gf.aggiungi_documento(
        fascicolo.id,
        "Memoria.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdfa_bytes(),
        firmato=False,
        nome_originale="Memoria.pdf.p7m",
        nome_archivio="Memoria.pdf.p7m",
    )
    flag_storico = gf.aggiungi_documento(
        fascicolo.id,
        "Autocertificazione ricorso.PDF",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdfa_bytes(),
        firmato=True,
    )
    nome_ingannevole = gf.aggiungi_documento(
        fascicolo.id,
        "Ricorso Firmato digitale.PDF",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdfa_bytes(),
        firmato=True,
    )
    metadato_generico = gf.aggiungi_documento(
        fascicolo.id,
        "Comparsa con signed true.PDF",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdfa_bytes(),
        firmato=True,
    )
    metadato_generico.signature_metadata = {"signed": True}
    pades = gf.aggiungi_documento(
        fascicolo.id,
        "Memoria autorizzata.PDF",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdfa_bytes(),
        firmato=True,
    )
    gf.segna_firmato(
        fascicolo.id,
        pades.id,
        signature_metadata={"signature_format": "PAdES", "signature_verified": True, "pades_verified": True},
    )
    gf._salva()
    client = app.test_client()

    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}?include=all",
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    documents = {doc["id"]: doc for doc in response.get_json()["documents"]}
    assert documents[firmato.id]["name"] == "Memoria.pdf.p7m"
    assert documents[firmato.id]["signed"] is False
    assert documents[firmato.id]["statusLabel"] == "Da firmare"
    assert documents[flag_storico.id]["name"] == "Autocertificazione ricorso.PDF"
    assert documents[flag_storico.id]["signed"] is False
    assert documents[flag_storico.id]["statusLabel"] == "Da firmare"
    assert documents[nome_ingannevole.id]["name"] == "Ricorso Firmato digitale.PDF"
    assert documents[nome_ingannevole.id]["signed"] is False
    assert documents[nome_ingannevole.id]["statusLabel"] == "Da firmare"
    assert documents[metadato_generico.id]["signed"] is False
    assert documents[metadato_generico.id]["statusLabel"] == "Da firmare"
    assert documents[pades.id]["name"] == "Memoria autorizzata.PDF"
    assert documents[pades.id]["signed"] is True
    assert documents[pades.id]["statusLabel"] == "Firmato"


def test_api_fascicolo_verifica_p7m_cifrato_a_riposo(tmp_path, monkeypatch):
    monkeypatch.setenv("PCT_DOC_KEY", "regia-encrypted-cades-test")
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    signed_payload = _cades_signed_payload(pdfa_bytes())
    doc = gf.aggiungi_documento(
        fascicolo.id,
        "Ricorso.pdf.p7m",
        TipoDocumento.ATTO_GIUDIZIARIO,
        signed_payload,
        firmato=True,
    )
    from web.services.document_crypto import encrypt_doc

    encrypted_payload = encrypt_doc(signed_payload)
    path = gf.percorso_documento(fascicolo.id, doc.id)
    path.write_bytes(encrypted_payload)
    doc.dimensione_bytes = len(encrypted_payload)
    gf._salva()

    client = app.test_client()
    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}?include=all",
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    documents = {item["id"]: item for item in response.get_json()["documents"]}
    assert documents[doc.id]["signed"] is True
    assert documents[doc.id]["statusLabel"] == "Firmato"
    assert documents[doc.id]["signatureProfile"] == "cades_bes"
    assert documents[doc.id]["signatureReadyForDeposit"] is True
    assert documents[doc.id]["signatureNeedsRefresh"] is False


def test_api_fascicolo_segnala_cades_legacy_da_rigenerare_senza_controfirma(tmp_path, monkeypatch):
    monkeypatch.setenv("PCT_DOC_KEY", "regia-encrypted-cades-legacy-test")
    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    signed_payload = _cades_signed_payload(pdfa_bytes(), complete_profile=False)
    doc = gf.aggiungi_documento(
        fascicolo.id,
        "Procura .pdf.p7m",
        TipoDocumento.PROCURA,
        signed_payload,
        firmato=True,
    )
    from web.services.document_crypto import encrypt_doc

    encrypted_payload = encrypt_doc(signed_payload)
    path = gf.percorso_documento(fascicolo.id, doc.id)
    path.write_bytes(encrypted_payload)
    doc.dimensione_bytes = len(encrypted_payload)
    gf._salva()

    client = app.test_client()
    response = client.get(
        f"/api/v1/ui/fascicoli/{fascicolo.id}?include=all",
        headers={"X-API-Key": "regia-test-key"},
    )

    assert response.status_code == 200
    row = next(item for item in response.get_json()["documents"] if item["id"] == doc.id)
    assert row["signed"] is True
    assert row["signatureProfile"] == "cades_legacy"
    assert row["signatureReadyForDeposit"] is False
    assert row["signatureNeedsRefresh"] is True
    assert "signingCertificateV2" in row["signatureMissingAttributes"]
    assert row["statusLabel"] == "Firma CAdES-BES da aggiornare"


def test_lex_applica_profilo_regia_con_revisione_e_checklist_native(tmp_path):
    from tests.test_applicazioni import _crea_operatore, _login

    app, gf, fascicolo = _app_with_fascicolo(tmp_path)
    selezionato = gf.aggiungi_documento(fascicolo.id, "Atto verificato.pdf", TipoDocumento.ALLEGATO, pdfa_bytes())
    alternativo = gf.aggiungi_documento(fascicolo.id, "Altro atto.pdf", TipoDocumento.ALLEGATO, pdfa_bytes())
    _crea_operatore(app)
    endpoint = f"/api/v1/ui/fascicoli/{fascicolo.id}/regia"
    codice = "PROC_LIC_IMP_001"
    with app.test_client() as client:
        _login(client)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        def prepara():
            riepilogo, scheda = lex(comando)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Stato", "value": "Da confermare"} in riepilogo["fields"]
            assert {"label": "Codice", "value": codice} in scheda["fields"]
            return scheda["actions"][0]["prompt"]

        ambito = f"del fascicolo ID {fascicolo.id}"
        elenco = f"Mostra il profilo procedurale {ambito}"
        duplicato = f"Applica il profilo procedurale codice NON_ESISTE {ambito}"
        comando = f"Applica il profilo procedurale codice {codice} {ambito}"
        nativo = client.get(endpoint).get_json()
        assert nativo["profile"]["candidate"]["code"] == codice
        collega = f"Collega il documento ID {selezionato.id} al requisito ATTO_PRINCIPALE {ambito}"
        assert "Conferma prima il profilo" in lex(collega)["answer"]
        assert codice in repr(lex(elenco))
        assert "un solo fascicolo visibile" in lex(elenco.replace(fascicolo.id, "inesistente"))["answer"]
        assert "non figura" in lex(duplicato)["answer"]
        assert "Le scelte disponibili" in lex(elenco + " pagina 999")["answer"]

        vecchia = prepara()
        with app.app_context():
            app.extensions["core_runtime"]["get_fascicoli"]().aggiorna(fascicolo.id, titolo="Regia aggiornata dallo studio")
        assert "Regia aggiornata dallo studio" in repr(lex(elenco))
        assert "cambiato" in lex(vecchia)["answer"]
        assert client.get(endpoint).get_json()["page_state"] == "profilo_da_confermare"

        conferma = prepara()
        esito = lex(conferma)
        assert "Riapri la proposta" not in esito["answer"]
        assert "non è più valida" in lex(conferma)["answer"]
        dopo = client.get(endpoint).get_json()
        assert dopo["page_state"] != "profilo_da_confermare"
        assert dopo["profile"]["code"] == codice
        assert dopo["checklist"]
        riepilogo = lex(elenco)["lex_unified_chat"]["renderer_blocks"][0]
        assert {"label": "Codice applicato", "value": codice} in riepilogo["fields"]

        def prepara_documento():
            scheda, = lex(collega)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Documento da collegare", "value": selezionato.nome} in scheda["fields"]
            assert {"label": "Requisito", "value": "ATTO_PRINCIPALE"} in scheda["fields"]
            assert scheda["actions"][0]["requires_confirmation"]
            return scheda["actions"][0]["prompt"]

        assert "un solo requisito" in lex(collega.replace("ATTO_PRINCIPALE", "INESISTENTE"))["answer"]
        assert "un solo documento" in lex(collega.replace(selezionato.id, "inesistente"))["answer"]
        slots = f"/api/v1/ui/fascicoli/{fascicolo.id}/document-slots"
        superata = prepara_documento()
        diversa = client.post(f"{slots}/ATTO_PRINCIPALE/link", json={"document_id": alternativo.id})
        assert diversa.get_json()["slot"]["document_id"] == alternativo.id
        assert "il documento è cambiato" in lex(superata)["answer"]

        comando_documento = prepara_documento()
        assert "Documento collegato allo slot" in lex(comando_documento)["answer"]
        assert "non è più valida" in lex(comando_documento)["answer"]
        assert "già collegato" in lex(collega)["answer"]
        valida = lex(f"Valida il requisito ATTO_PRINCIPALE {ambito}")
        assert "Validazione del requisito eseguita" in valida["answer"]
        scheda, *risultati = valida["lex_unified_chat"]["renderer_blocks"]
        nativo = client.post(f"{slots}/ATTO_PRINCIPALE/validate").get_json()
        assert nativo["ok"] and nativo["slot"]["document_id"] == selezionato.id
        assert {"label": "Stato", "value": nativo["slot"]["status"]} in scheda["fields"]
        assert {"label": "Documento", "value": selezionato.id} in scheda["fields"]
        assert [riga["title"] for riga in risultati] == [riga["key"] for riga in nativo["results"]]


def test_lex_regia_lega_cronologia_e_ricevuta_originale_alla_sessione_esatta(tmp_path):
    from hashlib import sha256

    from pct.practice_engine.receipt_tracker import import_receipt
    from tests.test_applicazioni import _crea_operatore, _login

    app, _, fascicolo = _app_with_fascicolo(tmp_path)
    _crea_operatore(app)
    with app.test_client() as client:
        _login(client)
        _conferma_profilo_regia(app, client, fascicolo)

        def lex(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        ambito = f"del fascicolo ID {fascicolo.id}"
        assert "non ha sessioni" in lex(f"Mostra le sessioni di deposito Regia {ambito}")["answer"]
        originale = b"Subject: ricevuta di collaudo\r\n\r\nAccettazione del messaggio di prova.\r\n"
        with app.app_context():
            repo = app.extensions["core_runtime"]["get_practice_engine"]()
            sessione = repo.create_deposit_session(fascicolo.id, "PROC_LIC_IMP_001", "PCT_LAVORO", status="INVIATO")
            altro = repo.create_deposit_session(fascicolo.id, "PROC_LIC_IMP_001", "PCT_LAVORO", status="IN_PREPARAZIONE")
            risultato = import_receipt(
                repo, deposito_id=sessione.id, fascicolo_id=fascicolo.id, channel="PCT_LAVORO",
                payload={"receipt_type": "ACCETTAZIONE_PEC", "positive": True}, original_bytes=originale, original_name="accettazione.eml",
            )
            ricevuta = risultato["receipt"]

        assert "Indica l’ID della sessione" in lex(f"Mostra le ricevute del deposito Regia {ambito}")["answer"]
        errore = lex(f"Mostra le ricevute del deposito Regia sessione ID dep_inesistente {ambito}")
        assert "non appartiene al fascicolo" in errore["answer"]
        in_sessione = f"sessione ID {sessione.id} {ambito}"
        vuota = lex(f"Mostra le ricevute del deposito Regia sessione ID {altro.id} {ambito}")
        assert "non riporta voci" in vuota["answer"]
        assert "disponibili in 1 pagine" in lex(f"Mostra le ricevute del deposito Regia {in_sessione} pagina 2")["answer"]

        elenco = lex(f"Mostra le ricevute del deposito Regia {in_sessione}")
        _, scheda, scheda_ricevuta = elenco["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Impronta SHA-256", "value": sha256(originale).hexdigest()} in scheda_ricevuta["fields"]
        assert scheda_ricevuta["title"] == "accettazione.eml"
        download = client.get(scheda_ricevuta["actions"][0]["href"])
        assert download.status_code == 200 and download.data == originale
        carica = lex(f"Carica la ricevuta del deposito Regia {in_sessione}")["lex_unified_chat"]["renderer_blocks"][-1]
        assert carica["actions"][-1]["href"].endswith("/ricevute/carica")
        assert client.get(carica["actions"][-1]["href"]).status_code == 200
        assert client.get(scheda["actions"][0]["href"]).mimetype == "application/zip"
        pacchetto = lex(f"Mostra il pacchetto prove del deposito Regia {in_sessione}")
        assert "pacchetto prove del gestionale" in pacchetto["answer"]
        assert pacchetto["lex_unified_chat"]["renderer_blocks"][-1]["actions"][0] == scheda["actions"][0]
        cronologia = lex(f"Mostra la cronologia del deposito Regia {in_sessione}")
        assert len(cronologia["lex_unified_chat"]["renderer_blocks"]) > 2
        Path(ricevuta.original_path).write_bytes(b"Alterazione di prova")
        assert client.get(scheda_ricevuta["actions"][0]["href"]).status_code == 409

        from web.helpers import get_fascicoli

        consegna = b"Subject: Consegna PEC di collaudo\r\n\r\nConsegnato al destinatario di prova.\r\n"
        with app.app_context():
            deposito = repo.create_deposit_session(fascicolo.id, "PROC_LIC_IMP_001", "PCT_LAVORO", status="INVIATO")
            documento = get_fascicoli().aggiungi_documento(fascicolo.id, "consegna.eml", TipoDocumento.ALLEGATO, consegna)
        associa = f"Importa la ricevuta Regia ID {documento.id} nella sessione {deposito.id} come CONSEGNA_PEC esito positivo {ambito}"
        assert "non è previsto dalla Regia" in lex(associa.replace("CONSEGNA_PEC", "NON_PREVISTO"))["answer"]
        assert "non appartiene" in lex(associa.replace(deposito.id, "dep_inesistente"))["answer"]
        assert "un solo documento" in lex(associa.replace(documento.id, "inesistente"))["answer"]

        def proponi_importazione(domanda):
            scheda, = lex(domanda)["lex_unified_chat"]["renderer_blocks"]
            assert {"label": "Sessione", "value": deposito.id} in scheda["fields"]
            assert scheda["actions"][0]["requires_confirmation"]
            return scheda["actions"][0]["prompt"]

        conferma = proponi_importazione(associa)
        with app.app_context():
            assert not repo.list_receipts(deposito.id)
        registrata = lex(conferma)
        assert "Ricevuta registrata nella sessione" in registrata["answer"]
        [scheda] = registrata["lex_unified_chat"]["renderer_blocks"]
        assert {"label": "Impronta SHA-256", "value": sha256(consegna).hexdigest()} in scheda["fields"]
        assert client.get(scheda["actions"][0]["href"]).data == consegna
        assert "non è più valida" in lex(conferma)["answer"]
        assert "già registrata" in lex(proponi_importazione(associa))["answer"]
        assert "tipo o un esito diverso" in lex(proponi_importazione(associa.replace("positivo", "negativo")))["answer"]
        with app.app_context():
            aggiornato = app.extensions["core_runtime"]["get_practice_engine"]()
            [importata] = aggiornato.list_receipts(deposito.id)
            assert importata.fascicolo_id == fascicolo.id and importata.original_hash_sha256 == sha256(consegna).hexdigest()
            assert len(aggiornato.list_receipts(sessione.id)) == 1


def test_lex_prepara_solo_la_sessione_regia_confermata_per_il_fascicolo_esatto(tmp_path):
    from tests.test_applicazioni import _crea_operatore, _login

    app, _, fascicolo = _app_with_fascicolo(tmp_path)
    _crea_operatore(app)

    def sessioni():
        with app.app_context():
            repo = app.extensions["core_runtime"]["get_practice_engine"]()
            return repo.list_deposit_sessions(fascicolo.id)

    with app.test_client() as client:
        _login(client)

        def chat(domanda):
            response = client.post("/api/assistente/context", json={"question": domanda})
            assert response.status_code == 200
            return response.get_json()

        comando = f"Prepara la sessione di deposito Regia del fascicolo ID {fascicolo.id}"
        assert "Conferma prima il profilo" in chat(comando)["answer"]
        assert "un solo fascicolo visibile" in chat(comando.replace(fascicolo.id, "inesistente"))["answer"]
        _conferma_profilo_regia(app, client, fascicolo)

        def proponi():
            [scheda] = chat(comando)["lex_unified_chat"]["renderer_blocks"]
            assert scheda["title"] == fascicolo.titolo
            assert {"label": "Ufficio giudiziario", "value": fascicolo.tribunale} in scheda["fields"]
            [azione] = scheda["actions"]
            assert azione["requires_confirmation"]
            return azione["prompt"]

        vecchia = proponi()
        assert sessioni() == []
        with app.app_context():
            gestore = app.extensions["core_runtime"]["get_fascicoli"]()
            gestore.aggiungi_documento(fascicolo.id, "Aggiornamento dopo la proposta.pdf", TipoDocumento.ALLEGATO, pdfa_bytes())
        assert "è cambiata" in chat(vecchia)["answer"]
        assert sessioni() == []
        conferma = proponi()
        esito = chat(conferma)
        assert esito["answer"] == "Sessione creata in preparazione."
        riepilogo, *controlli = esito["lex_unified_chat"]["renderer_blocks"]
        [sessione] = sessioni()
        assert {"label": "Sessione di deposito", "value": sessione.id} in riepilogo["fields"]
        assert {"label": "Stato", "value": "IN_PREPARAZIONE"} in riepilogo["fields"]
        assert riepilogo["actions"][0]["href"] == f"/fascicoli/{fascicolo.id}#presidio-fascicolo"
        nativo = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/predeposito/check").get_json()
        assert [riga["title"] for riga in controlli] == [
            riga["key"] for riga in [*nativo["blockers"], *nativo["warnings"]]
        ]
        assert "non è più valida" in chat(conferma)["answer"]
        assert [voce.id for voce in sessioni()] == [sessione.id]
