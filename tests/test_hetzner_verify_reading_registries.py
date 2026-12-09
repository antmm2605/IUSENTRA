"""Contatori su SQLite/PostgreSQL temporanei, senza documenti o avvio dei motori."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import uuid

import pytest

from deploy.hetzner import verify_reading_registries as probe
from pct.registro_letture import Oggetto, RegistroLetture
from pct.registro_letture.modello import impronta_inventario


@pytest.fixture(params=["sqlite", "postgres"] if os.getenv("IUSENTRA_TEST_PG_DSN") else ["sqlite"])
def registries(tmp_path, request):
    admin, schema, dsn = None, "", ""
    if request.param == "postgres":
        import psycopg2
        from psycopg2.extensions import make_dsn
        schema = "reading_probe_" + uuid.uuid4().hex
        admin = psycopg2.connect(os.environ["IUSENTRA_TEST_PG_DSN"])
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
        dsn = make_dsn(os.environ["IUSENTRA_TEST_PG_DSN"], options=f"-c search_path={schema}")
    path = tmp_path / "registry.sqlite"
    writer = RegistroLetture(path, postgres_dsn=dsn)
    reader = RegistroLetture(path, postgres_dsn=dsn, read_only=True)
    try:
        yield writer, reader
    finally:
        reader.close()
        writer.close()
        if admin is not None:
            with admin.cursor() as cursor:
                cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')
            admin.close()


def _object(identifier, digest):
    return Oggetto("documento", identifier, nome="NOME_PRIVATO.pdf", sha256=digest, dimensione=20)


def test_counts_are_current_tenant_scoped_and_never_load_text_or_facts(registries, monkeypatch):
    writer, reader = registries
    tenant, case = "STUDIO-SEGRETO", "FASCICOLO-SEGRETO"
    initial = _object("cambiato", "a" * 64)
    writer.registra_inventario(tenant, case, [initial])
    writer.segna_letto(tenant, case, initial, "motore_documenti", versione="fixture")
    objects = [_object("positivo", "b" * 64), _object("pendente", "c" * 64),
               _object("cambiato", "d" * 64), _object("errore", "e" * 64),
               _object("illeggibile", "f" * 64),
               Oggetto("documento", "cifrato", sha256_archivio="1" * 64),
               Oggetto("documento", "senza-sha", dimensione=10)]
    writer.registra_inventario(tenant, case, objects)
    for index, state in ((0, "letto"), (3, "errore"), (4, "non_leggibile"), (5, "letto")):
        writer.segna_letto(tenant, case, objects[index], "motore_documenti",
                          versione="fixture", stato=state, esito={"testo": "TESTO_RISERVATO"})
    writer.registra_inventario("ALTRO-STUDIO", case, [_object("altro", "2" * 64)])
    for method in ("oggetti", "letture", "fatti", "payload_cache_get"):
        monkeypatch.setattr(reader, method, lambda *a, **k: pytest.fail("caricamento contenuti del fascicolo"))
    before = reader.db_path.read_bytes() if reader.backend_kind == "sqlite" else None
    report = probe.inspect_registry(reader, tenant, page_size=1)
    counts = report["lettori"]["motore_documenti"]
    assert counts == {"positive": 2, "pendenti": 3, "errori": 1, "non_leggibili": 1,
                      "non_classificate": 0, "mai_richieste": 0}
    assert report["fonti_presenti"] == 7 and report["fonti_senza_impronta"] == 1
    assert report["lettori"]["scadenze_pdf"]["mai_richieste"] == 7
    assert not report["letture_complete"] and not report["pannelli_certificati"]
    rendered = json.dumps(report)
    for private in (tenant, case, "NOME_PRIVATO", "TESTO_RISERVATO", "ALTRO-STUDIO", "cifrato"):
        assert private not in rendered
    if before is not None:
        assert reader.db_path.read_bytes() == before


def test_case_readers_use_native_inventory_and_paginate_without_replaying(registries):
    writer, reader = registries
    for number in range(3):
        obj = _object(f"doc-{number}", str(number + 1) * 64)
        case = f"case-{number}"
        writer.registra_inventario("studio-a", case, [obj])
        if number < 2:
            writer.segna_fascicolo("studio-a", case, "presidio_economico",
                impronta=impronta_inventario([obj]), oggetti_totali=1, oggetti_letti=1, versione="fixture")
        if number == 1:
            writer.registra_inventario("studio-a", case, [_object("doc-1", "e" * 64)])
    report = probe.inspect_registry(reader, "studio-a", page_size=1)
    assert report["lettori"]["presidio_economico"]["positive"] == 1
    assert report["lettori"]["presidio_economico"]["pendenti"] == 2
    assert report["lettori"]["proforma_automatica"]["mai_richieste"] == 3


def test_retry_failure_and_canonical_rejected_delivery_remain_visible(registries):
    writer, reader = registries
    tenant, case = "studio-a", "caso-riservato"
    obj = _object("doc-riservato", "a" * 64)
    writer.registra_inventario(tenant, case, [obj])
    writer.accoda_evento(tenant, case)
    writer.accoda_evento(tenant, "fallito")
    writer.accoda_evento("studio-b", case)
    with writer.connection() as conn:
        conn.execute("UPDATE letture_eventi SET attempts=1,available_at='2099-01-01T00:00:00Z' "
                     "WHERE tenant_id=? AND fascicolo_id=?", (tenant, case))
        conn.execute("UPDATE letture_eventi SET stato='idle',last_error='SEGRETO-ERRORE',"
                     "last_error_code='codice-privato' WHERE tenant_id=? AND fascicolo_id=?",
                     (tenant, "fallito"))
        conn.execute("INSERT INTO letture_lavori(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,"
                     "lettore,stato,token,lease_until,aggiornato_il) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (tenant, case, "documento", obj.oggetto_id, obj.impronta, "motore_documenti",
                      "running", "token-privato", "2000-01-01T00:00:00Z", writer._adesso()))
    writer.segna_consegna(tenant, case, "canon-riservato", "agenda",
                         stato="rifiutato", motivo="MOTIVO-PRIVATO", versione_presidio="fixture")
    report = probe.inspect_registry(reader, tenant)
    assert report["eventi"]["pending"] == report["eventi"]["retry"] == report["eventi"]["retry_differiti"] == 1
    assert report["eventi"]["failed"] == 1 and report["eventi"]["idle"] == 0
    assert report["lavori"]["motori"]["motore_documenti"]["lease_scadute"] == 1
    assert report["consegne"]["presidi"]["agenda"]["rifiutato"] == 1
    assert report["consegne"]["senza_fingerprint"] == 1
    assert report["consegne"]["revisione_semantica_corrente_certificata"] is False
    for secret in (case, obj.oggetto_id, "canon-riservato", "token-privato", "SEGRETO", "MOTIVO", "codice-privato"):
        assert secret not in json.dumps(report)


def test_schema_missing_is_not_reported_as_empty_complete_registry(registries):
    from pct.registro_letture.controller_schema import ControllerSchemaNonPreparato
    writer, reader = registries
    with writer.connection() as conn:
        conn.execute("DELETE FROM letture_controller_versione")
    with pytest.raises(ControllerSchemaNonPreparato):
        probe.inspect_registry(reader, "studio-a")


def _configuration(tmp_path):
    from pct.tenant import DatabaseConfig, DbMode, StudioLegale
    studio = StudioLegale(nome="STUDIO_PRIVATO", slug="studio-a", storage_key="studio-a",
                          db_config=DatabaseConfig(mode=DbMode.SQLITE).to_dict())
    path = tmp_path / "data" / "tenants.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"studio-a": studio.to_dict()}), encoding="utf-8")
    database = path.parent / "tenants/studio-a/intelligence/registro_letture.db"
    return path, database


def _run(path, **kwargs):
    return probe.run_probe(path, expected_sha="a" * 40,
        expected_source_sha=hashlib.sha256(Path(probe.__file__).read_bytes()).hexdigest(), **kwargs)


def test_cli_uses_existing_native_tenant_paths_without_bootstrap_or_recovery(tmp_path, monkeypatch):
    from pct.tenant import GestioneTenant
    path, database = _configuration(tmp_path)
    writer = RegistroLetture(database)
    writer.registra_inventario("studio-a", "caso-privato", [_object("documento", "a" * 64)])
    writer.close()
    before = path.read_bytes(), database.read_bytes()
    monkeypatch.setattr(GestioneTenant, "__init__", lambda *a, **k: pytest.fail("constructor ordinario"))
    monkeypatch.setattr(GestioneTenant, "_salva", lambda *a: pytest.fail("registry scritto"))
    monkeypatch.setattr(GestioneTenant, "_recover_registry_from_storage_dirs", lambda *a: pytest.fail("recovery"))
    monkeypatch.setattr(GestioneTenant, "_ensure_runtime_baseline", lambda *a: pytest.fail("DDL baseline"))
    monkeypatch.setattr(GestioneTenant, "reconcile_storage_aliases", lambda *a: pytest.fail("copie alias"))
    report = _run(path)
    assert report["ok"] is True and not report["letture_complete"]
    assert report["studi"][0]["studio_ordinal"] == 1
    assert report["studi"][0]["fonti_presenti"] == 1
    assert report["originali_aperti"] == report["motori_avviati"] == 0
    assert (path.read_bytes(), database.read_bytes()) == before
    assert "caso-privato" not in json.dumps(report) and "STUDIO_PRIVATO" not in json.dumps(report)


def test_missing_vertical_is_explicit_and_never_created(tmp_path):
    path, database = _configuration(tmp_path)
    report = _run(path)
    assert not report["ok"]
    assert report["studi"] == [{"studio_ordinal": 1, "schema_pronto": False,
                              "codice": "registro_non_provisionato"}]
    assert not database.exists() and not database.parent.exists()


def test_invalid_registry_never_falls_back_to_storage_dirs(tmp_path, monkeypatch):
    from pct.tenant import GestioneTenant
    path = tmp_path / "tenants.json"
    path.write_text("NON-JSON-PRIVATO")
    monkeypatch.setattr(GestioneTenant, "_recover_registry_from_storage_dirs",
                        lambda *a: pytest.fail("recupero implicito"))
    report = _run(path)
    assert not report["ok"] and report["errors"] == ["configurazione_non_disponibile"]
    assert path.read_text() == "NON-JSON-PRIVATO"
    assert "NON-JSON-PRIVATO" not in json.dumps(report)


def test_source_mismatch_stops_before_opening_tenant_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "configured_registries", lambda *a: pytest.fail("config aperta"))
    report = probe.run_probe(tmp_path / "missing.json", expected_sha="a" * 40,
                            expected_source_sha="0" * 64)
    assert report["errors"] == ["installed_probe_source_mismatch"] and not report["ok"]


def test_postgres_configuration_error_does_not_fallback_to_sqlite(tmp_path, monkeypatch):
    path, _ = _configuration(tmp_path)
    def failed(*a, **kw):
        raise RuntimeError("segreto: dsn non disponibile")
    monkeypatch.setattr("web.services.registro_letture_runtime.registro_per_percorsi", failed)
    report = _run(path)
    assert not report["ok"] and report["studi"][0]["codice"] == "registro_non_disponibile"
    assert "segreto" not in json.dumps(report)



def test_forensic_sources_use_the_native_reader_applicability(registries):
    from pct.registro_letture.lettori import applicabile_lettore
    writer, reader = registries
    regular = _object("documento-ordinario", "a" * 64)
    forensic = Oggetto("documento", "acquisizione-riservata", sha256="b" * 64,
                       origine="legal_document_ingestion")
    assert applicabile_lettore("ocr_forense", forensic.origine)
    assert not applicabile_lettore("motore_documenti", forensic.origine)
    writer.registra_inventario("studio-a", "caso-misto", [regular, forensic])
    # Anche i lavori preesistenti erroneamente attribuiti restano osservabili,
    # senza diventare pendenti di un lettore cui la fonte non appartiene.
    with writer.connection() as conn:
        for name in ("motore_documenti", "ocr_forense", "analisi_forense"):
            conn.execute("INSERT INTO letture_lavori(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,"
                         "lettore,stato,aggiornato_il) VALUES(?,?,?,?,?,?,?,?)",
                         ("studio-a", "caso-misto", "documento", forensic.oggetto_id, forensic.impronta,
                          name, "pending", writer._adesso()))
    report = probe.inspect_registry(reader, "studio-a")
    assert report["fonti_presenti"] == 2
    for name in ("motore_documenti", "ocr", "presidio_economico", "ocr_forense", "analisi_forense"):
        assert report["lettori"][name]["pendenti"] == 1, (name, report["lettori"][name])
    assert report["lettori"]["scadenze_pdf"]["mai_richieste"] == 1
    assert report["lavori"]["motori"]["motore_documenti"]["pending"] == 0
    assert report["lavori"]["motori"]["ocr_forense"]["pending"] == 1
    assert report["lavori"]["non_applicabili"] == 1
    assert "acquisizione-riservata" not in json.dumps(report)
    assert not report["pannelli_certificati"]


def test_workflow_probe_expands_registry_inside_container_and_runs_installed_source(tmp_path):
    import shlex
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/deploy-hetzner.yml").read_text(encoding="utf-8")
    title = "      - name: Riscontro SQL dei registri letture installati\n"
    block = workflow.split(title, 1)[1].split("\n      - name:", 1)[0]
    script = "\n".join(line[10:] for line in block.split("        run: |\n", 1)[1].splitlines())
    assert workflow.index("Verifiche post-deploy (container + health)") < workflow.index(title)
    assert workflow.index("Riscontro ricerca installata e barriere anonime") < workflow.index(title)
    assert "exec timeout --kill-after=15 270 python -m deploy.hetzner.verify_reading_registries" in script
    assert "StrictHostKeyChecking=yes" in script and "GlobalKnownHostsFile=/dev/null" in script
    # Sostituisce soltanto i confini SSH/Docker: il comando sh, il parser CLI,
    # la configurazione nativa e tutte le query SQLite sono realmente eseguiti.
    script = script.replace("cd /opt/iusentra/repo && ", "cd " + shlex.quote(str(root)) + " && ")
    path, database = _configuration(tmp_path)
    writer = RegistroLetture(database)
    writer.registra_inventario("studio-a", "caso-privato", [_object("doc-privato", "a" * 64)])
    writer.close()
    before = path.read_bytes(), database.read_bytes()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    scripts = {
        "ssh": "import os, sys\nos.execvpe('bash', ['bash', '-c', sys.argv[-1]], os.environ)\n",
        "docker": (
            "import os, sys\n"
            "assert sys.argv[1] == 'compose'\n"
            "assert sys.argv[sys.argv.index('exec') + 1:sys.argv.index('sh')] == ['-T', 'app']\n"
            "env = dict(os.environ)\n"
            "env['PCT_TENANTS_REGISTRY'] = env['PROBE_TEST_CONTAINER_REGISTRY']\n"
            "os.execvpe('sh', sys.argv[sys.argv.index('sh'):], env)\n"
        ),
    }
    for name, content in scripts.items():
        executable = bin_dir / name
        executable.write_text("#!" + sys.executable + "\n" + content, encoding="utf-8")
        executable.chmod(0o700)
    (bin_dir / "python").symlink_to(sys.executable)
    installed = tmp_path / "deploy/hetzner/verify_reading_registries.py"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(Path(probe.__file__).read_bytes())
    env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
           "HOME": str(tmp_path), "GITHUB_SHA": "a" * 40,
           "HETZNER_USER": "synthetic", "HETZNER_HOST": "synthetic.invalid",
           "PCT_TENANTS_REGISTRY": str(tmp_path / "host-registry-must-not-be-read.json"),
           "PROBE_TEST_CONTAINER_REGISTRY": str(path), "PYTHONPATH": str(root)}
    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=45, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "artifacts/deploy/reading-registries-verification.json").read_text())
    assert report["ok"] and report["read_only"]
    assert report["expected_sha"] == "a" * 40
    assert report["source_sha256"] == hashlib.sha256(installed.read_bytes()).hexdigest()
    assert report["studi"][0]["fonti_presenti"] == 1
    assert report["originali_aperti"] == report["motori_avviati"] == 0
    assert not report["pannelli_certificati"]
    assert (path.read_bytes(), database.read_bytes()) == before
    assert "caso-privato" not in result.stdout



def test_empty_canonical_scope_never_adopts_legacy_owner_or_certifies_completion(registries):
    writer, reader = registries
    writer.registra_inventario("single-studio", "caso-privato", [_object("doc-privato", "a" * 64)])
    report = probe.inspect_registry(reader, "studio-a")
    assert report["schema_pronto"] is True
    assert report["fonti_presenti"] == 0 and report["fonti_fuori_scope"] == 1
    assert not report["inventario_censito"] and not report["letture_complete"]
    assert not report["pannelli_certificati"]
    assert all(sum(counts.values()) == 0 for counts in report["lettori"].values())
    assert "single-studio" not in json.dumps(report)
    own_report = probe.inspect_registry(reader, "single-studio")
    assert own_report["fonti_presenti"] == 1 and own_report["fonti_fuori_scope"] == 0



def test_native_legacy_diagnosis_reports_only_current_strong_matches_without_adoption(registries):
    writer, reader = registries
    current = [_object("source-private-1", "a" * 64), _object("source-private-2", "b" * 64)]
    writer.registra_inventario("studio-a", "case-private", current)
    writer.segna_letto("studio-a", "case-private", current[0], "motore_documenti", versione="fixture")
    writer.registra_inventario("single-studio", "case-private", current)
    for item in current:
        writer.segna_letto("single-studio", "case-private", item, "motore_documenti", versione="fixture")
    report = probe.inspect_registry(reader, "studio-a")
    assert report["proprieta_legacy"] == {
        "copertura": "inventario_censito", "con_positivo_canonico": 1, "senza_positivo_canonico": 1,
        "adozione_eseguita": False, "proprietario_legacy_esplicito": False,
    }
    assert not report["letture_complete"] and not report["pannelli_certificati"]
    assert len(writer.letture("studio-a", "case-private")) == 1
    assert "source-private" not in json.dumps(report) and "case-private" not in json.dumps(report)


def test_cli_passes_the_validated_registry_to_native_owner_declaration(tmp_path):
    path, database = _configuration(tmp_path)
    configuration = json.loads(path.read_text())
    configuration["single-studio"] = {
        **configuration["studio-a"], "id": "separate-declared-owner", "slug": "single-studio",
        "storage_key": "studio-a", "db_config": {"mode": "SQLITE"},
    }
    path.write_text(json.dumps(configuration), encoding="utf-8")
    writer = RegistroLetture(database)
    obj = _object("private-document", "a" * 64)
    writer.registra_inventario("single-studio", "private-case", [obj])
    writer.segna_letto("single-studio", "private-case", obj, "motore_documenti", versione="fixture")
    writer.registra_inventario("studio-a", "private-case", [obj])
    writer.close()
    before = path.read_bytes(), database.read_bytes()
    report = _run(path)
    assert report["ok"] is True
    canonical = report["studi"][1]
    assert canonical["proprieta_legacy"]["proprietario_legacy_esplicito"] is True
    assert canonical["proprieta_legacy"]["senza_positivo_canonico"] == 0
    assert canonical["lettori"]["motore_documenti"]["positive"] == 0
    assert (path.read_bytes(), database.read_bytes()) == before



@pytest.mark.parametrize("raw", [{"mode": "BACKEND-INVALIDO-PRIVATO"}, ["CONFIG-PRIVATA"]])
def test_invalid_raw_tenant_backend_never_reaches_existing_sqlite_fallback(tmp_path, monkeypatch, raw):
    path, database = _configuration(tmp_path)
    writer = RegistroLetture(database)
    writer.close()
    configuration = json.loads(path.read_text())
    configuration["studio-a"]["db_config"] = raw
    path.write_text(json.dumps(configuration), encoding="utf-8")
    before = path.read_bytes(), database.read_bytes()
    monkeypatch.setattr("web.services.registro_letture_runtime.registro_per_percorsi",
                        lambda *a, **k: pytest.fail("config invalida ha aperto un database alternativo"))
    report = _run(path)
    assert not report["ok"] and report["studi"] == []
    assert report["errors"] == ["configurazione_non_disponibile"]
    assert "PRIVAT" not in json.dumps(report)
    assert (path.read_bytes(), database.read_bytes()) == before
