import pytest

from deploy.openga import update_worker


def test_invalid_revision_never_executes_docker(monkeypatch):
    monkeypatch.setattr(update_worker, "command", lambda *args: pytest.fail("unexpected command"))
    with pytest.raises(ValueError, match="SHA"):
        update_worker.run("not-a-revision")


def test_different_server_revision_aborts_without_mutations(monkeypatch):
    monkeypatch.setattr(update_worker, "command", lambda *args: "b" * 40)
    monkeypatch.setattr(update_worker.subprocess, "run", lambda *args, **kwargs: pytest.fail("mutation"))
    with pytest.raises(ValueError, match="Revisione"):
        update_worker.run("a" * 40)


def test_writable_public_mount_aborts_before_build(monkeypatch):
    sha = "a" * 40
    def command(*args):
        if args[0] == "git":
            return sha
        return "old"
    monkeypatch.setattr(update_worker, "command", command)
    monkeypatch.setattr(update_worker, "inspect", lambda name: {
        "Name": "/old", "Config": {"Image": "iusentra-openga:" + "b" * 40},
        "Mounts": [{"Destination": "/catalogo", "RW": True}, {"Destination": "/modello", "RW": False}],
    })
    monkeypatch.setattr(update_worker.subprocess, "run", lambda *args, **kwargs: pytest.fail("mutation"))
    with pytest.raises(ValueError, match="read-only"):
        update_worker.run(sha)


def test_source_parity_rejects_stale_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(update_worker, "command", lambda *args: "{}")
    paths = ["pct/openga_catalogo.py", "pct/openga_query.py", "pct/openga_reranker.py",
             "pct/openga_riformulazione.py", "pct/openga_search.py", "pct/openga_identita.py",
             "pct/__init__.py", "deploy/openga/server.py"]
    for name in paths:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("sorgente verificato")
    with pytest.raises(ValueError, match="Sorgenti"):
        update_worker.verify_sources(tmp_path, "candidate")


@pytest.mark.parametrize(("different_binary", "changed_reader", "expected"), [
    (False, "", True),
    (True, "", False),
    (False, "pct/openga_recupero.py", False),
])
def test_installed_worker_and_reader_must_both_match(monkeypatch, tmp_path, different_binary, changed_reader, expected):
    monkeypatch.setattr(update_worker, "source_fingerprints", lambda *args: (
        {"server.py": "old" if different_binary else "current"}, {"server.py": "current"},
    ))
    (tmp_path / "pct").mkdir()
    (tmp_path / "pct/__init__.py").write_text('__version__ = "2.489.0"\n')
    monkeypatch.setattr(update_worker, "command", lambda *args: (
        '__version__ = "2.488.0"' if "show" in args else changed_reader
    ))
    assert update_worker.installed_sources_match(tmp_path, "old", "a" * 40, "b" * 40) is expected


def test_release_reading_gate_requires_persisted_queue_proof(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    selected = [{"relazione_id": str(i), "resource_id": "s", "resource_sha256": "a" * 64}
                for i in range(3)]
    monkeypatch.setattr(update_worker, "command", lambda *args: json.dumps(selected))
    monkeypatch.setattr(update_worker, "request", lambda *args: {"ok": True, "identita": {"sede": "003"}})
    script = tmp_path / "deploy/openga/verify_reading.py"
    script.parent.mkdir(parents=True)
    script.write_text("script verificato")
    proof = {"stato": "acquisito", "caratteri": 1000, "lettura_confermata": True,
             "approvazione_automatica": False, "scritture_dati_studio": False}
    monkeypatch.setattr(update_worker.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps(proof)))
    with pytest.raises(ValueError, match="coda"):
        update_worker.verify_reading(tmp_path, "candidato")
    proof["coda_persistente_verificata"] = True
    with pytest.raises(ValueError, match="coda"):
        update_worker.verify_reading(tmp_path, "candidato")
    proof["html_consultabile_verificato"] = True
    assert len(update_worker.verify_reading(tmp_path, "candidato")) == 3


def test_reading_failure_preserves_inner_error_and_stops(tmp_path, monkeypatch):
    import json
    import subprocess

    selected = [{"relazione_id": "015|SENTENZA|2019|201900341|201800345",
                 "resource_id": "public", "resource_sha256": "a" * 64}] * 3
    monkeypatch.setattr(update_worker, "command", lambda *args: json.dumps(selected))
    monkeypatch.setattr(update_worker, "request", lambda *args: {"ok": True, "identita": {"sede": "015"}})
    script = tmp_path / "deploy/openga/verify_reading.py"
    script.parent.mkdir(parents=True)
    script.write_text("public verification")
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        raise subprocess.CalledProcessError(1, args[0], stderr=
            "RuntimeError: Lettura ufficiale sul server non completata: non_trovato")

    monkeypatch.setattr(update_worker.subprocess, "run", fail)
    with pytest.raises(RuntimeError, match="non_trovato") as error:
        update_worker.verify_reading(tmp_path, "candidato")
    assert selected[0]["relazione_id"] in str(error.value)
    assert len(calls) == 1


def _candidato(stato="exited", componente="openga", revisione="a" * 40):
    return {"Name": "/iusentra-openga-" + "a" * 12, "State": {"Status": stato},
            "Config": {"Labels": {"io.iusentra.component": componente,
                                  "org.opencontainers.image.revision": revisione}}}


def test_candidato_fermo_della_stessa_revisione_si_rimuove_per_ripetere_il_deploy(monkeypatch):
    """24/12/2026: «Re-run failed jobs» falliva: il candidato fermato dal rinvio del primo giro occupava il nome."""
    import subprocess
    comandi = []
    monkeypatch.setattr(update_worker, "inspect", lambda name: _candidato())
    monkeypatch.setattr(update_worker, "command", lambda *args: comandi.append(args) or "")
    update_worker.remove_stale_candidate("iusentra-openga-" + "a" * 12, "a" * 40)
    assert comandi == [("docker", "rm", "iusentra-openga-" + "a" * 12)]


def test_nessun_candidato_precedente_nessuna_rimozione(monkeypatch):
    import subprocess

    def assente(name):
        raise subprocess.CalledProcessError(1, ["docker", "inspect", name])
    monkeypatch.setattr(update_worker, "inspect", assente)
    monkeypatch.setattr(update_worker, "command", lambda *args: pytest.fail("nessuna rimozione attesa"))
    update_worker.remove_stale_candidate("iusentra-openga-" + "a" * 12, "a" * 40)


@pytest.mark.parametrize("candidato", [
    _candidato(stato="running"), _candidato(componente="altro"), _candidato(revisione="b" * 40),
])
def test_omonimo_attivo_o_non_governato_blocca_senza_rimuovere(monkeypatch, candidato):
    monkeypatch.setattr(update_worker, "inspect", lambda name: candidato)
    monkeypatch.setattr(update_worker, "command", lambda *args: pytest.fail("rimozione non consentita"))
    with pytest.raises(ValueError, match="omonimo"):
        update_worker.remove_stale_candidate("iusentra-openga-" + "a" * 12, "a" * 40)
