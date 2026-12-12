from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
OPENAPI = REPO_ROOT / "docs" / "openapi.yaml"


def _openapi() -> dict:
    payload = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_api_contracts_generati_e_allineati():
    result = subprocess.run(
        [sys.executable, "scripts/react-migration/generate_api_contracts.py", "--check"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_invoice_receipts_contract_requires_exact_command_and_session():
    routes = _openapi()['paths']['/api/fatturazione/{invoice_id}/incassi']
    for method in ('get', 'post'):
        assert routes[method]['security'] == [{'cookieSession': []}]
        assert '503' in routes[method]['responses']
        summary = routes[method]['responses']['200']['content']['application/json']['schema']['properties']['summary']
        assert summary['properties']['paid_cents']['nullable'] is True
        assert 'REVIEW' in summary['properties']['status']['enum']
    variants = routes['post']['requestBody']['content']['application/json']['schema']['oneOf']
    assert len(variants) == 2
    assert all(item['additionalProperties'] is False for item in variants)
    assert all({'command_key', 'scope', 'expected_revision'} <= set(item['required']) for item in variants)
    receipt = next(item for item in variants if item['properties']['operation']['enum'] == ['receipt'])
    assert receipt['properties']['amount_cents']['minimum'] == 1


def test_openapi_validazione_strutturale():
    result = subprocess.run(
        [sys.executable, "scripts/validate_openapi.py", "docs/openapi.yaml"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_openapi_copre_endpoint_p0_p1_con_sicurezza():
    document = _openapi()
    operations = []
    for path, path_item in document["paths"].items():
        for method, operation in path_item.items():
            if method in {"get", "post", "put", "patch", "delete"}:
                operations.append((path, method.upper(), operation))

    assert len(operations) >= 180
    p0_p1 = [operation for _path, _method, operation in operations if operation["x-priority"] in {"P0", "P1"}]
    assert len(p0_p1) >= 90
    assert all(operation["x-tenant-scope"] == "current_tenant" for operation in p0_p1)
    assert all(operation.get("x-rbac-permission") for operation in p0_p1)
    assert all(
        operation.get("x-provider-verification")
        in {"auth-error", "success+auth-error", "client-token-error", "public-safe-error", "public-session"}
        for operation in p0_p1
    )

    documented_paths = set(document["paths"])
    assert "/api/v1/ui/fascicoli" in documented_paths
    assert "/api/v1/ui/fascicoli/{id_fasc}" in documented_paths
    assert "/api/v1/ui/impostazioni" in documented_paths
    assert "/api/v1/ui/utenti/{id_utente}/ruolo" in documented_paths
    assert "/api/v1/ui/sito-studio/builder/assets/upload" in documented_paths
    assert "/api/v1/ui/client-portal/dashboard" in documented_paths
    assert "/api/v1/ui/client-portal/public/invites/{token}" in documented_paths


def test_openapi_portale_lex_audio_documenta_formati_permessi_e_csrf():
    op = _openapi()["paths"]["/api/v1/pubblico/portale/{token}/lex-audio"]["post"]
    assert op["security"] == [{"clientPortalToken": [], "cookieSession": []}]
    assert any(p["name"] == "X-CSRF-Token" and p["required"] for p in op["parameters"])
    assert set(op["requestBody"]["content"]) == {"audio/wav", "text/plain"}
    assert set(op["responses"]["200"]["content"]) == {"audio/wav", "application/json"}
    assert {"403", "410", "413", "415", "429", "503"} <= op["responses"].keys()


def test_openapi_provider_verification_reale():
    result = subprocess.run(
        [sys.executable, "scripts/verify_openapi_provider.py"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "auth-error=" in result.stdout
    assert "public-safe=" in result.stdout
    assert "success=" in result.stdout
    assert "backend-security=1" in result.stdout


def test_openapi_error_schema_documenta_formato_reale_e_normalizzato():
    document = _openapi()
    error_schema = document["components"]["schemas"]["ErrorResponse"]
    properties = error_schema["properties"]
    for field in ("error", "message", "code", "errore", "codice", "request_id", "details"):
        assert field in properties
    for response_name in ("BadRequest", "Unauthorized", "Forbidden", "NotFound", "ValidationError"):
        response = document["components"]["responses"][response_name]
        assert response["content"]["application/json"]["schema"]["$ref"].startswith("#/components/schemas/")
