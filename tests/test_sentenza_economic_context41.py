"""Il worker economico usa l'owner nativo anche senza un utente impersonato."""
from types import SimpleNamespace

from flask import Flask, g, session
import pytest

from pct.registro_letture import Oggetto
from pct.sentenza_economic_repository import SentenzaEconomicRepository
from pct.tenant import StudioLegale
from tests.test_registro_letture_controller41 import registry
from tests.test_registro_letture_context41 import config_for
from web.services import sentenza_economic_runtime as runtime


@pytest.mark.parametrize("request_scope", [False, True], ids=["app", "worker"])
def test_studio_singolo_economico_non_dipende_dall_utente(tmp_path, request_scope):
    app = Flask(__name__)
    app.secret_key = "solo-fixture"
    path = tmp_path / "economico" / "sentenza_economic.db"
    app.config.update(MULTI_TENANT=False, SENTENZA_ECONOMIC_DB=str(path))
    context = app.test_request_context("/__archivio-letture/F") if request_scope else app.app_context()
    with context:
        g.tenant = None
        g.tenant_context_slug = ""
        g.utente_corrente = SimpleNamespace(id="attore", tenant_slug="studio-estraneo")
        if request_scope:
            session["tenant_slug"] = "studio-estraneo"
        assert runtime._tenant_id() == "single-studio"
        repo = runtime._repo()
        try:
            saved = repo.save_sentenza_audit(runtime._tenant_id(), fascicolo_id="F", audit={})
            assert repo.db_path == path
            assert repo.list_sentenza_audits("single-studio")[0]["id"] == saved["id"]
            assert repo.list_sentenza_audits("studio-estraneo") == []
        finally:
            repo.close()


def test_consegna_economica_nativa_senza_utente_conserva_letture_e_altri_studi(
        registry, tmp_path, monkeypatch):
    saved, _ = registry
    owner, foreign, case = "single-studio", "studio-estraneo", "F"
    item = Oggetto("documento", "D", sha256="a" * 64)
    for tenant in (owner, foreign):
        saved.registra_inventario(tenant, case, [item])
        saved.segna_letto(tenant, case, item, "motore_documenti", versione="storica")
    before = [r.to_dict() for tenant in (owner, foreign) for r in saved.letture(tenant, case)]
    repo = SentenzaEconomicRepository(tmp_path / "economico.db", postgres_dsn=saved.postgres_dsn,
                                      decisions_path=tmp_path / "decisioni.jsonl")
    foreign_audit = repo.save_sentenza_audit(foreign, fascicolo_id=case, audit={})
    app = Flask(__name__)
    app.config.update(
        MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(saved.db_path),
        IUSENTRA_REGISTRO_LETTURE_DSN=saved.postgres_dsn)
    # Il getter fornisce solo metadati: entrambi i repository e tutte le SELECT
    # restano reali su SQLite/PostgreSQL. Nessun documento deve essere aperto.
    fascicolo = SimpleNamespace(id=case, documenti=[])
    app.extensions["core_runtime"] = {
        "get_fascicoli_mirato": lambda: SimpleNamespace(get=lambda fid: fascicolo if fid == case else None)}
    monkeypatch.setattr(runtime, "_flag_on", lambda: True)
    monkeypatch.setattr(runtime, "_repo", lambda: repo)
    monkeypatch.setattr(runtime, "_document_texts_for_fascicolo",
                        lambda *a: pytest.fail("Rilettura della fonte durante una consegna"))
    try:
        with app.test_request_context("/__archivio-letture/F"):
            g.tenant = None
            g.tenant_context_slug = ""
            g.utente_corrente = None
            from web.services.registro_letture_runtime import registro_corrente
            opened = registro_corrente()
            try:
                assert opened.backend_kind == saved.backend_kind
                result = runtime.ensure_fascicolo_sentenza_economic_analysis(case)
                assert result["ok"] and result["analyzed"] == result["errors"] == 0
                assert result["riscontro_cu"] == {"resolved": 0, "reopened": 0, "unchanged": 0}
            finally:
                opened.close()
        assert [r.to_dict() for tenant in (owner, foreign) for r in saved.letture(tenant, case)] == before
        assert repo.list_sentenza_audits(owner, fascicolo_id=case) == []
        assert repo.list_sentenza_audits(foreign, fascicolo_id=case)[0]["id"] == foreign_audit["id"]
    finally:
        repo.close()


@pytest.mark.parametrize("invalid", ["missing", "wrong_slug", "invalid_raw", "app_without_request"])
def test_contesto_multistudio_economico_invalido_non_apre_archivi(tmp_path, monkeypatch, invalid):
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, SENTENZA_ECONOMIC_DB=str(tmp_path / "vietato.db"))
    context = app.app_context() if invalid == "app_without_request" else app.test_request_context("/api/economia")
    monkeypatch.setattr(runtime, "_flag_on", lambda: True)
    monkeypatch.setattr(runtime, "SentenzaEconomicRepository",
                        lambda *a, **k: pytest.fail("Archivio economico aperto senza owner valido"))
    monkeypatch.setattr(runtime, "_resolve_fascicolo",
                        lambda *a, **k: pytest.fail("Fascicolo letto senza owner valido"))
    with context:
        g.tenant = None if invalid == "missing" else StudioLegale(
            id="id-a", slug="studio-a", nome="Sintetico",
            db_config=["non-valido"] if invalid == "invalid_raw" else {"mode": "SQLITE"})
        g.tenant_context_slug = "studio-b" if invalid == "wrong_slug" else "studio-a"
        g.utente_corrente = SimpleNamespace(id="u", tenant_slug="studio-a")
        with pytest.raises(RuntimeError):
            runtime.ensure_fascicolo_sentenza_economic_analysis("F")
        with pytest.raises(RuntimeError):
            runtime._repo()
    assert not (tmp_path / "vietato.db").exists()


def test_owner_economico_risolto_e_backend_nativo_prevalgono_sull_attore(registry, monkeypatch):
    saved, _ = registry
    app = Flask(__name__)
    app.config["MULTI_TENANT"] = True
    with app.test_request_context("/__archivio-letture/F"):
        g.tenant = StudioLegale(id="id-a", slug="studio-a", nome="Sintetico",
                               db_config=config_for(saved, monkeypatch).to_dict())
        g.tenant_context_slug = "studio-a"
        g.utente_corrente = SimpleNamespace(id="u", tenant_slug="studio-estraneo")
        assert runtime._tenant_id() == "studio-a"


def test_factory_economica_senza_app_non_usa_default(monkeypatch):
    monkeypatch.setattr(runtime, "SentenzaEconomicRepository",
                        lambda *a, **k: pytest.fail("Apertura fuori dal contesto nativo"))
    assert runtime._tenant_id() == ""
    with pytest.raises(RuntimeError):
        runtime._repo()
