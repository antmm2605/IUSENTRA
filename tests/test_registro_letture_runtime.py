"""Il registro delle letture dentro l'applicazione: inventario, eventi, endpoint, verifica delle date.

Un documento caricato entra nel registro e invalida la lettura in cache; il
pannello mostra per lettore che cosa manca; «Leggi i nuovi» accoda solo ciò
che non è letto; una data letta male diventa un'anomalia che l'avvocato
conferma o corregge dall'endpoint.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from pct.fascicoli import TipoDocumento, TipoFascicolo
from pct.registro_letture import Oggetto
from tests.test_react_shell import _app

HEADERS = {"X-API-Key": "react-test-key"}
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _seed(app) -> tuple[str, str]:
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("Bianchi / Delta S.r.l.", TipoFascicolo.CIVILE, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino", numero_rg="777", anno_rg=2026)
        documento = fascicoli.aggiungi_documento(fascicolo.id, nome_file="decreto.pdf", tipo=TipoDocumento.ALTRO, contenuto=PDF, hash_contenuto_sha256="a" * 64)
        return fascicolo.id, documento.id


def test_endpoint_letture_legge_l_inventario_sql_e_le_novita_per_utente(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, documento_id = _seed(app)
    with app.app_context():
        from web.services.registro_letture_runtime import aggiorna_inventario

        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        aggiorna_inventario(fascicolo, con_pec=False)
    with app.test_client() as client:
        risposta = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture", headers=HEADERS)
        assert risposta.status_code == 200
        letture = risposta.get_json()["letture"]
        assert letture["oggetti"] == 1 and letture["tutto_letto"] is False
        per_lettore = {voce["lettore"]: voce for voce in letture["lettori"]}
        assert per_lettore["motore_documenti"]["da_leggere"] == 1
        assert per_lettore["motore_pec"]["da_leggere"] == 0
        oggetto = letture["per_oggetto"][0]
        assert oggetto["oggetto_id"] == documento_id and oggetto["etichetta"] == "decreto.pdf"
        assert oggetto["cliente"] == "Anna Bianchi" and oggetto["numero_rg"] == "777" and oggetto["anno_rg"] == "2026"
        assert oggetto["letture"]["motore_documenti"] == "da_leggere"
        assert letture["novita"]["prima_vista"] is True
        assert letture["anomalie"] == []
        assert client.get("/api/v1/ui/fascicoli/NONESISTE/letture", headers=HEADERS).status_code == 404


def test_un_documento_caricato_entra_nel_registro_e_invalida_la_lettura(tmp_path: Path):
    from web.services.lettura_cache import LETTURA_CACHE, chiave_lettura

    app = _app(tmp_path)
    fascicolo_id, documento_id = _seed(app)
    with app.app_context():
        from web.services.registro_letture_runtime import documento_aggiornato, documento_rimosso, registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        LETTURA_CACHE.set(chiave_lettura("", fascicolo_id), b"{}")
        documento_aggiornato(fascicolo_id)
        assert LETTURA_CACHE.get(chiave_lettura("", fascicolo_id)) is None
        oggetti = registro.oggetti(tenant, fascicolo_id)
        assert [o.oggetto_id for o in oggetti] == [documento_id]
        assert oggetti[0].sha256 == "a" * 64  # impronta in chiaro passata al caricamento
        documento_rimosso(fascicolo_id, documento_id)
        assert registro.oggetti(tenant, fascicolo_id) == []



def test_cache_lettura_persistente_nel_registro_sql_e_invalidata_da_eventi(tmp_path: Path):
    from web.services.lettura_cache import LETTURA_CACHE, chiave_lettura

    app = _app(tmp_path)
    fascicolo_id, documento_id = _seed(app)
    with app.app_context():
        from web.services.registro_letture_runtime import documento_aggiornato, registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        key = chiave_lettura(tenant, fascicolo_id)
        LETTURA_CACHE.set(key, b'{"ok":true,"lettura":{"lacune":[]}}')
        LETTURA_CACHE._memory.clear()

        assert LETTURA_CACHE.get(key) == b'{"ok":true,"lettura":{"lacune":[]}}'
        assert all(not path.exists() for path in LETTURA_CACHE._paths(key))
        rows = registro._seleziona("letture_payload_cache", "tenant_id = ? AND fascicolo_id = ?", (tenant, fascicolo_id))
        assert len(rows) == 1 and rows[0]["payload_json"].startswith('{"ok":true')

        documento_aggiornato(fascicolo_id)
        assert LETTURA_CACHE.get(key) is None
        assert registro._seleziona("letture_payload_cache", "tenant_id = ? AND fascicolo_id = ?", (tenant, fascicolo_id)) == []


def test_presidio_economico_scheduler_salta_tenant_fermo(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    calls: list[str] = []

    def fake_presidio(**kwargs):
        calls.append("run")
        return {
            "ok": True,
            "source": "repository_reali",
            "created": [],
            "createdCount": 0,
            "existingCount": 0,
            "missingBasisCount": 0,
            "processedDefined": 0,
            "contributiCheckedCount": 7,
            "contributiUpdatedCount": 0,
            "contributiMissingCount": 0,
            "documentAnalysisUpdatedCount": 0,
            "documentAnalysisCandidateCount": 0,
            "documentAnalysisPendingCount": 0,
            "statusDefinedUpdatedCount": 0,
            "skippedCount": 0,
        }

    monkeypatch.setattr("web.services.react_fascicoli_bridge.run_react_fascicoli_economic_presidio", fake_presidio)
    with app.test_request_context("/__test/presidio"):
        from web.services.fascicoli_presidi_runtime import run_fascicoli_document_economic_presidio_for_current_context

        first = run_fascicoli_document_economic_presidio_for_current_context(limit=25)
        second = run_fascicoli_document_economic_presidio_for_current_context(limit=25)

    assert calls == ["run"]
    assert first["contributiCheckedCount"] == 7
    assert second["idle"] is True
    assert second["contributiCheckedCount"] == 0

def test_l_indice_documentale_non_decifra_i_documenti_gia_letti(tmp_path: Path):
    """La raccolta delle sorgenti usa l'impronta nota: niente lettura né decifratura del file."""
    from pct.document_intelligence.sources import source_from_fascicolo_document

    aperture: list[str] = []

    def decifra(dati: bytes) -> bytes:
        aperture.append("decifrato")
        return dati

    root = tmp_path / "docs"
    root.mkdir()
    (root / "atto.pdf").write_bytes(PDF)
    documento = SimpleNamespace(id="d1", nome="atto.pdf", percorso="atto.pdf", dimensione_bytes=len(PDF), hash_sha256="e" * 64, hash_contenuto_sha256="e" * 64, tipo=SimpleNamespace(value="ATTO"), fonte_documento="", data_caricamento="2026-09-15")

    class Impronte:
        def __init__(self):
            self.imparate = []
        def nota(self, doc):
            return "f" * 64 if self.imparate else ""
        def impara(self, doc, sha, size=0):
            self.imparate.append(sha)

    impronte = Impronte()
    prima = source_from_fascicolo_document(tenant_id="t", fascicolo_id="F", document=documento, documents_root=root, decrypt=decifra, impronte=impronte)
    assert aperture == ["decifrato"] and impronte.imparate and prima.sha256 == impronte.imparate[0]
    seconda = source_from_fascicolo_document(tenant_id="t", fascicolo_id="F", document=documento, documents_root=root, decrypt=decifra, impronte=impronte)
    assert aperture == ["decifrato"]  # nessuna nuova decifratura
    assert seconda.sha256 == "f" * 64 and seconda.content_bytes is None and seconda.content_path == root / "atto.pdf"
    assert seconda.read_bytes() == PDF  # il contenuto resta disponibile a chi deve indicizzare
    # Impronta in chiaro dichiarata dal caricamento: neanche la prima lettura apre il file.
    dichiarato = SimpleNamespace(**{**documento.__dict__, "hash_contenuto_sha256": "c" * 64})
    aperture.clear()
    terza = source_from_fascicolo_document(tenant_id="t", fascicolo_id="F", document=dichiarato, documents_root=root, decrypt=decifra, impronte=None)
    assert aperture == [] and terza.sha256 == "c" * 64


def test_la_coda_ocr_rifiuta_i_documenti_gia_letti(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, documento_id = _seed(app)
    with app.app_context():
        from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        documento = next(d for d in fascicoli.get(fascicolo_id).documenti if d.id == documento_id)
        ocr_runtime = app.extensions["ocr_runtime"]
        prima = ocr_runtime.store.status_snapshot()["totale"]
        aggiorna_inventario(fascicoli.get(fascicolo_id), registro=registro, con_pec=False)
        oggetto = registro.oggetto(tenant, fascicolo_id, "documento", documento_id)
        assert oggetto is not None
        registro.segna_letto(tenant, fascicolo_id, oggetto, "ocr", esito={"caratteri": 10})
        ocr_runtime.enqueue(percorso=str(fascicoli.percorso_documento(fascicolo_id, documento_id)), hash_sha256=documento.hash_sha256, id_fasc=fascicolo_id, id_doc=documento_id, nome_doc="decreto.pdf", tipo_doc="ALTRO", index_path=app.config["SEARCH_INDEX"])
        assert ocr_runtime.store.status_snapshot()["totale"] == prima  # gia' letto: nessun job nuovo
        # La coda accetta solo un'impronta SHA-256 valida e corrente nell'inventario (ocr_runtime._registro_per_job).
        nuova = "c" * 64
        registro.registra_inventario(tenant, fascicolo_id, [Oggetto(tipo="documento", oggetto_id=documento_id, nome="decreto.pdf", sha256="b" * 64, sha256_archivio=nuova)])
        ocr_runtime.enqueue(percorso="x", hash_sha256=nuova, id_fasc=fascicolo_id, id_doc=documento_id, nome_doc="decreto.pdf", tipo_doc="ALTRO", index_path=app.config["SEARCH_INDEX"])
        assert ocr_runtime.store.status_snapshot()["totale"] == prima + 1  # contenuto cambiato: si rilegge


def test_anomalia_sulla_data_si_conferma_o_si_corregge_dall_endpoint(tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, documento_id = _seed(app)
    with app.app_context():
        from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente, registra_lettura, tenant_corrente

        registro = registro_corrente()
        tenant = tenant_corrente()
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        aggiorna_inventario(fascicolo, registro=registro, con_pec=False)
        oggetto = registro.oggetto(tenant, fascicolo_id, "documento", documento_id)
        assert oggetto is not None
        esito = registra_lettura(fascicolo, oggetto, "ocr", esito={"date_processuali": [{"raw_date": "1O/O3/2O26", "label": "udienza", "context": "udienza del 1O/O3/2O26"}], "date": ["31/02/2026"]})
        assert [a["codice"] for a in esito["anomalie"]] == ["corretta_da_ocr", "giorno_inesistente"]
    with app.test_client() as client:
        letture = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture", headers=HEADERS).get_json()["letture"]
        assert letture["anomalie_aperte"] == 2
        anomalia = next(a for a in letture["anomalie"] if a["codice"] == "corretta_da_ocr")
        assert anomalia["oggetto"] == "decreto.pdf" and anomalia["lettore_etichetta"] == "Testo e ricerca" and anomalia["valore_proposto"] == "10/03/2026"
        corretta = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/anomalie/{anomalia['id']}", json={"esito": "corretta", "valore": "11/03/2026"}, headers=HEADERS).get_json()
        assert corretta["ok"] is True and corretta["anomalia"]["stato"] == "corretta" and corretta["anomalia"]["valore_confermato"] == "11/03/2026"
        altra = next(a for a in letture["anomalie"] if a["codice"] == "giorno_inesistente")
        assert client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/anomalie/{altra['id']}", json={"esito": "ignorata"}, headers=HEADERS).get_json()["ok"] is True
        assert client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/anomalie/{altra['id']}", json={"esito": "corretta", "valore": ""}, headers=HEADERS).get_json()["ok"] is False
        dopo = client.get(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture", headers=HEADERS).get_json()["letture"]
        assert dopo["anomalie_aperte"] == 0
    with app.app_context():
        assert registro.correzioni(tenant, fascicolo_id) == {(documento_id, "udienza", "1O/O3/2O26"): "11/03/2026"}




def test_leggi_i_nuovi_chiude_ocr_sui_formati_non_ocr(tmp_path: Path):
    app = _app(tmp_path)
    with app.app_context():
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("PEC / EML", TipoFascicolo.CIVILE, nome_cliente="Anna Bianchi", tribunale="Tribunale di Torino", numero_rg="778", anno_rg=2026)
        documento = fascicoli.aggiungi_documento(
            fascicolo.id,
            nome_file="accettazione-deposito.eml",
            tipo=TipoDocumento.COMUNICAZIONE,
            contenuto=b"From: cancelleria@example.test\nSubject: ACCETTAZIONE DEPOSITO\n\nMessaggio PEC",
            hash_contenuto_sha256="e" * 64,
        )
    with app.test_client() as client:
        risposta = client.post(f"/api/v1/ui/fascicoli/{fascicolo.id}/letture/aggiorna", json={}, headers=HEADERS)
        assert risposta.status_code == 200
        payload = risposta.get_json()
        assert payload["ok"] is True
    with app.app_context():
        from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

        registro = registro_corrente()
        stato = registro.stato_fascicolo(tenant_corrente(), fascicolo.id, lettori=("ocr",))
        assert [(voce.letti, voce.da_leggere, voce.errori) for voce in stato.lettori] == [(1, 0, 0)]
        lettura = next(voce for voce in registro.letture(tenant_corrente(), fascicolo.id, lettore="ocr") if voce.oggetto_id == documento.id)
        assert lettura.stato == "letto"
        assert "OCR non necessario" in lettura.esito.get("motivo", "")

def test_leggi_i_nuovi_accoda_solo_cio_che_manca(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    fascicolo_id, _documento_id = _seed(app)
    from web.services import document_intelligence_runtime

    def solo_stato(*args, **kwargs):
        assert kwargs.get("process") is False, "la richiesta non deve estrarre o catalogare fonti"
        return {"total_documents": 1, "ready": 0, "queued": 0, "indexing": 0, "errors": 0, "stale": 0, "not_indexed": 1}

    monkeypatch.setattr(document_intelligence_runtime, "build_lex_indexing_summary_payload", solo_stato)
    monkeypatch.setattr(
        "web.services.archivio_letture_runtime.leggi_fascicolo",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("nessuna lettura nella richiesta")),
    )
    with app.test_client() as client:
        risposta = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/aggiorna", json={}, headers=HEADERS)
        assert risposta.status_code == 200
        payload = risposta.get_json()
        assert payload["ok"] is True
        assert payload["esito"]["da_leggere_prima"] == 1
        assert "errore" not in payload["esito"]["indice"]
        assert "errore" not in payload["esito"]["archivio"]
        assert payload["esito"]["metadati_accodati"] is True
        assert "messaggio" in payload["esito"] and "letture" in payload
        # Il presidio documentale legge le date con le lettere e le mette da confermare.
        assert isinstance(payload["letture"]["lettori"], list)



def test_leggi_i_nuovi_segnala_errore_se_la_coda_non_conferma(tmp_path: Path, monkeypatch):
    app = _app(tmp_path)
    fascicolo_id, _ = _seed(app)
    monkeypatch.setattr("web.services.archivio_letture_runtime.lettura_dopo_evento", lambda _fid: False)
    monkeypatch.setattr("web.services.document_intelligence_runtime.build_lex_indexing_summary_payload", lambda *a, **kw: {})
    with app.test_client() as client:
        risposta = client.post(f"/api/v1/ui/fascicoli/{fascicolo_id}/letture/aggiorna", json={}, headers=HEADERS)
    assert risposta.get_json()["ok"] is False
    assert risposta.get_json()["errore"] == "Aggiornamento delle letture non completato."


def test_get_letture_non_allinea_inventario_ne_scrive(monkeypatch, tmp_path: Path):
    app = _app(tmp_path)
    fascicolo_id, _documento_id = _seed(app)

    def vietata(*args, **kwargs):
        raise AssertionError("la GET /letture non deve registrare l’inventario")

    from pct.registro_letture import RegistroLetture

    lette = []
    leggi_dal_registro = RegistroLetture.letture

    def conta_letture(registro, tenant, id_fascicolo, **kwargs):
        lette.append(id_fascicolo)
        return leggi_dal_registro(registro, tenant, id_fascicolo, **kwargs)

    with app.app_context():
        fascicolo = app.extensions["core_runtime"]["get_fascicoli"]().get(fascicolo_id)
        with monkeypatch.context() as contesto:
            contesto.setattr(RegistroLetture, "letture", conta_letture)
            contesto.setattr("pct.registro_letture.repository.RegistroLetture.registra_inventario", vietata)
            contesto.setattr("web.services.registro_letture_runtime._righe_pec_collegate", vietata)
            from web.services.registro_letture_runtime import stato_letture_payload

            payload = stato_letture_payload(fascicolo, segna_visto=False)

    assert payload["degradato"] == []
    assert payload["oggetti"] == 0
    assert payload["archivio"]["lettura_automatica"]["da_leggere"] == 0
    assert lette == [fascicolo_id]


def test_indice_non_considera_invariato_documento_senza_impronta(monkeypatch):
    from web.services.document_intelligence_runtime import _registro_indice_documentale
    from web.services import registro_letture_runtime

    class Registro:
        def fascicolo_invariato(self, *args):
            return True

    monkeypatch.setattr(registro_letture_runtime, "registro_corrente", lambda: Registro())
    monkeypatch.setattr(registro_letture_runtime, "tenant_corrente", lambda: "studio")
    source = SimpleNamespace(metadata={}, source_id="documento", filename="atto.pdf",
                             sha256="", size_bytes=42)
    assert _registro_indice_documentale("fascicolo", [source])["invariato"] is False
    source.sha256 = "not-a-sha256"
    assert _registro_indice_documentale("fascicolo", [source])["invariato"] is False
    source.sha256 = "a" * 64
    assert _registro_indice_documentale("fascicolo", [source])["invariato"] is True


def test_indice_non_conferma_lettura_pronta_senza_testo():
    from web.services.document_intelligence_runtime import _registra_indice_documentale

    class Registro:
        def __init__(self):
            self.esiti = []
            self.fascicolo = {}
        def segna_letto(self, *args, **kwargs):
            self.esiti.append(kwargs)
        def segna_fascicolo(self, *args, **kwargs):
            self.fascicolo = kwargs

    registro = Registro()
    oggetto = Oggetto(tipo="documento", oggetto_id="doc", sha256="a" * 64)
    source = SimpleNamespace(metadata={}, source_id="doc", filename="atto.pdf",
                             safe_filename="atto.pdf", supported=True,
                             sha256="a" * 64, tenant_id="studio", fascicolo_id="fas")
    record = SimpleNamespace(tenant_id="studio", fascicolo_id="fas", status="ready",
                             sha256="a" * 64, current_version_id="v1", id="ai")
    service = SimpleNamespace(
        repository=SimpleNamespace(get_extracted_text=lambda *args: None),
        list_fascicolo_documents=lambda *args: [record],
    )
    summary = SimpleNamespace(source_errors=[], ready=1, errors=0)
    _registra_indice_documentale({"registro": registro, "tenant": "studio", "oggetti": [oggetto],
                                  "impronta": "x"}, summary, [source], service=service,
                                 tenant_id="studio", fascicolo_id="fas", user_context={})
    assert registro.esiti[0]["stato"] == "errore"
    assert registro.fascicolo["oggetti_letti"] == 0
