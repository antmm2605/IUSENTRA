"""Configurazione grezza nativa: errore esplicito prima del registro e degli originali."""
from dataclasses import asdict
import json
from pathlib import Path

from flask import Flask, g
import pytest

from pct.registro_letture import Oggetto
from pct.tenant import GestioneTenant, StudioLegale
from tests.test_registro_letture_controller41 import registry
from tests.test_registro_letture_context41 import config_for, paths_for
from web.services import registro_letture_runtime as runtime
from web.services.registro_letture_context import RegistroLettureContextError, database_del_tenant

INVALID = [
    "backend-sconosciuto", {"mode": "backend-sconosciuto"}, [], False, 0,
    {"mode": False}, {"engine": "backend-sconosciuto"},
    {"mode": "POSTGRESQL", "host": "", "db_name": "sintetico", "utente": "sintetico"},
    {"mode": "POSTGRESQL", "db_name": "", "utente": "sintetico"},
    {"mode": "POSTGRESQL", "db_name": "sintetico", "utente": ""},
    {"mode": "POSTGRESQL", "db_name": "sintetico", "utente": "sintetico", "porta": "errata"},
]


def tenant_payload(raw):
    return {"id": "synthetic-id", "slug": "studio-a", "nome": "Studio sintetico",
            "storage_key": "studio-a", "db_config": raw}


@pytest.mark.parametrize("raw", INVALID)
@pytest.mark.parametrize("deserialize", [False, True])
def test_invalid_native_config_never_reaches_registry(tmp_path, monkeypatch, raw, deserialize):
    studio = StudioLegale.from_dict(tenant_payload(raw)) if deserialize else StudioLegale(
        id="synthetic-id", slug="studio-a", nome="Studio sintetico", db_config=raw)
    app = Flask(__name__)
    path = tmp_path / "vietato.db"
    app.config.update(MULTI_TENANT=False, REGISTRO_LETTURE_DB=str(path))
    monkeypatch.setattr(runtime, "RegistroLetture", lambda *a, **k: pytest.fail(
        "Repository aperto dopo una configurazione non valida"))
    with app.test_request_context("/api/letture"):
        g.tenant = studio
        g.tenant_context_slug = studio.slug
        g.data_paths = {"REGISTRO_LETTURE_DB": str(path)}
        with pytest.raises(RegistroLettureContextError):
            runtime.registro_corrente()
    assert not path.exists()


@pytest.mark.parametrize("raw", INVALID)
def test_queue_validates_native_raw_config_before_resolving_paths(tmp_path, monkeypatch, raw):
    from web.services.archivio_letture_runtime import _studi_della_coda
    source = tmp_path / "tenants.json"
    source.write_text(json.dumps({"studio-a": tenant_payload(raw)}), encoding="utf-8")
    before = source.read_bytes()
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, TENANTS_REGISTRY=str(source))
    monkeypatch.setattr(GestioneTenant, "percorsi_dati", lambda *a, **k: pytest.fail(
        "Percorsi/backend risolti prima di validare il dato grezzo"))
    with pytest.raises(RegistroLettureContextError):
        _studi_della_coda(app)
    assert source.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["tenants.json"]


@pytest.mark.parametrize("raw", [None, "", {}, "LOCAL", {"mode": "SQLITE"},
                                     {"database_mode": "JSON"},
                                     {"mode": "POSTGRESQL", "host": "localhost",
                                      "db_name": "sintetico", "utente": "sintetico"}])
def test_valid_native_configuration_roundtrip_has_no_marker(raw):
    studio = StudioLegale.from_dict(tenant_payload(raw))
    before = studio.to_dict()
    assert "_registro_db_config_grezzo" not in before
    rebuilt = StudioLegale.from_dict(before)
    assert rebuilt.to_dict() == before
    assert database_del_tenant(studio).normalized_mode == database_del_tenant(rebuilt).normalized_mode


def test_omitted_configuration_remains_the_native_sqlite_default():
    studio = StudioLegale(slug="studio-a")
    assert database_del_tenant(studio).mode == "SQLITE"
    payload = tenant_payload(None)
    payload.pop("db_config")
    assert database_del_tenant(StudioLegale.from_dict(payload)).mode == "SQLITE"


def test_replacing_config_does_not_reuse_the_old_raw_marker():
    studio = StudioLegale.from_dict(tenant_payload("backend-sconosciuto"))
    with pytest.raises(RegistroLettureContextError):
        database_del_tenant(studio)
    studio.db_config = {"mode": "SQLITE"}
    assert database_del_tenant(studio).mode == "SQLITE"


def test_real_native_config_selects_current_sqlite_or_postgres(registry, tmp_path, monkeypatch):
    saved, _ = registry
    source = Oggetto("documento", "D", sha256="a" * 64)
    saved.registra_inventario("studio-a", "F", [source])
    config = config_for(saved, monkeypatch)
    studio = StudioLegale.from_dict(tenant_payload(asdict(config)))
    paths = paths_for(saved, tmp_path, monkeypatch)
    app = Flask(__name__)
    with app.test_request_context("/api/letture"):
        g.tenant, g.tenant_context_slug, g.data_paths = studio, studio.slug, paths
        reader = runtime.registro_corrente(sola_lettura=True)
        try:
            assert reader.backend_kind == saved.backend_kind
            assert reader.read_only and reader.oggetti("studio-a", "F") == [source]
            assert reader.oggetti("studio-altrui", "F") == []
        finally:
            reader.close()
    if saved.backend_kind == "postgres":
        assert not Path(paths["REGISTRO_LETTURE_DB"]).exists()


@pytest.mark.parametrize("raw", ["backend-sconosciuto",
    {"mode": "POSTGRESQL", "host": "", "db_name": "sintetico", "utente": "sintetico"}])
def test_worker_stops_on_invalid_current_config_before_case_or_bytes(
        registry, tmp_path, monkeypatch, raw):
    from web.services import archivio_letture_runtime as worker
    saved, _ = registry
    saved.registra_inventario("studio-a", "F", [Oggetto("documento", "D", sha256="a" * 64)])
    saved.accoda_evento("studio-a", "F")
    source = tmp_path / "tenants.json"
    source.write_text(json.dumps({"studio-a": tenant_payload(raw)}), encoding="utf-8")
    before = source.read_bytes()
    app = Flask(__name__)
    app.config.update(MULTI_TENANT=True, TENANTS_REGISTRY=str(source))
    paths = paths_for(saved, tmp_path, monkeypatch)
    class Inline:
        def __init__(self, *, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
    monkeypatch.setattr(worker.threading, "Thread", Inline)
    monkeypatch.setattr("pct.semaforo_motori.in_turno", lambda name, fn, **kw: fn)
    monkeypatch.setattr(worker, "_ATTIVE", set())
    monkeypatch.setattr(worker, "_IN_CORSO", set())
    monkeypatch.setattr("web.helpers.get_fascicoli", lambda: pytest.fail(
        "Consultazione del fascicolo/originale dopo configurazione non valida"))
    with app.app_context():
        assert worker.avvia_lettura_in_background(app, "F", paths=paths,
                                                 tenant_slug="studio-a", _accoda_evento=False)
    event = saved.esito_evento("studio-a", "F")
    assert event["stato"] == "pending" and event["attempts"] == 1
    assert event["last_error_code"] == "RegistroLettureContextError" and event["available_at"]
    assert source.read_bytes() == before
    assert saved.letture("studio-a", "F") == []
