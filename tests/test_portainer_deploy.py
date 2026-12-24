"""Fast release guards for the Portainer handoff (no production mutations)."""

import importlib.util
import json
from pathlib import Path, PurePosixPath
import urllib.error

import pytest


SPEC = importlib.util.spec_from_file_location(
    "portainer_deploy", Path(__file__).parents[1] / "deploy/hetzner/portainer_deploy.py"
)
deploy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deploy)


def test_only_compose_variables_leave_shell():
    env = {"SECRET": "dollar$VALUE", "GH_TOKEN": "private", "COMPOSE_PROFILES": "audit-worm"}
    values = {p["name"]: p["value"] for p in deploy.stack_environment(
        "${SECRET} $${GH_TOKEN}", env, PurePosixPath("/opt/iusentra/repo"), "a" * 40
    )}
    assert "GH_TOKEN" not in values
    assert values["SECRET"] == "'dollar$VALUE'"
    assert values["COMPOSE_PROFILES"] == "'audit-worm'"
    assert values["IUSENTRA_APP_IMAGE"] == "'iusentra-app:" + "a" * 40 + "'"
    assert values["IUSENTRA_CADDYFILE"] == "'/opt/iusentra/repo/deploy/hetzner/Caddyfile'"


def test_multiline_cannot_inject_another_environment_variable():
    with pytest.raises(ValueError, match="SECRET"):
        deploy.stack_environment("${SECRET}", {"SECRET": "value\nOTHER=bad"}, Path("/repo"), "a" * 40)


def test_http_failure_does_not_expose_configuration(monkeypatch):
    def fail(*args, **kwargs):
        raise urllib.error.HTTPError("url", 500, "secret-configuration", {}, None)

    monkeypatch.setattr(deploy.urllib.request, "urlopen", fail)
    with pytest.raises(RuntimeError) as error:
        deploy.request("/stacks", "private-token", {"Env": "secret"})
    assert str(error.value) == "Portainer /stacks: HTTP 500"
    assert "secret" not in str(error.value)


def test_portainer_error_status_is_accepted_only_with_verified_release(monkeypatch, capsys):
    sha = "a" * 40
    env = [{"name": "IUSENTRA_APP_IMAGE", "value": "'iusentra-app:" + sha + "'"}]
    real_read = deploy.Path.read_text
    monkeypatch.setattr(deploy.Path, "read_text", lambda p, *a, **kw:
                        "test-credential" if p.name == "admin-password" else real_read(p, *a, **kw))
    monkeypatch.setattr(deploy, "stack_environment", lambda *a, **kw: env)
    monkeypatch.setattr(deploy, "verify_release_containers", lambda expected: True)
    monkeypatch.setattr(deploy, "stack_services_ready", lambda repo: True)

    def output(args, **kwargs):
        if args[:2] == ["git", "rev-parse"]:
            return sha
        if args[:2] == ["git", "ls-remote"]:
            return sha + "\trefs/tags/iusentra-release-" + sha
        assert args[:3] == ["docker", "image", "inspect"]
        return json.dumps([{"Id": "image", "Config": {"Labels": {"org.opencontainers.image.revision": sha}}}])

    def request(path, token=None, payload=None, method=None):
        if path == "/auth":
            return {"jwt": "test-token"}
        if path == "/endpoints":
            return [{"Id": 1, "URL": "unix:///var/run/docker.sock", "Type": 1}]
        if path == "/stacks":
            return [{"Id": 1, "Name": "iusentra", "EndpointId": 1, "Status": 4, "Env": env,
                     "GitConfig": {"URL": deploy.REPOSITORY, "ConfigHash": sha},
                     "AdditionalFiles": [deploy.RELEASE_COMPOSE]}]
        raise AssertionError("Non deve richiedere redeploy quando la release è già verificata")

    monkeypatch.setattr(deploy.subprocess, "check_output", output)
    monkeypatch.setattr(deploy, "request", request)

    deploy.main()

    assert "stato Portainer 4 ignorato dopo verifica Docker" in capsys.readouterr().out


def test_portainer_error_status_after_redeploy_requires_verified_release(monkeypatch, capsys):
    sha = "a" * 40
    real_read = deploy.Path.read_text
    monkeypatch.setattr(deploy.Path, "read_text", lambda p, *a, **kw:
                        "test-credential" if p.name == "admin-password" else real_read(p, *a, **kw))
    monkeypatch.setattr(deploy, "stack_environment", lambda *a, **kw: [])
    monkeypatch.setattr(deploy, "verify_release_containers", lambda expected: True)
    monkeypatch.setattr(deploy, "stack_services_ready", lambda repo: True)

    def output(args, **kwargs):
        if args[:2] == ["git", "rev-parse"]:
            return sha
        if args[:2] == ["git", "ls-remote"]:
            return sha + "\trefs/tags/iusentra-release-" + sha
        assert args[:3] == ["docker", "image", "inspect"]
        return json.dumps([{"Id": "image", "Config": {"Labels": {"org.opencontainers.image.revision": sha}}}])

    def request(path, token=None, payload=None, method=None):
        if path == "/auth":
            return {"jwt": "test-token"}
        if path == "/endpoints":
            return [{"Id": 1, "URL": "unix:///var/run/docker.sock", "Type": 1}]
        if path == "/stacks":
            return [{"Id": 1, "Name": "iusentra", "EndpointId": 1, "Status": 4,
                     "GitConfig": {"URL": deploy.REPOSITORY, "ConfigHash": "0" * 40},
                     "AdditionalFiles": [deploy.RELEASE_COMPOSE]}]
        if path == "/stacks/1/git/redeploy?endpointId=1":
            return {"Id": 1}
        if path == "/stacks/1":
            return {"Id": 1, "Status": 4, "GitConfig": {"ConfigHash": sha}}
        raise AssertionError(path)

    monkeypatch.setattr(deploy.subprocess, "check_output", output)
    monkeypatch.setattr(deploy, "request", request)

    deploy.main()

    assert "healthy nonostante stato Portainer error" in capsys.readouterr().out


@pytest.mark.parametrize("repository,accepted", [
    (deploy.REPOSITORY, True),
    (deploy.REPOSITORY.removesuffix(".git"), True),
    (deploy.REPOSITORY + ".untrusted", False),
    ("https://example.com/antmm2605/IUSENTRA", False),
])
def test_redeploy_accepts_only_the_canonical_repository(monkeypatch, repository, accepted):
    sha = "a" * 40
    real_read = deploy.Path.read_text
    monkeypatch.setattr(deploy.Path, "read_text", lambda p, *a, **kw:
                        "test-credential" if p.name == "admin-password" else real_read(p, *a, **kw))

    def output(args, **kwargs):
        if args[:2] == ["git", "rev-parse"]:
            return sha
        if args[:2] == ["git", "ls-remote"]:
            return sha + "\trefs/tags/iusentra-release-" + sha
        assert args[:3] == ["docker", "image", "inspect"]
        return json.dumps([{"Id": "image", "Config": {"Labels": {"org.opencontainers.image.revision": sha}}}])

    class RedeployRequested(Exception):
        pass

    def request(path, token=None, payload=None, method=None):
        if path == "/auth":
            return {"jwt": "test-token"}
        if path == "/endpoints":
            return [{"Id": 1, "URL": "unix:///var/run/docker.sock", "Type": 1}]
        if path == "/stacks":
            return [{"Id": 1, "Name": "iusentra", "EndpointId": 1,
                     "GitConfig": {"URL": repository}, "AdditionalFiles": [deploy.RELEASE_COMPOSE]}]
        assert path == "/stacks/1/git/redeploy?endpointId=1"
        assert method == "PUT"
        assert payload["RepositoryReferenceName"] == "refs/tags/iusentra-release-" + sha
        assert payload["Prune"] is False
        raise RedeployRequested

    monkeypatch.setattr(deploy.subprocess, "check_output", output)
    monkeypatch.setattr(deploy, "request", request)
    if accepted:
        with pytest.raises(RedeployRequested):
            deploy.main()
    else:
        with pytest.raises(RuntimeError, match="repository atteso"):
            deploy.main()


@pytest.mark.parametrize("health,ready", [("healthy", True), ("starting", False), ("unhealthy", False)])
def test_release_readiness_requires_healthy_workers(monkeypatch, health, ready):
    def output(args, **kwargs):
        if args[:2] == ["docker", "ps"]:
            return args[-1].split("=")[-1]
        service = args[-1]
        return json.dumps([{"Name": "/iusentra-app" if service == "app" else service,
                            "Image": "release", "State": {"Health": {"Status": health}}}])

    monkeypatch.setattr(deploy.subprocess, "check_output", output)
    assert deploy.verify_release_containers({"Id": "release"}) is ready


@pytest.mark.parametrize("caddy_present,caddy_running,init_exit,ready", [
    (True, True, 0, True),
    (True, False, 0, False),
    (False, False, 0, False),
    (True, True, 1, False),
])
def test_unchanged_release_still_restores_infrastructure(monkeypatch, caddy_present, caddy_running, init_exit, ready):
    containers = [{"Config": {"Labels": {"com.docker.compose.service": "audit-worm-init"}},
                   "State": {"Status": "exited", "ExitCode": init_exit}}]
    if caddy_present:
        containers.append({"Config": {"Labels": {"com.docker.compose.service": "caddy"}},
                           "State": {"Running": caddy_running}})

    def output(args, **kwargs):
        if args[:2] == ["docker", "compose"]:
            return "caddy\naudit-worm-init\n"
        if args[:2] == ["docker", "ps"]:
            return "containers"
        return json.dumps(containers)

    monkeypatch.setattr(deploy.subprocess, "check_output", output)
    assert deploy.stack_services_ready(PurePosixPath("/repo")) is ready


def test_public_corpus_configuration_reaches_portainer_and_all_app_services():
    import yaml
    root = Path(__file__).parents[1]
    text = (root / 'deploy/hetzner/docker-compose.hetzner.yml').read_text()
    expected = {'IUSENTRA_SENTENZEWEB_DIRECTORY': '/data/normativa/public-corpus',
                'IUSENTRA_SENTENZEWEB_BRIDGE_URL': 'http://private-test/sentenzeweb',
                'IUSENTRA_SENTENZEWEB_BRIDGE_TOKEN': 'synthetic-only-token'}
    values = {p['name']: p['value'] for p in deploy.stack_environment(text, expected, root, 'a' * 40)}
    parsed = yaml.safe_load(text)
    for key, value in expected.items():
        assert values[key] == "'" + value + "'"
        for service in ('app', 'scheduler-worker', 'ocr-worker'):
            assert parsed['services'][service]['environment'][key] == '${' + key + ':-}'


@pytest.mark.parametrize("name,value", [
    ("IUSENTRA_TRIBUTARIO_CA_BUNDLE", "/data/certificates/tributario-ca.pem"),
    ("IUSENTRA_SENTENZA_LEX_INVENTORY_BUDGET_SECONDS", "600"),
])
def test_impostazioni_recupero_notturno_arrivano_al_git_stack(name, value):
    compose = (Path(__file__).parents[1] / deploy.COMPOSE).read_text()
    environment = {name: value, "UNRELATED_PRIVATE_VALUE": "must-stay-private"}
    values = {item["name"]: item["value"] for item in deploy.stack_environment(
        compose, environment, Path("/opt/iusentra/repo"), "a" * 40,
    )}
    assert values[name] == "'" + value + "'"
    assert "UNRELATED_PRIVATE_VALUE" not in values


def test_unprivileged_web_is_opt_in_for_app_and_workers(monkeypatch):
    compose = (Path(__file__).parents[1] / deploy.COMPOSE).read_text()
    # 24/12/2026: app, scheduler e OCR con la stessa identità (i worker da root ricreavano file non leggibili all'app).
    assert compose.count("user: \"${IUSENTRA_WEB_UID_GID:-0:0}\"") == 3
    for servizio, successivo in (("scheduler-worker", "ocr-worker"), ("ocr-worker", None)):
        blocco = compose.split(f"\n  {servizio}:", 1)[1]
        blocco = blocco.split(f"\n  {successivo}:", 1)[0] if successivo else blocco.split("\n  # ", 1)[0]
        assert 'user: "${IUSENTRA_WEB_UID_GID:-0:0}"' in blocco
    assert "  IUSENTRA_WEB_UID_GID: ${IUSENTRA_WEB_UID_GID:-0:0}" in compose.split("\nservices:", 1)[0]
    assert 'user: "${IUSENTRA_WEB_UID_GID:-0:0}"' in (
        compose.split("\n  app:", 1)[1].split("\n  scheduler-worker:", 1)[0])
    assert deploy.expected_web_user({}) == "0:0"
    env = {"IUSENTRA_WEB_UID_GID": "100:101"}
    values = {row["name"]: row["value"] for row in deploy.stack_environment(
        compose, env, Path("/repo"), "a" * 40)}
    assert values["IUSENTRA_WEB_UID_GID"] == "'100:101'"
    with pytest.raises(RuntimeError, match="non supportata"):
        deploy.stack_environment(compose, {"IUSENTRA_WEB_UID_GID": "0:101"}, Path("/repo"), "a" * 40)


@pytest.mark.parametrize(("web_config", "ids", "accepted"), [
    ("0:0", ("100", "101"), False),
    ("100:101", ("100", "0"), False),
    ("100:101", ("100", "101"), True),
])
def test_unprivileged_web_readiness_requires_effective_identity(monkeypatch, web_config, ids, accepted):
    monkeypatch.setenv("IUSENTRA_WEB_UID_GID", "100:101")

    def docker(args, text):
        if args[1] == "ps":
            return args[-1].split("=")[-1]
        if args[1] == "exec":
            assert args[2] in {"app", "scheduler-worker", "ocr-worker"} and args[3] == "id"
            return ids[0] if args[-1] == "-u" else ids[1]
        service = args[-1]
        return json.dumps([{"Name": "/iusentra-app", "Image": "sha",
                            "Config": {"User": web_config if service != "static-assets" else "iusentra"},
                            "State": {"Health": {"Status": "healthy"}}}])

    monkeypatch.setattr(deploy.subprocess, "check_output", docker)
    if accepted:
        assert deploy.verify_release_containers({"Id": "sha"})
    else:
        with pytest.raises(RuntimeError, match="identità|utente applicativo"):
            deploy.verify_release_containers({"Id": "sha"})

def test_lex_pilot_flags_only_reach_native_web_service():
    compose = (Path(__file__).parents[1] / deploy.COMPOSE).read_text()
    prefix, services = compose.split("\n  app:\n", 1)
    app, suffix = services.split("\n  scheduler-worker:\n", 1)
    for name in ("IUSENTRA_LEX_PRIVATE_DEMO", "IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT"):
        assert name + ":" in app
        assert name not in prefix + suffix
    assert 'IUSENTRA_LEX_PRIVATE_DEMO: "${IUSENTRA_WEB_LEX_PRIVATE_DEMO:-0}"' in app
    assert "IUSENTRA_LEX_PRIVATE_DEMO_GRANT" not in compose

    def values(env):
        return {p["name"]: p["value"] for p in deploy.stack_environment(compose, env, Path("/repo"), "a" * 40)}

    assert "IUSENTRA_WEB_LEX_PRIVATE_DEMO" not in values({})
    active = {
        "IUSENTRA_WEB_UID_GID": "100:101", "IUSENTRA_WEB_LEX_PRIVATE_DEMO": "1",
        "IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT": "portainer-bind",
        "IUSENTRA_LEX_PRIVATE_DEMO_GRANT": "external-value-not-forwarded",
    }
    assert values(active)["IUSENTRA_WEB_LEX_PRIVATE_DEMO"] == "'1'"
    assert "IUSENTRA_LEX_PRIVATE_DEMO_GRANT" not in values(active)
    with pytest.raises(ValueError, match="senza privilegi"):
        values(dict(active, IUSENTRA_WEB_UID_GID="0:0"))
    for override in (dict(IUSENTRA_WEB_LEX_PRIVATE_DEMO="yes"),
                     dict(IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT="overlay")):
        with pytest.raises(ValueError, match="non valida"):
            values(active | override)


def test_web_normattiva_paths_do_not_replace_worker_catalogue():
    compose = (Path(__file__).parents[1] / "deploy/hetzner/docker-compose.hetzner.yml").read_text()
    web, worker = compose.split("  app:\n", 1)[1].split("  scheduler-worker:\n", 1)
    assert "IUSENTRA_WEB_NORMATTIVA_DB" in web
    assert "IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR" in web
    assert "IUSENTRA_WEB_NORMATTIVA_DB" not in worker
    assert "IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR" not in worker
    generation = "/data/normativa/.lex-read-catalogue/gen-" + "c"*20
    env = {"IUSENTRA_WEB_UID_GID": "100:101",
           "IUSENTRA_WEB_NORMATTIVA_DB": generation + "/normattiva.sqlite",
           "IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR": generation + "/vettori_normattiva",
           "PCT_CODICI_LEGGI_DB": "/data/normativa/biblioteca/codici_leggi.sqlite",
           "PCT_NORMATTIVA_DB": "/data/normativa/normattiva.sqlite"}
    values = {x["name"]: x["value"] for x in deploy.stack_environment(compose, env, Path("/repo"), "a"*40)}
    assert values["IUSENTRA_WEB_NORMATTIVA_DB"] == "'" + generation + "/normattiva.sqlite'"
    assert values["PCT_NORMATTIVA_DB"] == "'/data/normativa/normattiva.sqlite'"
    for key, bad in [
        ("IUSENTRA_WEB_UID_GID", "0:0"),
        ("IUSENTRA_WEB_NORMATTIVA_DB", "/data/private/normattiva.sqlite"),
        ("IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR", "/data/normativa/.lex-read-catalogue/gen-"+"e"*20+"/vettori_normattiva"),
        ("PCT_CODICI_LEGGI_DB", ""),
        ("PCT_CODICI_LEGGI_DB", "/data/normativa/../codici_leggi.sqlite"),
    ]:
        with pytest.raises(ValueError):
            deploy.stack_environment(compose, {**env, key: bad}, Path("/repo"), "a"*40)
