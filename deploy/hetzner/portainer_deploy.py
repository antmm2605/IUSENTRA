#!/usr/bin/env python3
"""Deploy the canonical Git stack through the local Portainer API.

Run after CI, backup and image build. Credentials never leave the server.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.request


BASE = "http://127.0.0.1:19000/api"
COMPOSE = "deploy/hetzner/docker-compose.hetzner.yml"
RELEASE_COMPOSE = "deploy/hetzner/docker-compose.portainer-release.yml"
REPOSITORY = "https://github.com/antmm2605/IUSENTRA.git"


def expected_web_user(environment):
    value = environment.get("IUSENTRA_WEB_UID_GID") or "0:0"
    if value not in {"0:0", "100:101"}:
        raise RuntimeError("Identità Compose del web non supportata")
    return value


def stack_environment(compose_text, environment, repo, sha):
    """Only forward variables referenced by Compose, never the full shell."""
    names = set(re.findall(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)", compose_text))
    values = {name: environment[name] for name in names if name in environment}
    web_user = expected_web_user(environment)
    web_db = environment.get("IUSENTRA_WEB_NORMATTIVA_DB", "")
    web_index = environment.get("IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR", "")
    if web_db or web_index:
        match = re.fullmatch(r"(/data/normativa/\.lex-read-catalogue/gen-[0-9a-f]{20})/normattiva\.sqlite", web_db)
        if web_user != "100:101" or not match or web_index != match[1] + "/vettori_normattiva":
            raise ValueError("Il web richiede una coppia Normattiva verificata nella stessa generazione")
        library = environment.get("PCT_CODICI_LEGGI_DB", "")
        if not re.fullmatch(r"/data/normativa/(?:[A-Za-z0-9_.-]+/)*(?:codici_leggi|biblioteca-storica)\.sqlite", library) or ".." in Path(library).parts:
            raise ValueError("Specificare il percorso canonico indipendente della Biblioteca")
    voice = environment.get("IUSENTRA_WEB_LEX_PRIVATE_DEMO") or "0"
    transport = environment.get("IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT") or "portainer-bind"
    if voice not in {"0", "1"} or transport != "portainer-bind":
        raise ValueError("Configurazione della prova vocale non valida")
    if voice == "1" and web_user != "100:101":
        raise ValueError("La prova vocale è riservata al servizio web senza privilegi")
    values.update({
        "COMPOSE_PROFILES": environment.get("COMPOSE_PROFILES", ""),
        "IUSENTRA_APP_IMAGE": f"iusentra-app:{sha}",
        "IUSENTRA_CADDYFILE": str(repo / "deploy/hetzner/Caddyfile"),
        "IUSENTRA_PROMETHEUS_CONFIG": str(repo / "prometheus.yml"),
        "IUSENTRA_MONITORING_CONFIG": str(repo / "monitoring"),
    })
    # Portainer writes these values to stack.env. Single quotes prevent Compose
    # from expanding literal dollar signs in secrets a second time.
    result = []
    for name, value in sorted(values.items()):
        if "\n" in value or "\r" in value:
            raise ValueError(f"Variabile multilinea non supportata: {name}")
        quoted = "'" + value.replace("'", "\\'") + "'"
        result.append({"name": name, "value": quoted})
    return result


def request(path, token=None, payload=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=240) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # Responses can contain the submitted configuration: do not print them.
        raise RuntimeError(f"Portainer {path}: HTTP {error.code}") from None


def verify_release_containers(expected_image):
    """Verify the immutable release and return whether all app services are ready."""
    healthy = True
    for service in ("app", "scheduler-worker", "ocr-worker", "static-assets"):
        ids = subprocess.check_output([
            "docker", "ps", "-q", "--filter", "label=com.docker.compose.project=iusentra",
            "--filter", f"label=com.docker.compose.service={service}",
        ], text=True).split()
        if len(ids) != 1:
            raise RuntimeError(f"Numero container inatteso: {service}")
        container = json.loads(subprocess.check_output(
            ["docker", "inspect", ids[0]], text=True
        ))[0]
        if container["Image"] != expected_image["Id"]:
            raise RuntimeError(f"Immagine non aggiornata: {service}")
        if service == "app" and container["Name"] != "/iusentra-app":
            raise RuntimeError("Nome container applicativo non canonico")
        if service in ("app", "scheduler-worker", "ocr-worker") and expected_web_user(os.environ) == "100:101":
            if container["Config"].get("User") != "100:101":
                raise RuntimeError(f"Il servizio {service} non usa l'identità di release attesa")
            cmd = ["docker", "exec", ids[0], "id"]
            effective_uid = subprocess.check_output([*cmd, "-u"], text=True).strip()
            effective_gid = subprocess.check_output([*cmd, "-g"], text=True).strip()
            if (effective_uid, effective_gid) != ("100", "101"):
                raise RuntimeError(f"Il servizio {service} non è in esecuzione come utente applicativo")
        healthy = healthy and container.get("State", {}).get("Health", {}).get("Status") == "healthy"
    return healthy


def stack_services_ready(repo):
    """A repeated release must still restore missing or stopped infrastructure."""
    services = subprocess.check_output([
        "docker", "compose", "--env-file",
        os.environ.get("IUSENTRA_ENV_FILE", "/opt/iusentra/.env.hetzner"),
        "-f", str(repo / COMPOSE), "config", "--services",
    ], text=True).split()
    ids = subprocess.check_output([
        "docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=iusentra",
    ], text=True).split()
    if not services or not ids:
        return False
    containers = json.loads(subprocess.check_output(["docker", "inspect", *ids], text=True))
    for service in services:
        matches = [c for c in containers
                   if c["Config"]["Labels"].get("com.docker.compose.service") == service]
        if len(matches) != 1:
            return False
        state = matches[0]["State"]
        if service == "audit-worm-init":
            if state.get("Status") != "exited" or state.get("ExitCode") != 0:
                return False
        elif not state.get("Running") or state.get("Health", {}).get("Status", "healthy") != "healthy":
            return False
    return True


def release_is_effectively_ready(state, expected_image, repo, sha):
    """Accept Portainer's error status only when Docker proves the release is live."""
    actual = (state.get("GitConfig") or {}).get("ConfigHash")
    if actual != sha:
        raise RuntimeError("Commit Portainer diverso dal commit richiesto")
    return verify_release_containers(expected_image) and stack_services_ready(repo)


def main():
    repo = Path(__file__).resolve().parents[2]
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("Commit non valido")
    reference = f"refs/tags/iusentra-release-{sha}"
    remote_ref = subprocess.check_output(
        ["git", "ls-remote", REPOSITORY, reference], text=True
    ).split()
    if not remote_ref or remote_ref[0] != sha:
        raise RuntimeError("Tag di release verificata mancante o non coerente")
    expected_image = json.loads(subprocess.check_output(
        ["docker", "image", "inspect", f"iusentra-app:{sha}"], text=True
    ))[0]
    if expected_image["Config"].get("Labels", {}).get("org.opencontainers.image.revision") != sha:
        raise RuntimeError("Immagine priva del commit di release atteso")
    credential = Path("/opt/iusentra/portainer/admin-password")
    token = request("/auth", payload={
        "Username": "admin", "Password": credential.read_text().strip(),
    })["jwt"]
    endpoints = [e for e in request("/endpoints", token)
                 if e.get("URL") == "unix:///var/run/docker.sock" and e.get("Type") == 1]
    if len(endpoints) != 1:
        raise RuntimeError("Ambiente Docker locale non univoco")
    endpoint = endpoints[0]["Id"]
    env = stack_environment((repo / COMPOSE).read_text(), os.environ, repo, sha)
    stacks = [s for s in request("/stacks", token)
              if s["Name"] == "iusentra" and s["EndpointId"] == endpoint]
    if len(stacks) > 1:
        raise RuntimeError("Stack IUSENTRA duplicato")
    payload = {"RepositoryReferenceName": reference, "Env": env}
    if stacks:
        stack = stacks[0]
        # Portainer normalizes GitHub clone URLs by removing the .git suffix.
        if (stack.get("GitConfig") or {}).get("URL") not in {
            REPOSITORY, REPOSITORY.removesuffix(".git"),
        }:
            raise RuntimeError("Lo stack esistente non usa il repository atteso")
        if stack.get("AdditionalFiles") != [RELEASE_COMPOSE]:
            raise RuntimeError("Lo stack non usa il file Compose delle immagini verificate")
        if (stack["GitConfig"].get("ConfigHash") == sha and stack.get("Env") == env):
            try:
                ready = release_is_effectively_ready(stack, expected_image, repo, sha)
            except RuntimeError:
                ready = False
            if ready and stack_services_ready(repo):
                suffix = "già healthy"
                if stack.get("Status") != 1:
                    suffix += f" (stato Portainer {stack.get('Status')} ignorato dopo verifica Docker)"
                print(f"Portainer: stack=iusentra id={stack['Id']} commit={sha} {suffix}")
                return
        payload.update({"Prune": False, "RepullImageAndRedeploy": False})
        result = request(f"/stacks/{stack['Id']}/git/redeploy?endpointId={endpoint}",
                         token, payload, "PUT")
    else:
        payload.update({"Name": "iusentra", "RepositoryURL": REPOSITORY,
                        "ComposeFile": COMPOSE, "AdditionalFiles": [RELEASE_COMPOSE],
                        "RepositoryAuthentication": False})
        result = request(f"/stacks/create/standalone/repository?endpointId={endpoint}",
                         token, payload, "POST")
    stack_id = result.get("Id") or result.get("Stack", {}).get("Id")
    if not stack_id:
        raise RuntimeError("Portainer non ha restituito l'identificativo dello stack")
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        state = request(f"/stacks/{stack_id}", token)
        if state.get("Status") == 1:
            release_is_effectively_ready(state, expected_image, repo, sha)
            print(f"Portainer: stack=iusentra id={stack_id} commit={sha}")
            return
        if state.get("Status") == 4:
            if release_is_effectively_ready(state, expected_image, repo, sha):
                print(
                    f"Portainer: stack=iusentra id={stack_id} commit={sha} "
                    "healthy nonostante stato Portainer error"
                )
                return
            raise RuntimeError("Deploy Portainer non riuscito; container non coerenti")
        if state.get("Status") != 3:
            raise RuntimeError("Deploy Portainer non riuscito; consultare il pannello")
        time.sleep(5)
    raise RuntimeError("Timeout deploy Portainer; nessun deploy alternativo eseguito")


if __name__ == "__main__":
    main()
