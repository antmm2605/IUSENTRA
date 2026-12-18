import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lex.contracts import LexRequest
from lex.context.builder import LexContextBuilder
from lex.context.document_context import load_document_context
from lex.providers.deterministic_provider import DeterministicProvider
from lex.retrieval.orchestrator import RetrievalOrchestrator
from lex.retrieval.sources.compliance import ComplianceSource
from lex.retrieval.sources.agenda import AgendaSource
from lex.retrieval.sources.scadenziario import ScadenziarioSource
from lex.context.studio_context import build_lex_studio_context
from lex.memory.conversation_state import (
    messages_with_effective_question,
    resolve_current_and_previous_user_messages,
)
from lex.retrieval.documenti import search_document_sources
from lex.retrieval.fascicoli import search_fascicolo_sources
from pct.clienti import GestioneClienti, Indirizzo, Recapiti, TipoCliente
from pct.fascicoli import EsitoDepositoPCT, GestioneFascicoli, TipoAttivita, TipoDocumento, TipoFascicolo
from pct.fatturazione import GestioneFatturazione, StatoParcella, VoceParcella
from pct.preventivi import GestionePreventivi, TipoVoce, VocePreventivo
from pct.soggetti import GestioneSoggetti, RuoloSoggetto, TipoSoggetto
from web.app import create_app


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_lex_scadenziario_tool_legge_data_scadenza(monkeypatch):
    from lex.tools import scadenziario_tool
    from lex.tools.scadenziario_tool import ScadenziarioTool

    class Store:
        def tutte(self):
            return [SimpleNamespace(id="sca-pec", titolo="Udienza da PEC", data_scadenza="2026-07-09")]

    monkeypatch.setattr(scadenziario_tool, "_get_scadenziario_store", lambda: Store())

    result = ScadenziarioTool().run(giorni=60)

    assert result["total"] == 1
    assert result["items"][0]["data_scadenza"] == "2026-07-09"


def test_lex_agenda_tool_legge_data_inizio(monkeypatch):
    from datetime import date, timedelta

    from lex.tools import agenda_tool
    from lex.tools.agenda_tool import AgendaTool

    # Data dinamica: con una data fissa il test smetteva di valere appena
    # superata (il filtro "futuri" scarta correttamente il passato).
    inizio = f"{(date.today() + timedelta(days=1)).isoformat()}T09:00:00"

    class Store:
        def tutti(self):
            return [SimpleNamespace(id="app-pec", titolo="Presidio PEC", data_inizio=inizio)]

    monkeypatch.setattr(agenda_tool, "_get_agenda_store", lambda: Store())

    result = AgendaTool().run(futuri=True)

    assert result["total"] == 1
    assert result["items"][0]["data_inizio"] == inizio


def test_lex_agenda_tool_filtra_giorni_senza_ripescare_vecchi_eventi(monkeypatch):
    from datetime import date, timedelta

    from lex.tools import agenda_tool
    from lex.tools.agenda_tool import AgendaTool

    today = date.today()

    class Store:
        def tutti(self):
            return [
                SimpleNamespace(id="old", titolo="Vecchio evento", data_ora="2014-06-27T08:00:00"),
                SimpleNamespace(id="pec", titolo="Presidio PEC", data_ora=f"{today.isoformat()}T09:00:00"),
                SimpleNamespace(id="late", titolo="Evento fuori periodo", data_ora=f"{(today + timedelta(days=90)).isoformat()}T09:00:00"),
            ]

    monkeypatch.setattr(agenda_tool, "_get_agenda_store", lambda: Store())

    result = AgendaTool().run(giorni=60)

    assert result["total"] == 1
    assert result["items"][0]["id"] == "pec"


def _write_studio_config(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "studio": {
                    "nome": "Studio Lex Test",
                    "avvocato": "Avv. Lex",
                    "indirizzo": "Via Roma 12",
                    "city": "Taurianova",
                    "province": "RC",
                    "telefono": "0966 123456",
                    "email": "studio@example.it",
                },
                "pec": {
                    "indirizzo": "studio@pec.example.it",
                    "password": "segreta",
                    "smtp_host": "smtp.pec.aruba.it",
                    "smtp_port": 465,
                    "imap_host": "imaps.pec.aruba.it",
                    "imap_port": 993,
                    "use_ssl": True,
                },
                "smtp": {
                    "host": "smtp.office365.com",
                    "port": 587,
                    "username": "studio@example.it",
                    "from_address": "studio@example.it",
                    "from_name": "Studio Lex Test",
                    "use_tls": True,
                },
                "ai": {
                    "enabled": True,
                    "base_url": "http://127.0.0.1:11434/api",
                    "auto_bootstrap": True,
                    "chat_model": "gemma3:1b",
                    "embed_model": "embeddinggemma:300m",
                    "keep_alive": "10m",
                    "auto_index_documents": True,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _cfg_web(tmp_path: Path) -> dict:
    return {
        "TESTING": True,
        "MULTI_TENANT": False,
        "STORAGE_MODE_DEFAULT": "json",
        "SECRET_KEY": "test",
        "AUTH_DB": str(tmp_path / "utenti.json"),
        "AUDIT_DB": str(tmp_path / "audit.json"),
        "CLIENTI_DB": str(tmp_path / "clienti.json"),
        "CONDIVISIONI_DB": str(tmp_path / "condivisioni.json"),
        "FASCICOLI_DB": str(tmp_path / "fascicoli.json"),
        "FASCICOLI_DOCS": str(tmp_path / "docs"),
        "FASCICOLI_ARCH": str(tmp_path / "arch"),
        "AGENDA_DB": str(tmp_path / "agenda.json"),
        "CALENDAR_SYNC_DB": str(tmp_path / "calendar_sync.json"),
        "SCADENZIARIO_DB": str(tmp_path / "scadenze.json"),
        "MESSAGGI_DB": str(tmp_path / "messaggi.json"),
        "EMAIL_CASELLA_DB": str(tmp_path / "email" / "casella.json"),
        "SEARCH_INDEX": str(tmp_path / "search.db"),
        "SOGGETTI_DB": str(tmp_path / "soggetti.json"),
        "SOGGETTI_PARTI_DB": str(tmp_path / "parti.json"),
        "PST_IMPORT_DIR": str(tmp_path / "pst_import"),
        "VALIDATION_RUNS_DB": str(tmp_path / "validation_runs.json"),
        "LEGAL_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "motori.json"),
        "NORMATIVE_TABLES_DB": str(tmp_path / "intelligence" / "tabelle_normative.json"),
        "GIURISPRUDENZA_DB": str(tmp_path / "intelligence" / "giurisprudenza.json"),
        "WORKSPACE_INTELLIGENCE_DB": str(tmp_path / "intelligence" / "workspace_intelligence.json"),
        "TEMPLATE_ATTI_DB": str(tmp_path / "template_atti" / "templates.json"),
        "TEMPLATE_ATTI_PREFS_DB": str(tmp_path / "template_atti" / "editor_layout.json"),
        "REDACTION_ASSISTANT_DB": str(tmp_path / "intelligence" / "assistente_redazionale.json"),
        "PREVENTIVI_DB": str(tmp_path / "preventivi" / "preventivi.json"),
        "FATTURAZIONE_DB": str(tmp_path / "fatturazione" / "parcelle.json"),
        "LOCAL_AI_DB": str(tmp_path / "intelligence" / "local_ai.db"),
        "LOCAL_AI_POLICY": str(REPO_ROOT / "config" / "ai-policy.json"),
        "LOCAL_AI_MODELS_DIR": str(tmp_path / "intelligence" / "models"),
        "STUDIO_CONFIG": str(tmp_path / "config" / "studio.json"),
        "UFFICI_GIUDIZIARI_DB": str(tmp_path / "uffici" / "uffici_giudiziari.json"),
        "PDP_PENALE_DB": str(tmp_path / "penale" / "pdp_penale.db"),
        "TELEMATICO_DB": str(tmp_path / "telematico" / "workflow.db"),
        "PORTALE_DB": str(tmp_path / "portale" / "portali.json"),
        "PORTALE_UPLOADS": str(tmp_path / "portale" / "uploads"),
    }


def _app_lex_sql(tmp_path: Path):
    from pct.document_intelligence.preparation import prepare_document_ai_schema
    from web.services.storage_runtime import get_request_studio_db

    _write_studio_config(tmp_path / "config" / "studio.json")
    config_path = tmp_path / "config" / "studio.json"
    studio = json.loads(config_path.read_text(encoding="utf-8"))
    studio["ai"].update(enabled=False, auto_bootstrap=False, auto_index_documents=False)
    config_path.write_text(json.dumps(studio), encoding="utf-8")
    app = create_app({
        **_cfg_web(tmp_path),
        "STORAGE_MODE_DEFAULT": "SQLITE",
        "SQLITE_MODE": True,
        "TENANTS_REGISTRY": str(tmp_path / "tenants.json"),
        "REGISTRO_LETTURE_DB": str(tmp_path / "intelligence" / "registro_letture.db"),
        "SENTENZA_ECONOMIC_DB": str(tmp_path / "economico" / "sentenza_economic.db"),
    })
    with app.app_context():
        prepare_document_ai_schema(
            get_request_studio_db(app.config["FASCICOLI_DB"]), app.config["FASCICOLI_DB"],
            backup_dir=tmp_path / "preparazione_documenti",
        )
    return app


def test_lex_blueprint_keeps_assistente_endpoints(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))

    rules = {rule.rule: rule.endpoint for rule in app.url_map.iter_rules()}

    assert "/api/assistente/context" in rules
    assert rules["/api/assistente/context"] == "assistente.assistente_context"
    assert "/api/assistente/chat" in rules
    assert rules["/api/assistente/chat"] == "assistente.assistente_chat"


def test_lex_memory_rewrites_last_user_message_only_when_needed():
    current, previous, history = resolve_current_and_previous_user_messages(
        explicit_question="",
        messages=[
            {"role": "user", "content": "ultime sentenze civili recenti di Cassazione"},
            {"role": "assistant", "content": "Controllo le pronunce piu' recenti."},
            {"role": "user", "content": "la puoi scaricare in pdf"},
        ],
    )

    rewritten = messages_with_effective_question(
        history + [{"role": "user", "content": current}],
        effective_question="ultime sentenze civili recenti di Cassazione la puoi scaricare in pdf",
        original_question=current,
    )

    assert current == "la puoi scaricare in pdf"
    assert previous == "ultime sentenze civili recenti di Cassazione"
    assert rewritten[-1]["content"] == "ultime sentenze civili recenti di Cassazione la puoi scaricare in pdf"


def test_lex_context_builder_adds_structured_sections():
    builder = LexContextBuilder()

    payload = builder.build(
        question="udienze di oggi",
        mode="general",
        pratica_id="",
        fascicolo_id="",
        history_messages=[],
        routing=type("Routing", (), {"is_daily_overview": False})(),
        build_studio_context=lambda *args, **kwargs: {"prompt_block": "", "sources": []},
        build_today_summary=lambda **kwargs: {"prompt_block": "", "sources": []},
    )

    assert "structured_context" in payload
    assert set(payload["structured_context"].keys()) >= {
        "fascicolo",
        "documenti",
        "fascicolo_sezioni",
        "agenda",
        "scadenze",
        "anagrafica",
        "mode",
    }


@pytest.mark.parametrize("estensione", ("p7m", "pm7"))
def test_lex_document_context_detached_non_letto_non_apre_originale_o_versioni(tmp_path: Path, monkeypatch, estensione):
    from asn1crypto import algos, cms

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fascicolo = gestione_fascicoli.nuovo("RG 188/2026", TipoFascicolo.CIVILE)
    pdf_bytes = b"%PDF-1.4\n% lex\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    documento = gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "comparsa.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        pdf_bytes,
        caricato_da="admin",
    )
    signed = cms.SignedData(
        {
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data"},
            "signer_infos": [],
        }
    )
    gestione_fascicoli.sostituisci_documento(
        fascicolo.id,
        documento.id,
        nome_file=f"comparsa.pdf.{estensione}",
        contenuto=cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump(),
        caricato_da="admin",
    )
    gestione_fascicoli.segna_firmato(fascicolo.id, documento.id)

    corrente = gestione_fascicoli.get(fascicolo.id).documenti[0]
    assert corrente.versioni
    originali = {gestione_fascicoli.percorso_documento(fascicolo.id, corrente.id).resolve()}
    originali.update((Path(gestione_fascicoli.documents_dir) / versione.percorso).resolve()
                     for versione in corrente.versioni)
    aperture = []
    read_bytes = Path.read_bytes

    def conta_aperture(path):
        if path.resolve() in originali:
            aperture.append(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", conta_aperture)
    # Il solo app context non rappresenta una richiesta autenticata a DocumentAI.
    # L'esistenza dell'originale detached non autorizza una lettura implicita.
    with app.app_context():
        for _ in range(2):
            [riga] = load_document_context(pratica_id=fascicolo.id, fascicolo_id=fascicolo.id)
            assert riga["id"] == corrente.id
            assert not riga.get("lex_read")
            assert riga["signed_status"] is None
            assert riga["signed_ui"] is None
            assert riga["ai_readable"] is False
    assert aperture == []


@pytest.mark.parametrize("estensione", ("p7m", "pm7"))
def test_lex_document_context_firmati_riusa_solo_testo_corrente_sql(tmp_path: Path, monkeypatch, estensione):
    from contextlib import closing
    from hashlib import sha256
    import sqlite3

    from asn1crypto import algos, cms
    from flask import g

    from pct.document_crypto import encrypt_doc
    from web.services import document_intelligence_runtime as runtime
    from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente, tenant_corrente
    from web.services.storage_runtime import get_request_studio_db

    monkeypatch.setenv("PCT_DOC_KEY", "chiave-sintetica-firmati-lex")
    app = _app_lex_sql(tmp_path)
    utente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
    prima = "Memoria firmata: conclusioni della prima versione, lette dal motore documentale nativo."
    seconda = "Memoria firmata: conclusioni aggiornate dopo la modifica del solo documento."
    nome = f"memoria.txt.{estensione}"

    def busta(testo):
        signed = cms.SignedData({
            "version": "v1",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": {"content_type": "data", "content": testo.encode("utf-8")},
            "signer_infos": [],
        })
        return cms.ContentInfo({"content_type": "signed_data", "content": signed}).dump()

    originali = set()

    def registra_percorsi(fascicoli, fascicolo_id, documento_id):
        corrente = next(doc for doc in fascicoli.get(fascicolo_id).documenti if doc.id == documento_id)
        assert corrente.versioni
        originali.add(fascicoli.percorso_documento(fascicolo_id, documento_id).resolve())
        originali.update((Path(fascicoli.documents_dir) / versione.percorso).resolve()
                         for versione in corrente.versioni)

    def indicizza(testo_atteso):
        esito = runtime.build_lex_indexing_summary_payload(
            fascicolo.id, process=True, apply_automations=False, aggiorna_catalogo=False,
        )
        assert esito["ready"] == 1, esito
        service = runtime.build_document_ai_service(read_only=True)
        records = service.list_fascicolo_documents(
            runtime.document_ai_tenant_id(), fascicolo.id, runtime.document_ai_user_context(),
        )
        impronta = sha256(busta(testo_atteso)).hexdigest()
        record = next(item for item in records if item.status == "ready" and item.sha256 == impronta)
        estratto = service.get_fascicolo_document_text(
            runtime.document_ai_tenant_id(), fascicolo.id, record.id, runtime.document_ai_user_context(),
        )
        assert estratto.text == testo_atteso
        assert estratto.version_id
        return estratto.version_id

    # È un comando esplicito al worker nativo: estrazione, SQL e controllore reali.
    with app.test_request_context("/fascicoli/lettura", method="POST"):
        g.utente_corrente = utente
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("Contenuto firmato corrente per Lex", TipoFascicolo.CIVILE)
        documento = fascicoli.aggiungi_documento(
            fascicolo.id, "memoria.txt", TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_doc(b"Originale precedente conservato fra le versioni."), caricato_da="admin",
        )
        fascicoli.sostituisci_documento(
            fascicolo.id, documento.id, nome, encrypt_doc(busta(prima)), caricato_da="admin",
        )
        aggiorna_inventario(fascicoli.get(fascicolo.id), con_pec=False)
        versione_prima = indicizza(prima)
        registra_percorsi(fascicoli, fascicolo.id, documento.id)
        studio_path = get_request_studio_db(app.config["FASCICOLI_DB"]).db_path

    read_bytes = Path.read_bytes

    def consulta_senza_originali():
        aperture = []

        def conta_aperture(path):
            if path.resolve() in originali:
                aperture.append(path)
            return read_bytes(path)

        with closing(sqlite3.connect(studio_path)) as studio_db, closing(
            sqlite3.connect(app.config["REGISTRO_LETTURE_DB"])
        ) as registro_db:
            connessioni = (studio_db, registro_db)
            prima_sql = [conn.execute("PRAGMA data_version").fetchone()[0] for conn in connessioni]
            righe = []
            with monkeypatch.context() as osservazione:
                osservazione.setattr(Path, "read_bytes", conta_aperture)
                for _ in range(2):
                    # Contesto di richiesta POST: non si simula un GET né una
                    # risposta HTTP dell'orchestratore. Si compone il suo consumer.
                    with app.test_request_context("/api/assistente/context", method="POST"):
                        g.utente_corrente = utente
                        [riga] = load_document_context(fascicolo_id=fascicolo.id)
                        assert riga["id"] == documento.id
                        assert riga["signed_status"] is None
                        assert riga["signed_ui"] is None
                        righe.append(riga)
            dopo_sql = [conn.execute("PRAGMA data_version").fetchone()[0] for conn in connessioni]
        assert (aperture, dopo_sql) == ([], prima_sql)
        return righe

    for riga in consulta_senza_originali():
        assert riga["lex_index_status"] == "ready"
        assert riga["lex_read"] is True
        assert riga["ai_readable"] is True
        assert riga["lex_text_excerpt"] == prima
        assert riga["lex_version_id"] == versione_prima

    with app.test_request_context("/fascicoli/lettura", method="POST"):
        g.utente_corrente = utente
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicoli.sostituisci_documento(
            fascicolo.id, documento.id, nome, encrypt_doc(busta(seconda)), caricato_da="admin",
        )
        aggiorna_inventario(fascicoli.get(fascicolo.id), con_pec=False)
        registra_percorsi(fascicoli, fascicolo.id, documento.id)

    for riga in consulta_senza_originali():
        assert riga["lex_index_status"] == "not_indexed"
        assert not riga.get("lex_read")
        assert riga["ai_readable"] is False
        assert not riga.get("lex_text_excerpt")
        assert not riga.get("lex_version_id")

    with app.test_request_context("/fascicoli/lettura", method="POST"):
        g.utente_corrente = utente
        versione_seconda = indicizza(seconda)
    assert versione_seconda != versione_prima
    for riga in consulta_senza_originali():
        assert riga["lex_index_status"] == "ready"
        assert riga["lex_read"] is True
        assert riga["ai_readable"] is True
        assert riga["lex_text_excerpt"] == seconda
        assert riga["lex_version_id"] == versione_seconda

    # Archivio di un altro studio: stessi nome e bytes, nessun esito ereditato.
    altro_app = _app_lex_sql(tmp_path / "altro-studio")
    with altro_app.test_request_context("/api/assistente/context", method="POST"):
        g.utente_corrente = utente
        altro_archivio = altro_app.extensions["core_runtime"]["get_fascicoli"]()
        altro_fascicolo = altro_archivio.nuovo("Altro studio", TipoFascicolo.CIVILE)
        altro_documento = altro_archivio.aggiungi_documento(
            altro_fascicolo.id, nome, TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_doc(busta(seconda)), caricato_da="admin",
        )
        aggiorna_inventario(altro_archivio.get(altro_fascicolo.id), con_pec=False)
        assert registro_corrente().oggetto(
            tenant_corrente(), altro_fascicolo.id, "documento", altro_documento.id,
        ) is not None
        assert runtime.build_document_ai_service(read_only=True).list_fascicolo_documents(
            runtime.document_ai_tenant_id(), altro_fascicolo.id, runtime.document_ai_user_context(),
        ) == []
        percorso_altro = altro_archivio.percorso_documento(altro_fascicolo.id, altro_documento.id).resolve()
    aperture_altro = []

    def conta_altro(path):
        if path.resolve() in originali or path.resolve() == percorso_altro:
            aperture_altro.append(path)
        return read_bytes(path)

    with monkeypatch.context() as osservazione:
        osservazione.setattr(Path, "read_bytes", conta_altro)
        with altro_app.test_request_context("/api/assistente/context", method="POST"):
            g.utente_corrente = utente
            assert load_document_context(fascicolo_id=fascicolo.id) == []
            [riga] = load_document_context(fascicolo_id=altro_fascicolo.id)
            assert riga["id"] == altro_documento.id
            assert riga["lex_index_status"] == "not_indexed"
            assert riga["ai_readable"] is False
            assert not riga.get("lex_read")
            assert not riga.get("lex_text_excerpt")
            assert riga["signed_status"] is None
            assert riga["signed_ui"] is None
    assert aperture_altro == []


def test_lex_document_context_non_indicizza_durante_apertura_fascicolo(tmp_path: Path, monkeypatch):
    from contextlib import closing
    from hashlib import sha256
    import sqlite3

    from flask import g
    from pct.document_crypto import encrypt_doc

    from web.services import document_intelligence_runtime as runtime
    from web.services.registro_letture_runtime import aggiorna_inventario, registro_corrente, tenant_corrente
    from web.services.storage_runtime import get_request_studio_db

    monkeypatch.setenv("PCT_DOC_KEY", "chiave-sintetica-del-test-lex")
    app = _app_lex_sql(tmp_path)
    utente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
    contenuto_corrente = b"Memoria della versione attuale"
    testo_indicizzato = (b"Testo esatto del documento collegato. " * 100).rstrip()
    with app.test_request_context("/fascicoli/lettura", method="POST"):
        g.utente_corrente = utente
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo("RG 401/2026", TipoFascicolo.CIVILE)
        cambiato = fascicoli.aggiungi_documento(
            fascicolo.id,
            "memoria.txt",
            TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_doc(b"Versione superata"),
            caricato_da="admin",
        )
        collegato = fascicoli.aggiungi_documento(
            fascicolo.id, "atto-collegato.txt", TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_doc(testo_indicizzato), caricato_da="admin",
        )
        esito = runtime.build_lex_indexing_summary_payload(
            fascicolo.id, process=True, apply_automations=False, aggiorna_catalogo=False,
        )
        assert esito["ready"] == 2, esito
        service = runtime.build_document_ai_service(read_only=True)
        assert runtime.document_ai_tenant_id() == tenant_corrente() == "single-studio"
        record = next(item for item in service.list_fascicolo_documents(
            tenant_corrente(), fascicolo.id, runtime.document_ai_user_context(),
        ) if item.sha256 == sha256(testo_indicizzato).hexdigest())
        estratto_indicizzato = service.get_fascicolo_document_text(
            tenant_corrente(), fascicolo.id, record.id, runtime.document_ai_user_context(),
        )
        assert estratto_indicizzato.text == testo_indicizzato.decode()
        versione_indicizzata = estratto_indicizzato.version_id
        assert versione_indicizzata
        fascicoli.sostituisci_documento(
            fascicolo.id, cambiato.id, cambiato.nome, encrypt_doc(contenuto_corrente), caricato_da="admin",
        )
        corrente = fascicoli.get(fascicolo.id)
        cambiato = next(documento for documento in corrente.documenti if documento.id == cambiato.id)
        aggiorna_inventario(corrente, con_pec=False)
        assert not registro_corrente().oggetto(
            tenant_corrente(), fascicolo.id, "documento", cambiato.id,
        ).sha256
        originali = {fascicoli.percorso_documento(fascicolo.id, documento.id).resolve()
                     for documento in corrente.documenti}
        studio_path = get_request_studio_db(app.config["FASCICOLI_DB"]).db_path

    chiamate: list[dict[str, object]] = []
    riepilogo_nativo = runtime.build_lex_indexing_summary_payload

    def riepilogo(_fascicolo_id: str, **kwargs):
        chiamate.append(dict(kwargs))
        return riepilogo_nativo(_fascicolo_id, **kwargs)

    aperture = []
    read_bytes = Path.read_bytes

    def conta_aperture(path):
        if path.resolve() in originali:
            aperture.append(path)
        return read_bytes(path)

    monkeypatch.setattr(runtime, "build_lex_indexing_summary_payload", riepilogo)
    monkeypatch.setattr(Path, "read_bytes", conta_aperture)
    with closing(sqlite3.connect(studio_path)) as studio_db, closing(
        sqlite3.connect(app.config["REGISTRO_LETTURE_DB"])
    ) as registro_db:
        connessioni = (studio_db, registro_db)
        prima = [conn.execute("PRAGMA data_version").fetchone()[0] for conn in connessioni]
        for giro in range(2):
            with app.test_request_context("/fascicoli/lettura"):
                g.utente_corrente = utente
                fonti = runtime.collect_document_ai_sources_for_fascicolo(
                    fascicolo.id, allow_content_read=False,
                )
                if giro == 0:
                    assert {fonte.source_id: fonte.sha256 for fonte in fonti} == {
                        cambiato.id: cambiato.hash_sha256,
                        collegato.id: sha256(testo_indicizzato).hexdigest(),
                    }
                rows = load_document_context(fascicolo_id=fascicolo.id)
                for limite, attesi in ((1, 1), ("1", 1), (0, 2), (-1, 2), ("non-numerico", 2)):
                    limitate = load_document_context(fascicolo_id=fascicolo.id, limit=limite)
                    assert limitate == rows[:attesi]
                assert load_document_context(fascicolo_id="fascicolo-assente") == []
        dopo = [conn.execute("PRAGMA data_version").fetchone()[0] for conn in connessioni]
        assert (aperture, dopo) == ([], prima)

    per_id = {row["id"]: row for row in rows}
    assert per_id[cambiato.id]["lex_index_status"] == "not_indexed"
    assert per_id[cambiato.id]["ai_readable"] is True
    assert not per_id[cambiato.id].get("lex_text_excerpt")
    assert per_id[collegato.id]["lex_index_status"] == "ready"
    assert per_id[collegato.id]["ai_readable"] is True
    assert per_id[collegato.id]["lex_text_excerpt"] == testo_indicizzato.decode()[:2400].rstrip() + "..."
    assert per_id[collegato.id]["lex_text_chars"] == len(testo_indicizzato.decode())
    assert per_id[collegato.id]["lex_version_id"] == versione_indicizzata
    assert chiamate
    assert all(chiamata["process"] is False for chiamata in chiamate)
    assert all(chiamata["retry_errors"] is False for chiamata in chiamate)
    assert all(chiamata["apply_automations"] is False for chiamata in chiamate)


def _seed_lex_fascicolo_workspace(tmp_path: Path, *, sql: bool = False) -> tuple[object, str]:
    from pct.agenda import TipoAppuntamento
    from pct.scadenziario import TipoTermine
    from web.helpers import get_agenda, get_scadenziario

    if sql:
        app = _app_lex_sql(tmp_path)
        with app.app_context():
            gestione_fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
    else:
        _write_studio_config(tmp_path / "config" / "studio.json")
        app = create_app(_cfg_web(tmp_path))
        gestione_fascicoli = GestioneFascicoli(
            db_path=str(tmp_path / "fascicoli.json"),
            documents_dir=str(tmp_path / "docs"),
            archive_dir=str(tmp_path / "arch"),
        )
    fascicolo = gestione_fascicoli.nuovo("RG 250/2026", TipoFascicolo.CIVILE)
    fascicolo.nome_cliente = "Mario Rossi"
    fascicolo.oggetto = "Opposizione a decreto ingiuntivo"
    fascicolo.tribunale = "Tribunale di Milano"
    gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "comparsa.txt" if sql else "comparsa.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"Comparsa sintetica collegata al fascicolo di prova." if sql else b"%PDF-1.4\n%%EOF",
        caricato_da="admin",
        data_documento="2026-04-01",
    )
    gestione_fascicoli.aggiungi_documento(
        fascicolo.id,
        "istanza-rinvio.txt" if sql else "istanza-rinvio.pdf",
        TipoDocumento.ALLEGATO,
        b"Istanza sintetica di rinvio collegata al fascicolo di prova." if sql else b"%PDF-1.4\n%%EOF",
        caricato_da="admin",
        data_documento="2026-04-02",
        note="Istanza di rinvio udienza",
    )
    gestione_fascicoli.aggiungi_attivita(
        fascicolo.id,
        TipoAttivita.DEPOSITO_ATTI,
        "2026-04-03",
        "Deposito comparsa",
        descrizione="Deposito telematico comparsa di risposta",
    )
    gestione_fascicoli.aggiungi_attivita(
        fascicolo.id,
        TipoAttivita.COMUNICAZIONE_CANCELLERIA,
        "2026-04-04",
        "Comunicazione esito",
        descrizione="Comunicazione di cancelleria ricevuta via PEC",
    )
    gestione_fascicoli.aggiungi_attivita(
        fascicolo.id,
        TipoAttivita.UDIENZA,
        "2026-05-10",
        "Udienza istruttoria",
        descrizione="Comparizione parti",
    )
    fascicolo.depositi_pct.extend(
        [
            EsitoDepositoPCT(
                id="DEP-COMM-01",
                timestamp="2026-04-05T09:00:00",
                stato="ACCETTATO_CANCELLERIA",
                tipo_atto="COMUNICAZIONE_CANCELLERIA",
                pec_destinatario="tribunale@example.it",
                messaggio="Comunicazione cancelleria su esito controlli",
                note="Comunicazione cancelleria acquisita da PST",
            ),
            EsitoDepositoPCT(
                id="DEP-IST-01",
                timestamp="2026-04-06T11:30:00",
                stato="ACCETTATO_CANCELLERIA",
                tipo_atto="ISTANZA",
                pec_destinatario="tribunale@example.it",
                messaggio="Istanza di rinvio",
                note="Istanza di rinvio depositata",
            ),
        ]
    )
    gestione_fascicoli._salva()

    with app.app_context():
        get_agenda().aggiungi(
            "Udienza istruttoria",
            TipoAppuntamento.UDIENZA,
            "2026-05-10T10:00:00",
            procedimento=fascicolo.id,
            tribunale="Tribunale di Milano",
            luogo="Aula 12",
            note="Preparare fascicolo e note d'udienza",
        )
        get_scadenziario().nuova(
            titolo="Termine note autorizzate",
            tipo=TipoTermine.ALTRO,
            data_scadenza="2026-05-08",
            id_fascicolo=fascicolo.id,
            descrizione="Deposito note autorizzate",
        )

    if sql:
        from flask import g
        from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

        with app.test_request_context("/fascicoli/lettura", method="POST"):
            g.utente_corrente = SimpleNamespace(id="admin", username="admin", ha_permesso=lambda _: True)
            esito = build_lex_indexing_summary_payload(
                fascicolo.id, process=True, apply_automations=False, aggiorna_catalogo=False,
            )
            assert esito["ready"] == 2, esito

    return app, fascicolo.id


def _seed_lex_operational_runtime(tmp_path: Path) -> tuple[object, str]:
    from pct.agenda import TipoAppuntamento
    from pct.scadenziario import TipoTermine
    from web.helpers import get_agenda, get_scadenziario

    cfg = _cfg_web(tmp_path)
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(cfg)

    clienti = GestioneClienti(db_path=cfg["CLIENTI_DB"])
    cliente = clienti.nuovo(
        TipoCliente.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501Z",
    )
    clienti.aggiorna(
        cliente.id,
        indirizzo_residenza=Indirizzo(via="Via Roma 12", comune="Milano"),
        recapiti=Recapiti(email="mario.rossi@example.it"),
    )

    fascicoli = GestioneFascicoli(
        db_path=cfg["FASCICOLI_DB"],
        documents_dir=cfg["FASCICOLI_DOCS"],
        archive_dir=cfg["FASCICOLI_ARCH"],
    )
    fascicolo = fascicoli.nuovo(
        "RG 410/2026",
        TipoFascicolo.CIVILE,
        id_cliente=cliente.id,
        nome_cliente=cliente.nome_completo,
        tribunale="Tribunale di Milano",
        numero_rg="410",
        anno_rg=2026,
        controparte="Beta S.r.l.",
        oggetto="Atto di citazione per recupero crediti",
        data_prima_udienza="2026-06-10",
        data_notifica_citazione="2026-04-03",
    )
    fascicolo.avvocato_referente = "Avv. Lex"
    fascicoli.aggiungi_documento(
        fascicolo.id,
        "atto_citazione.pdf",
        TipoDocumento.ATTO_GIUDIZIARIO,
        b"%PDF-1.4\n%%EOF",
        caricato_da="admin",
        data_documento="2026-04-02",
    )
    fascicoli._salva()

    soggetti = GestioneSoggetti(
        soggetti_path=cfg["SOGGETTI_DB"],
        parti_path=cfg["SOGGETTI_PARTI_DB"],
    )
    assistito = soggetti.crea(
        TipoSoggetto.PERSONA_FISICA,
        nome="Mario",
        cognome="Rossi",
        codice_fiscale="RSSMRA80A01H501Z",
        id_cliente=cliente.id,
    )
    controparte = soggetti.crea(
        TipoSoggetto.PERSONA_GIURIDICA,
        ragione_sociale="Beta S.r.l.",
        partita_iva="01234567890",
    )
    soggetti.aggiungi_parte(fascicolo.id, assistito.id, RuoloSoggetto.ASSISTITO, note="Parte attrice")
    soggetti.aggiungi_parte(fascicolo.id, controparte.id, RuoloSoggetto.CONTROPARTE, note="Controparte convenuta")

    preventivi = GestionePreventivi(cfg["PREVENTIVI_DB"])
    preventivo = preventivi.crea_preventivo(
        id_cliente=cliente.id,
        id_fascicolo=fascicolo.id,
        oggetto="Atto di citazione recupero crediti",
        voci=[VocePreventivo(descrizione="Compenso introduttivo", importo=1200.0, tipo=TipoVoce.ONORARIO)],
        creato_da="admin",
        id_pratica="atto_citazione",
        area_pratica="Civile",
        tipo_compenso="Per fasi processuali (D.M. 55/2014)",
    )
    preventivi.crea_conferimento(
        id_cliente=cliente.id,
        id_preventivo=preventivo.id,
        id_fascicolo=fascicolo.id,
        oggetto="Conferimento incarico recupero crediti",
        avvocato_referente="Avv. Lex",
        creato_da="admin",
        compenso_pattuito=preventivo.totale,
        id_pratica="atto_citazione",
        area_pratica="Civile",
        tipo_compenso="Per fasi processuali (D.M. 55/2014)",
    )

    fatturazione = GestioneFatturazione(cfg["FATTURAZIONE_DB"])
    parcella = fatturazione.crea(
        id_cliente=cliente.id,
        id_fascicolo=fascicolo.id,
        id_preventivo=preventivo.id,
        creato_da="admin",
        data_scadenza="2026-05-20",
        voci=[VoceParcella(descrizione="Acconto professionale", prezzo_unitario=600.0)],
        id_pratica="atto_citazione",
        area_pratica="Civile",
    )
    fatturazione.cambia_stato(parcella.id, StatoParcella.EMESSA)

    with app.app_context():
        procedimento = getattr(fascicolo, "rg_completo", "") or f"{fascicolo.numero_rg}/{fascicolo.anno_rg}"
        get_agenda().aggiungi(
            "Udienza comparizione parti",
            TipoAppuntamento.UDIENZA,
            "2026-06-10T09:30:00",
            procedimento=procedimento,
            id_cliente=cliente.id,
            tribunale="Tribunale di Milano",
            luogo="Aula 4",
            note="Preparare fascicolo e note finali",
        )
        get_scadenziario().nuova(
            titolo="Deposita prova notifica",
            tipo=TipoTermine.DEPOSITO_MEMORIA,
            data_scadenza="2026-05-18",
            id_fascicolo=fascicolo.id,
            descrizione="Produzione prova notificatoria",
        )

    return app, fascicolo.id



def test_lex_indice_nativo_distingue_il_testo_della_versione_corrente(tmp_path: Path):
    from flask import g

    from web.helpers import get_fascicoli
    from web.services.document_intelligence_runtime import build_lex_indexing_summary_payload

    app = _app_lex_sql(tmp_path)
    prima = "Prima edizione con argomento sostituito dopo la revisione."
    seconda = "Seconda edizione con conclusioni modificate dopo il riesame."
    with app.test_request_context("/fascicoli/lettura", method="POST"):
        g.utente_corrente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
        fascicoli = get_fascicoli()
        fascicolo = fascicoli.nuovo("Verifica archivio per versione", TipoFascicolo.CIVILE)
        documento = fascicoli.aggiungi_documento(fascicolo.id, "memoria.txt", TipoDocumento.ALLEGATO, prima.encode())

        def leggi():
            [riga] = load_document_context(fascicolo_id=fascicolo.id)
            assert riga["id"] == documento.id
            return riga

        def indicizza():
            esito = build_lex_indexing_summary_payload(
                fascicolo.id, process=True, apply_automations=False, aggiorna_catalogo=False,
            )
            assert esito["ready"] == 1, esito

        indicizza()
        assert leggi()["lex_text_excerpt"] == prima
        fascicoli.sostituisci_documento(fascicolo.id, documento.id, documento.nome, seconda.encode())
        non_indicizzata = leggi()
        assert non_indicizzata["lex_index_status"] == "not_indexed"
        assert not non_indicizzata.get("lex_text_excerpt")
        indicizza()
        assert leggi()["lex_text_excerpt"] == seconda


def test_lex_document_context_non_taglia_fascicolo_con_piu_di_otto_documenti(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    gestione_fascicoli = GestioneFascicoli(
        db_path=str(tmp_path / "fascicoli.json"),
        documents_dir=str(tmp_path / "docs"),
        archive_dir=str(tmp_path / "arch"),
    )
    fascicolo = gestione_fascicoli.nuovo("RG 300/2026", TipoFascicolo.CIVILE)
    for index in range(10):
        gestione_fascicoli.aggiungi_documento(
            fascicolo.id,
            f"allegato-{index + 1:02d}.pdf",
            TipoDocumento.ALLEGATO,
            b"%PDF-1.4\n%%EOF",
            caricato_da="admin",
            data_documento=f"2026-04-{index + 1:02d}",
        )

    with app.app_context():
        rows = load_document_context(pratica_id=fascicolo.id, fascicolo_id=fascicolo.id)

    assert len(rows) == 10
    assert rows[-1]["nome"] == "allegato-10.pdf"


def test_lex_fascicolo_sections_context_censisce_tutte_le_sezioni_del_workspace(tmp_path: Path):
    app, fascicolo_id = _seed_lex_fascicolo_workspace(tmp_path)
    builder = LexContextBuilder()
    request = LexRequest(
        tenant_id="tenant-test",
        user_id="admin",
        session_id="sess-lex",
        query="fammi il quadro completo del fascicolo",
        fascicolo_id=fascicolo_id,
    )

    with app.app_context():
        context = builder.build_request_context(request, "fascicolo")

    sections = context["fascicolo_sezioni"]
    assert sections["counts"]["documenti"] == 2
    assert sections["counts"]["attivita"] == 1
    assert sections["counts"]["udienze_scadenze"] == 3
    assert sections["counts"]["comunicazioni"] == 2
    assert sections["counts"]["istanze"] == 2
    assert len(sections["documenti_fascicolo"]) == 2
    assert len(sections["attivita_processuali"]) == 1
    assert len(sections["udienze_scadenze"]) == 3
    assert len(sections["comunicazioni_cancelleria"]) == 2
    assert len(sections["istanze"]) == 2


def test_lex_retrieval_fascicolo_esporta_sommari_sezioni_e_tutti_i_documenti(tmp_path: Path):
    from flask import g

    app, fascicolo_id = _seed_lex_fascicolo_workspace(tmp_path, sql=True)
    builder = LexContextBuilder()
    request = LexRequest(
        tenant_id="single-studio",
        user_id="admin",
        session_id="sess-lex",
        query="mostrami comunicazioni di cancelleria e istanze del fascicolo",
        fascicolo_id=fascicolo_id,
    )

    with app.test_request_context("/assistente"):
        g.utente_corrente = SimpleNamespace(id="admin", username="admin", ha_permesso=lambda _: True)
        context = builder.build_request_context(request, "fascicolo")
        document_evidence = search_document_sources(
            fascicolo_id,
            "",
            context,
        )
        fascicolo_sources = search_fascicolo_sources(
            fascicolo_id,
            "comunicazioni di cancelleria e istanze",
            context,
        )

    section_titles = {row.title for row in fascicolo_sources}
    indicizzati = [row for row in document_evidence if row.source_type == "documento_indicizzato"]
    assert len(indicizzati) == 2
    assert all(row.metadata["tenant_id"] == "single-studio" for row in indicizzati)
    assert all(row.metadata["fascicolo_id"] == fascicolo_id for row in indicizzati)
    assert all(row.metadata["has_text"] and row.metadata["version_id"] for row in indicizzati)
    assert any(row.source_type == "documento_manifesto" for row in document_evidence)
    assert "Comunicazioni di cancelleria" in section_titles
    assert "Istanze" in section_titles


def test_lex_retrieval_fascicolo_non_taglia_sezioni_estese():
    context = {
        "fascicolo_sezioni": {
            "counts": {
                "documenti": 12,
                "attivita": 7,
                "udienze_scadenze": 6,
                "comunicazioni": 5,
                "istanze": 4,
            },
            "documenti_fascicolo": [
                {"id": f"DOC-{idx}", "nome": f"Documento {idx}", "tipo": "ALLEGATO", "data_documento": f"2026-04-{idx:02d}"}
                for idx in range(1, 13)
            ],
            "attivita_processuali": [
                {"id": f"ATT-{idx}", "titolo": f"Attivita processuale {idx}", "data": f"2026-03-{idx:02d}"}
                for idx in range(1, 8)
            ],
            "udienze_scadenze": [
                {"id": f"UD-{idx}", "titolo": f"Udienza o scadenza {idx}", "data_ora": f"2026-05-{idx:02d}T10:00:00"}
                for idx in range(1, 7)
            ],
            "comunicazioni_cancelleria": [
                {"id": f"COM-{idx}", "titolo": f"Comunicazione cancelleria {idx}", "data": f"2026-02-{idx:02d}"}
                for idx in range(1, 6)
            ],
            "istanze": [
                {"id": f"IST-{idx}", "titolo": f"Istanza {idx}", "data": f"2026-01-{idx:02d}"}
                for idx in range(1, 5)
            ],
        }
    }

    sources = search_fascicolo_sources("FASC-ESTESO", "fammi il quadro completo del fascicolo", context)

    document_items = [row for row in sources if row.source_type == "fascicolo_documenti_fascicolo"]
    assert len(document_items) == 12
    assert any(row.title == "Documento 12" for row in document_items)
    summary = next(row for row in sources if row.source_type == "sezione_fascicolo" and row.metadata["section"] == "documenti_fascicolo")
    assert "Documento 12" in summary.excerpt


def test_lex_sources_agenda_scadenziario_non_tagliano_a_tre():
    agenda_rows = [{"titolo": f"Udienza {idx}", "descrizione": "Discussione"} for idx in range(1, 7)]
    scadenze_rows = [{"titolo": f"Scadenza {idx}", "descrizione": "Deposito"} for idx in range(1, 7)]

    agenda_sources = AgendaSource().search([], None, {"agenda": agenda_rows})
    scadenze_sources = ScadenziarioSource().search([], None, {"scadenziario": scadenze_rows})

    assert len(agenda_sources) == 6
    assert len(scadenze_sources) == 6
    assert agenda_sources[-1].title == "Udienza 6"
    assert scadenze_sources[-1].title == "Scadenza 6"


def test_lex_orchestrator_usa_budget_esteso_per_fascicoli():
    orchestrator = RetrievalOrchestrator()

    assert orchestrator._selection_limit("fascicolo") == 48
    assert orchestrator._selection_limit("documento") == 48
    assert orchestrator._selection_limit("general") == 12


def test_lex_studio_context_espone_dashboard_motori_legali(tmp_path: Path):
    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))

    with app.app_context():
        payload = build_lex_studio_context("normattiva aggiornata", mode="chat")

    assert any(
        source.get("id") == "legal-intelligence:dashboard-headline"
        for source in payload["sources"]
    )
    assert payload["legal_dashboard_headline"]["motori_attivi"] >= 1
    assert payload["legal_dashboard_headline"]["riferimenti_normativi"] >= 8


def test_lex_anagrafica_context_risolve_cliente_e_soggetti_del_fascicolo(tmp_path: Path):
    app, fascicolo_id = _seed_lex_operational_runtime(tmp_path)
    request = LexRequest(
        tenant_id="tenant-test",
        user_id="admin",
        session_id="sess-anagrafica",
        query="chi sono cliente e parti del fascicolo",
        fascicolo_id=fascicolo_id,
    )

    with app.app_context():
        context = LexContextBuilder().build_request_context(request, "fascicolo")

    assert context["anagrafica"]["clienti"]
    assert context["anagrafica"]["clienti"][0]["cf"] == "RSSMRA80A01H501Z"
    assert context["anagrafica"]["soggetti"]
    assert {row["ruolo"] for row in context["anagrafica"]["soggetti"]} >= {"ASSISTITO", "CONTROPARTE"}


def test_lex_context_builder_aggrega_workspace_conformita_ed_economico(tmp_path: Path):
    app, fascicolo_id = _seed_lex_operational_runtime(tmp_path)
    request = LexRequest(
        tenant_id="tenant-test",
        user_id="admin",
        session_id="sess-operativo",
        query="fammi il quadro operativo completo del fascicolo con economico e conformita",
        fascicolo_id=fascicolo_id,
    )

    with app.app_context():
        context = LexContextBuilder().build_request_context(request, "cabina")

    assert context["agenda"]
    assert context["studio_operativo"]["domains"]["preventivi"]["total"] == 1
    assert context["economico"]["scope"] == "fascicolo"
    assert context["economico"]["summary"]["parcelle_count"] == 1
    assert context["fascicolo_intelligence"]["next_actions"]
    assert context["conformita_fascicolo"]["available"] is True
    assert context["conformita_fascicolo"]["missing_documents"]


def test_lex_compliance_source_e_provider_usano_dati_reali_del_fascicolo(tmp_path: Path):
    app, fascicolo_id = _seed_lex_operational_runtime(tmp_path)
    request = LexRequest(
        tenant_id="tenant-test",
        user_id="admin",
        session_id="sess-compliance",
        query="il fascicolo e conforme per il deposito?",
        fascicolo_id=fascicolo_id,
    )

    with app.app_context():
        context = LexContextBuilder().build_request_context(request, "compliance")
        evidence_items = ComplianceSource().search([request.query], request, context)
        draft = DeterministicProvider().generate(
            request=request,
            context=context,
            evidence={"items": evidence_items},
            workflow="compliance",
        )

    assert evidence_items
    assert evidence_items[0].metadata["authority"] == "responsabile_conformita"
    assert "Responsabile di conformita'" in draft.text
    assert "Pre-deposito" in draft.text
    assert "procura" in draft.text.lower() or "notifica" in draft.text.lower()


def test_lex_errore_testo_non_perde_gli_altri_documenti(
    tmp_path: Path, monkeypatch,
):
    from contextlib import closing
    from hashlib import sha256
    import sqlite3

    from flask import g

    from pct.document_crypto import encrypt_doc
    from pct.document_intelligence.service import DocumentAIService
    from web.services import document_intelligence_runtime as runtime
    from web.services.registro_letture_runtime import aggiorna_inventario
    from web.services.storage_runtime import get_request_studio_db

    monkeypatch.setenv("PCT_DOC_KEY", "chiave-sintetica-guasto-testo-lex")
    app = _app_lex_sql(tmp_path)
    utente = SimpleNamespace(id="qa", username="qa", ha_permesso=lambda _: True)
    testo_guasto = (
        b"Memoria corrente: domanda di accertamento e conclusioni della parte."
    )
    testo_sano = (
        b"Documento consultabile: termini concordati e richiesta di pagamento."
    )

    with app.test_request_context("/fascicoli/lettura", method="POST"):
        g.utente_corrente = utente
        fascicoli = app.extensions["core_runtime"]["get_fascicoli"]()
        fascicolo = fascicoli.nuovo(
            "Contesto con errore di lettura isolato", TipoFascicolo.CIVILE,
        )
        guasto = fascicoli.aggiungi_documento(
            fascicolo.id,
            "memoria.txt",
            TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_doc(b"Versione precedente da non recuperare implicitamente."),
            caricato_da="admin",
        )
        fascicoli.sostituisci_documento(
            fascicolo.id,
            guasto.id,
            guasto.nome,
            encrypt_doc(testo_guasto),
            caricato_da="admin",
        )
        sano = fascicoli.aggiungi_documento(
            fascicolo.id,
            "documento-consultabile.txt",
            TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_doc(testo_sano),
            caricato_da="admin",
        )
        corrente = fascicoli.get(fascicolo.id)
        assert next(doc for doc in corrente.documenti if doc.id == guasto.id).versioni
        aggiorna_inventario(corrente, con_pec=False)

        esito = runtime.build_lex_indexing_summary_payload(
            fascicolo.id,
            process=True,
            apply_automations=False,
            aggiorna_catalogo=False,
        )
        assert esito["ready"] == 2, esito

        tenant = runtime.document_ai_tenant_id()
        contesto_utente = runtime.document_ai_user_context()
        service = runtime.build_document_ai_service(read_only=True)
        records = service.list_fascicolo_documents(
            tenant, fascicolo.id, contesto_utente,
        )
        per_sha = {record.sha256: record for record in records}
        record_guasto = per_sha[sha256(testo_guasto).hexdigest()]
        record_sano = per_sha[sha256(testo_sano).hexdigest()]
        assert record_guasto.status == record_sano.status == "ready"

        estratto_guasto = service.get_fascicolo_document_text(
            tenant, fascicolo.id, record_guasto.id, contesto_utente,
        )
        estratto_sano = service.get_fascicolo_document_text(
            tenant, fascicolo.id, record_sano.id, contesto_utente,
        )
        assert estratto_guasto.text == testo_guasto.decode()
        assert estratto_sano.text == testo_sano.decode()
        assert estratto_sano.version_id

        corrente = fascicoli.get(fascicolo.id)
        originali = {
            fascicoli.percorso_documento(fascicolo.id, doc.id).resolve()
            for doc in corrente.documenti
        }
        originali.update(
            (Path(fascicoli.documents_dir) / versione.percorso).resolve()
            for doc in corrente.documenti
            for versione in doc.versioni
        )
        studio_path = Path(
            get_request_studio_db(app.config["FASCICOLI_DB"]).db_path
        )

    registro_path = Path(app.config["REGISTRO_LETTURE_DB"])
    letture = []
    aperture = []
    get_text_nativo = DocumentAIService.get_fascicolo_document_text
    open_nativo = Path.open
    bersaglio = (tenant, fascicolo.id, record_guasto.id)

    def leggi_con_guasto(
        self, tenant_id, fascicolo_id, document_id, user_context,
    ):
        identita = (tenant_id, fascicolo_id, document_id)
        letture.append(
            (*identita, bool(getattr(self.repository, "read_only", False)))
        )
        if identita == bersaglio:
            raise sqlite3.OperationalError("lettura SQL sintetica non disponibile")
        return get_text_nativo(
            self, tenant_id, fascicolo_id, document_id, user_context,
        )

    def osserva_apertura(path, *args, **kwargs):
        if path.resolve() in originali:
            aperture.append(path)
        return open_nativo(path, *args, **kwargs)

    monkeypatch.setattr(
        DocumentAIService, "get_fascicolo_document_text", leggi_con_guasto,
    )
    monkeypatch.setattr(Path, "open", osserva_apertura)

    with closing(
        sqlite3.connect(studio_path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as studio_db, closing(
        sqlite3.connect(registro_path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as registro_db:
        connessioni = (studio_db, registro_db)
        prima = [
            conn.execute("PRAGMA data_version").fetchone()[0]
            for conn in connessioni
        ]
        for _ in range(2):
            with app.test_request_context("/api/assistente/context", method="POST"):
                g.utente_corrente = utente
                righe = load_document_context(fascicolo_id=fascicolo.id)

            per_id = {riga["id"]: riga for riga in righe}
            assert set(per_id) == {guasto.id, sano.id}

            errore = per_id[guasto.id]
            assert errore["lex_index_document_id"] == record_guasto.id
            assert errore["lex_index_status"] == "error"
            assert errore["lex_read"] is False
            assert errore["lex_text_excerpt"] == ""
            assert errore["lex_text_chars"] == 0
            assert errore["lex_extraction_engine"] == ""
            assert errore["lex_version_id"] == ""
            assert any(
                "lettura SQL sintetica non disponibile" in avviso
                for avviso in errore["lex_index_warnings"]
            )

            consultabile = per_id[sano.id]
            assert consultabile["lex_index_document_id"] == record_sano.id
            assert consultabile["lex_index_status"] == "ready"
            assert consultabile["lex_read"] is True
            assert consultabile["lex_text_excerpt"] == testo_sano.decode()
            assert consultabile["lex_text_chars"] == len(testo_sano.decode())
            assert consultabile["lex_version_id"] == estratto_sano.version_id

        dopo = [
            conn.execute("PRAGMA data_version").fetchone()[0]
            for conn in connessioni
        ]

    assert dopo == prima
    assert aperture == []
    assert len(letture) == 4
    assert all(sola_lettura for *_, sola_lettura in letture)
    assert [
        (tenant_id, fascicolo_id, document_id)
        for tenant_id, fascicolo_id, document_id, _ in letture
    ].count(bersaglio) == 2
    assert [
        (tenant_id, fascicolo_id, document_id)
        for tenant_id, fascicolo_id, document_id, _ in letture
    ].count((tenant, fascicolo.id, record_sano.id)) == 2
