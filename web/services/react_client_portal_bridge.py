"""Bridge JSON React per Portale Cliente e Mini App Cliente."""

from __future__ import annotations

import base64
import hashlib
import hmac
import mimetypes
import re
import secrets
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import current_app, g, request, session
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename
from zoneinfo import ZoneInfo

from pct.client_portal import (
    ClientPortalError,
    ClientPortalRepository,
    DEFAULT_CLIENT_PORTAL_SETTINGS,
    json_loads,
    utc_now,
)
from pct.postgres_runtime_support import database_config_to_dsn, resolve_runtime_postgres_dsn
from pct.preventivi import StatoPreventivo
from pct.tenant import GestioneTenant
from web.services.client_portal_preventivo_stati import (
    e_proponibile,
    richiede_trasmissione,
    stato_di,
)
from web.services.client_signature_providers import (
    InternalGraphicSignatureProvider,
    SignatureType,
    build_signature_evidence_pack,
)
from web.services.feature_flags import is_feature_enabled
from web.services.tenant_paths import tenant_data_path


CLIENT_PORTAL_SESSION_TOKEN = "client_portal_token"
CLIENT_PORTAL_ENV_KEYS = ("IUSENTRA_CLIENT_PORTAL_DATABASE_URL", "CLIENT_PORTAL_DATABASE_URL")
ROME = ZoneInfo("Europe/Rome")
NON_OPERATIONAL_PORTAL_WORDS = ("demo", "sample", "mock")
CLIENT_PORTAL_PUBLIC_ERROR = "Accesso cliente non valido o non più disponibile."
SIGNING_IDENTITY_DOCUMENT_REQUEST_ID = "documento-identita"
CLIENT_DOCUMENT_SATISFIED_STATUSES = {"caricato", "generato", "in_revisione", "approvato", "firmato_definitivo"}


def _text(value: Any, default: str = "") -> str:
    text = " ".join(str(value or "").split()).strip()
    return text if text else default


def _invalid_invite_payload() -> dict[str, Any]:
    return {"ok": False, "code": "invalid_invite", "message": CLIENT_PORTAL_PUBLIC_ERROR}


def _is_non_operational_portal_text(*values: Any) -> bool:
    value = " ".join(_text(item).lower() for item in values)
    return any(re.search(rf"\b{re.escape(word)}\b", value) for word in NON_OPERATIONAL_PORTAL_WORDS)


def _core_runtime_func(name: str):
    func = (current_app.extensions.get("core_runtime", {}) or {}).get(name)
    return func if callable(func) else None


def _audit(action: str, resource_type: str = "", resource_id: str = "", details: str = "") -> None:
    audit_func = _core_runtime_func("audit")
    if callable(audit_func):
        audit_func(action, resource_type, resource_id, details)


def _actor_id() -> str:
    user = g.get("utente_corrente")
    return _text(getattr(user, "id", "")) or _text(getattr(user, "username", "")) or "operatore"


def _actor_label() -> str:
    user = g.get("utente_corrente")
    return _text(getattr(user, "nome_completo", "")) or _text(getattr(user, "username", "")) or "Operatore studio"


def _can(permission: str) -> bool:
    user = g.get("utente_corrente")
    return bool(user and getattr(user, "ha_permesso", lambda _permission: False)(permission))


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64_decode(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _token_secret() -> bytes:
    return _text(current_app.secret_key or current_app.config.get("SECRET_KEY") or "iusentra-client-portal").encode("utf-8")


def _tenant_locator() -> str:
    tenant = getattr(g, "tenant", None)
    return (
        _text(getattr(tenant, "slug", ""))
        or _text(getattr(g, "tenant_context_slug", ""))
        or _text(session.get("tenant_slug"))
        or "single-studio"
    )


def make_invite_token(tenant_locator: str) -> str:
    payload = _b64_encode(
        f"v=1;t={tenant_locator};iat={utc_now()}".encode("utf-8")
    )
    nonce = secrets.token_urlsafe(24)
    signed = f"{payload}.{nonce}".encode("utf-8")
    signature = _b64_encode(hmac.new(_token_secret(), signed, hashlib.sha256).digest())
    return f"cp1.{payload}.{signature}.{nonce}"


def tenant_locator_from_token(token: str) -> str:
    parts = _text(token).split(".")
    if len(parts) != 4 or parts[0] != "cp1":
        raise ClientPortalError("Invito non valido.")
    payload, signature, nonce = parts[1], parts[2], parts[3]
    expected = _b64_encode(hmac.new(_token_secret(), f"{payload}.{nonce}".encode("utf-8"), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        raise ClientPortalError("Invito non valido.")
    decoded = _b64_decode(payload).decode("utf-8", errors="strict")
    data = dict(item.split("=", 1) for item in decoded.split(";") if "=" in item)
    tenant = _text(data.get("t"))
    if not tenant:
        raise ClientPortalError("Invito non valido.")
    return tenant


def _portal_root_from_clienti_path(clienti_path: str | Path) -> Path:
    anchor = Path(clienti_path).expanduser().resolve()
    parent = anchor.parent
    root = parent.parent if parent.name.lower() == "clienti" else parent
    return root / "client_portal"


def _repository_from_anchor(clienti_path: str | Path, *, postgres_dsn: str = "") -> ClientPortalRepository:
    root = _portal_root_from_clienti_path(clienti_path)
    root.mkdir(parents=True, exist_ok=True)
    return ClientPortalRepository(root / "client_portal.db", postgres_dsn=postgres_dsn)


def repository_for_current_request() -> ClientPortalRepository:
    clienti_path = tenant_data_path(
        "CLIENTI_DB",
        str(current_app.config.get("CLIENTI_DB") or "./data/clienti/anagrafica.json"),
        require_tenant=True,
    )
    dsn = resolve_runtime_postgres_dsn(config=current_app.config, env_url_keys=CLIENT_PORTAL_ENV_KEYS)
    return _repository_from_anchor(clienti_path, postgres_dsn=dsn)


def repository_for_token(token: str) -> ClientPortalRepository:
    locator = tenant_locator_from_token(token)
    if locator == "single-studio" or not current_app.config.get("MULTI_TENANT"):
        dsn = resolve_runtime_postgres_dsn(config=current_app.config, env_url_keys=CLIENT_PORTAL_ENV_KEYS)
        return _repository_from_anchor(
            str(current_app.config.get("CLIENTI_DB") or "./data/clienti/anagrafica.json"),
            postgres_dsn=dsn,
        )

    registry = _text(current_app.config.get("TENANTS_REGISTRY"))
    if not registry:
        raise ClientPortalError("Studio non disponibile per l'invito.")
    tenant_manager = GestioneTenant(registry_path=registry)
    studio = tenant_manager.get(locator)
    if studio is None:
        raise ClientPortalError("Studio non disponibile per l'invito.")
    paths = tenant_manager.percorsi_dati(locator, reconcile_aliases=False)
    dsn = (
        resolve_runtime_postgres_dsn(config=current_app.config, env_url_keys=CLIENT_PORTAL_ENV_KEYS)
        or database_config_to_dsn(studio.database)
    )
    return _repository_from_anchor(paths["CLIENTI_DB"], postgres_dsn=dsn)


def _current_tenant_id() -> str:
    return _tenant_locator()


def _clienti_manager():
    getter = _core_runtime_func("get_clienti")
    return getter() if callable(getter) else None


def _fascicoli_manager():
    getter = _core_runtime_func("get_fascicoli")
    return getter() if callable(getter) else None


def _cliente_by_id(client_id: str):
    manager = _clienti_manager()
    return manager.get(client_id) if manager is not None and client_id else None


def _fascicolo_by_id(fascicolo_id: str):
    manager = _fascicoli_manager()
    return manager.get(fascicolo_id) if manager is not None and fascicolo_id else None


def _is_non_operational_fascicolo(fascicolo: Any) -> bool:
    return _is_non_operational_portal_text(
        getattr(fascicolo, "titolo", ""),
        getattr(fascicolo, "numero", ""),
        getattr(fascicolo, "nome_cliente", ""),
        getattr(fascicolo, "controparte", ""),
    )


def _cliente_options() -> list[dict[str, str]]:
    manager = _clienti_manager()
    if manager is None:
        return []
    result = []
    for cliente in manager.tutti():
        result.append(
            {
                "id": _text(getattr(cliente, "id", "")),
                "label": _text(getattr(cliente, "nome_completo", "")) or "Cliente senza nome",
                "email": _text(getattr(getattr(cliente, "recapiti", None), "email", "")),
                "phone": _text(getattr(getattr(cliente, "recapiti", None), "cellulare", "")) or _text(getattr(getattr(cliente, "recapiti", None), "telefono", "")),
                "fiscalCode": _text(getattr(cliente, "identificativo_fiscale", "")),
            }
        )
    return result


def _fascicolo_options() -> list[dict[str, str]]:
    manager = _fascicoli_manager()
    if manager is None:
        return []
    result = []
    for fascicolo in manager.tutti(archiviati=True):
        if _is_non_operational_fascicolo(fascicolo):
            continue
        stato = getattr(getattr(fascicolo, "stato", ""), "value", getattr(fascicolo, "stato", ""))
        result.append(
            {
                "id": _text(getattr(fascicolo, "id", "")),
                "label": _text(getattr(fascicolo, "titolo", "")) or _text(getattr(fascicolo, "numero", "")) or "Fascicolo",
                "number": _text(getattr(fascicolo, "numero", "")),
                "clientId": _text(getattr(fascicolo, "id_cliente", "")),
                "clientName": _text(getattr(fascicolo, "nome_cliente", "")),
                "status": _text(stato).lower(),
                "openedAt": _text(getattr(fascicolo, "data_apertura", "")),
            }
        )
    return result


def _fascicoli_for_client(client_id: str) -> list[Any]:
    manager = _fascicoli_manager()
    if manager is None or not client_id:
        return []
    result = []
    for fascicolo in manager.tutti(archiviati=True):
        if _is_non_operational_fascicolo(fascicolo):
            continue
        if _text(getattr(fascicolo, "id_cliente", "")) == client_id:
            result.append(fascicolo)
    return result


def _profile_from_cliente(cliente: Any) -> dict[str, str]:
    recapiti = getattr(cliente, "recapiti", None)
    documento = getattr(cliente, "documento", None)
    return {
        "client_id": _text(getattr(cliente, "id", "")),
        "display_name": _text(getattr(cliente, "nome_completo", "")) or "Cliente",
        "email": _text(getattr(recapiti, "email", "")),
        "phone": _text(getattr(recapiti, "cellulare", "")) or _text(getattr(recapiti, "telefono", "")),
        "fiscal_code": _text(getattr(cliente, "identificativo_fiscale", "")),
        "identity_expires_at": _text(getattr(documento, "data_scadenza", "")),
    }


def _matter_from_fascicolo(fascicolo: Any) -> dict[str, Any]:
    stato = getattr(getattr(fascicolo, "stato", ""), "value", getattr(fascicolo, "stato", ""))
    return {
        "client_id": _text(getattr(fascicolo, "id_cliente", "")),
        "fascicolo_id": _text(getattr(fascicolo, "id", "")),
        "title": _text(getattr(fascicolo, "titolo", "")) or _text(getattr(fascicolo, "numero", "")) or "Pratica",
        "status": _text(stato).lower() or "attiva",
        "opened_at": _text(getattr(fascicolo, "data_apertura", "")),
        "data": {
            "number": _text(getattr(fascicolo, "numero", "")),
            "court": _text(getattr(fascicolo, "tribunale", "")),
            "registryNumber": _text(getattr(fascicolo, "numero_rg", "")),
            "year": _text(getattr(fascicolo, "anno_rg", "")),
            "counterparty": _text(getattr(fascicolo, "controparte", "")),
        },
    }


def _iso_to_rome_label(value: Any) -> str:
    text = _text(value)
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        local = parsed.astimezone(ROME)
        return local.strftime("%d/%m/%Y %H:%M")
    except Exception:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", text):
            y, m, d = text.split("-")
            return f"{d}/{m}/{y}"
        return text


def _normalise_studio_datetime(value: Any) -> str:
    text = _text(value)
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ROME)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _is_public_http_url(value: str) -> bool:
    parsed = urlparse(_text(value))
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _public_url(path: str) -> str:
    base = (
        _text(current_app.config.get("IUSENTRA_BASE_URL"))
        or _text(current_app.config.get("PUBLIC_BASE_URL"))
        or _text(current_app.config.get("APP_PUBLIC_URL"))
        or _text(request.url_root)
    ).rstrip("/")
    return f"{base}/{path.lstrip('/')}"


def _public_row(row: dict[str, Any], *, include_private: bool = False) -> dict[str, Any]:
    cleaned = dict(row or {})
    for key in ("token_hash", "stored_name"):
        cleaned.pop(key, None)
    for key, value in list(cleaned.items()):
        if key.endswith("_json"):
            cleaned[key[:-5]] = json_loads(value, {} if value == "{}" else [])
            cleaned.pop(key, None)
    # Il token cifrato dell'invito resta sul server anche se e' cifrato: e' la
    # credenziale d'accesso al portale del cliente e non ha motivo di viaggiare.
    # Si rimostra solo su richiesta esplicita dell'avvocato autenticato.
    metadata = cleaned.get("metadata")
    if isinstance(metadata, dict) and "token_cifrato" in metadata:
        cleaned["metadata"] = {chiave: valore for chiave, valore in metadata.items() if chiave != "token_cifrato"}
    for key in ("created_at", "updated_at", "uploaded_at", "accepted_at", "expires_at", "starts_at", "ends_at", "submitted_at", "completed_at", "read_at"):
        if key in cleaned:
            cleaned[f"{key}_label"] = _iso_to_rome_label(cleaned.get(key))
    if not include_private:
        cleaned.pop("created_by", None)
        cleaned.pop("updated_by", None)
        # L'evidence pack di firma (hash IP, user agent, riferimento token, hash
        # documenti) è materiale probatorio lato studio: non va mai restituito al
        # cliente nel payload del portale.
        cleaned.pop("evidence", None)
    return cleaned


def _public_rows(rows: list[dict[str, Any]], *, include_private: bool = False) -> list[dict[str, Any]]:
    return [_public_row(row, include_private=include_private) for row in rows]


def _normalized_portal_label(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", _text(value).casefold())
    return "".join(char for char in normalized if not unicodedata.combining(char))


def _is_identity_document_request(row: dict[str, Any]) -> bool:
    label = _normalized_portal_label(f"{row.get('title', '')} {row.get('description', '')}")
    return "identita" in label and ("documento" in label or "carta" in label)


def _document_satisfies_request(document: dict[str, Any], request_row: dict[str, Any]) -> bool:
    if _text(document.get("matter_id")) != _text(request_row.get("matter_id")):
        return False
    if _text(document.get("status")) not in CLIENT_DOCUMENT_SATISFIED_STATUSES:
        return False
    request_id = _text(request_row.get("id"))
    document_request_id = _text(document.get("request_id"))
    if request_id and document_request_id == request_id:
        return True
    return document_request_id == SIGNING_IDENTITY_DOCUMENT_REQUEST_ID and _is_identity_document_request(request_row)


def _matching_document_for_request(request_row: dict[str, Any], documents: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((document for document in documents if _document_satisfies_request(document, request_row)), None)


def _shape_document_requests(
    requests_rows: list[dict[str, Any]],
    documents: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    shaped: list[dict[str, Any]] = []
    for request_row in requests_rows:
        item = dict(request_row or {})
        document = _matching_document_for_request(item, documents)
        if document:
            document_status = _text(document.get("status"))
            item["document_id"] = _text(document.get("id"))
            item["document_filename"] = _text(document.get("filename"))
            item["document_status"] = document_status
            item["document_request_id"] = _text(document.get("request_id"))
            if document_status == "approvato":
                item["status"] = "approvato"
            elif _text(item.get("status")) == "richiesto":
                item["status"] = "ricevuto"
        shaped.append(item)
    return shaped


def _pending_document_requests(requests_rows: list[dict[str, Any]], documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    done_statuses = {"caricato", "ricevuto", "approvato"}
    return [
        item
        for item in requests_rows
        if _text(item.get("status")) not in done_statuses
        and _matching_document_for_request(item, documents) is None
    ]


def _features_payload() -> dict[str, bool]:
    keys = (
        "routes.appV2.clientPortal.enabled",
        "routes.appV2.clientPortal.notifications",
        "routes.appV2.clientPortal.webPush",
        "routes.appV2.clientPortal.videoCalls",
        "routes.appV2.clientPortal.signatures",
        "routes.appV2.clientPortal.signingWorkflow",
    )
    return {key: is_feature_enabled(key, current_app.config) for key in keys}


def _shape_dashboard(snapshot: dict[str, Any]) -> dict[str, Any]:
    profiles = {_text(row.get("client_id")): _public_row(row, include_private=True) for row in snapshot.get("profiles", [])}
    documents = list(snapshot.get("documents", []) or [])
    document_requests = _shape_document_requests(list(snapshot.get("documentRequests", []) or []), documents)
    summary = dict(snapshot.get("summary", {}) or {})
    summary["pendingDocuments"] = len(_pending_document_requests(document_requests, documents))
    matters = []
    for matter in snapshot.get("matters", []):
        shaped = _public_row(matter, include_private=True)
        shaped["client"] = profiles.get(_text(matter.get("client_id")), {})
        matters.append(shaped)
    return {
        "summary": summary,
        "clients": list(profiles.values()),
        "matters": matters,
        "invites": _public_rows(snapshot.get("invites", []), include_private=True),
        "documentRequests": _public_rows(document_requests, include_private=True),
        "documents": _public_rows(documents, include_private=True),
        "signatures": _public_rows(snapshot.get("signatures", []), include_private=True),
        "messages": _public_rows(snapshot.get("messages", []), include_private=True),
        "appointments": _public_rows(snapshot.get("appointments", []), include_private=True),
        "notifications": _public_rows(snapshot.get("notifications", []), include_private=True),
        "questionnaires": _public_rows(snapshot.get("questionnaires", []), include_private=True),
        "surveys": _public_rows(snapshot.get("surveys", []), include_private=True),
        "evidencePacks": _public_rows(snapshot.get("evidencePacks", []), include_private=True),
        "settings": snapshot.get("settings") or DEFAULT_CLIENT_PORTAL_SETTINGS,
    }


def _preventivo_options() -> list[dict[str, str]]:
    """Opzioni preventivo per il form invito (solo con workflow firma attivo).

    Comprende anche i preventivi soltanto generati o verificati: mandarli alla
    firma del cliente è esattamente l'atto che li trasmette, quindi escluderli
    avrebbe reso il percorso irraggiungibile finché l'avvocato non li inviava da
    un'altra pagina. Restano fuori bozza e calcolo in corso: il documento da
    proporre non esiste ancora.
    """

    if not is_feature_enabled("routes.appV2.clientPortal.signingWorkflow", current_app.config):
        return []
    getter = _core_runtime_func("get_preventivi")
    manager = getter() if callable(getter) else None
    if manager is None:
        return []
    options = []
    for preventivo in manager.tutti_preventivi():
        if not e_proponibile(preventivo):
            continue
        options.append(
            {
                "id": _text(getattr(preventivo, "id", "")),
                "label": f"{_text(getattr(preventivo, 'numero', ''))} — {_text(getattr(preventivo, 'oggetto', ''))}"[:90],
                "clientId": _text(getattr(preventivo, "id_cliente", "")),
                "status": stato_di(preventivo),
            }
        )
    return options


def build_studio_dashboard_payload() -> dict[str, Any]:
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    snapshot = _shape_dashboard(repo.dashboard_snapshot(tenant_id))
    return {
        "ok": True,
        "surface": "studio",
        "title": "Portale Clienti",
        "featureFlags": _features_payload(),
        "canWrite": _can("clienti.scrivi"),
        "clientOptions": _cliente_options(),
        "matterOptions": _fascicolo_options(),
        "preventivoOptions": _preventivo_options(),
        "actions": {
            "createInvite": "/api/v1/ui/client-portal/studio/invites",
            "sendMessage": "/api/v1/ui/client-portal/studio/messages",
            "documentRequest": "/api/v1/ui/client-portal/studio/document-requests",
            "signatureRequest": "/api/v1/ui/client-portal/studio/signature-requests",
            "appointment": "/api/v1/ui/client-portal/studio/appointments",
            "settings": "/api/v1/ui/client-portal/studio/settings",
        },
        **snapshot,
    }


def create_invite_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    client_id = _text(payload.get("clientId"))
    fascicolo_id = _text(payload.get("matterId") or payload.get("fascicoloId"))
    cliente = _cliente_by_id(client_id)
    fascicolo = _fascicolo_by_id(fascicolo_id)
    if cliente is None:
        return {"ok": False, "code": "validation_error", "message": "Cliente non trovato."}
    if fascicolo is None and not fascicolo_id:
        linked_fascicoli = _fascicoli_for_client(client_id)
        if len(linked_fascicoli) == 1:
            fascicolo = linked_fascicoli[0]
            fascicolo_id = _text(getattr(fascicolo, "id", ""))
        elif len(linked_fascicoli) > 1:
            return {"ok": False, "code": "validation_error", "message": "Scegli uno dei fascicoli collegati al cliente."}
        else:
            return {"ok": False, "code": "validation_error", "message": "Nessun fascicolo collegato al cliente."}
    if fascicolo is None:
        return {"ok": False, "code": "validation_error", "message": "Fascicolo non trovato."}
    if _is_non_operational_fascicolo(fascicolo):
        return {"ok": False, "code": "validation_error", "message": "Il fascicolo selezionato non è disponibile nel Portale Cliente."}
    if _text(getattr(fascicolo, "id_cliente", "")) and _text(getattr(fascicolo, "id_cliente", "")) != client_id:
        return {"ok": False, "code": "validation_error", "message": "Il fascicolo selezionato non è collegato al cliente."}
    preventivo_id = _text(payload.get("preventivoId"))
    preventivo_da_trasmettere = None
    gestione_preventivi = None
    if preventivo_id:
        # L'invito può referenziare un preventivo del cliente: usato dal workflow
        # di firma per evidenziarlo. Validazione di appartenenza qui, lato studio.
        getter = _core_runtime_func("get_preventivi")
        gestione_preventivi = getter() if callable(getter) else None
        preventivo = gestione_preventivi.get_preventivo(preventivo_id) if gestione_preventivi else None
        if preventivo is None or _text(getattr(preventivo, "id_cliente", "")) != client_id:
            return {"ok": False, "code": "validation_error", "message": "Il preventivo selezionato non è collegato al cliente."}
        if not e_proponibile(preventivo):
            return {"ok": False, "code": "validation_error", "message": "Il preventivo selezionato non è in uno stato che si possa mandare alla firma del cliente."}
        if richiede_trasmissione(preventivo):
            preventivo_da_trasmettere = preventivo
    profile = repo.ensure_profile(tenant_id, **_profile_from_cliente(cliente))
    matter_payload = _matter_from_fascicolo(fascicolo)
    matter_payload["client_id"] = client_id
    matter = repo.ensure_matter(tenant_id, **matter_payload)
    token = make_invite_token(_tenant_locator())
    metadata = {"matterTitle": matter.get("title"), "clientName": profile.get("display_name")}
    if preventivo_id:
        metadata["preventivoId"] = preventivo_id
    created = repo.create_invite(
        tenant_id,
        client_id=client_id,
        matter_id=matter["id"],
        expires_days=int(payload.get("expiresDays") or repo.get_settings(tenant_id).get("inviteExpiresDays") or 14),
        channel=_text(payload.get("channel")) or "email",
        notes=_text(payload.get("message")),
        actor_id=_actor_id(),
        metadata=metadata,
        token_value=token,
    )
    if preventivo_da_trasmettere is not None and gestione_preventivi is not None:
        # Mandare alla firma È la trasmissione del preventivo: senza questo
        # passaggio il cliente aprirebbe il portale e non troverebbe nulla,
        # perché la mini app mostra solo i preventivi già comunicati.
        gestione_preventivi.cambia_stato_preventivo(preventivo_id, StatoPreventivo.INVIATO)
        _audit(
            "client_portal.preventivo.inviato",
            "preventivo",
            preventivo_id,
            f"{_actor_label()} ha mandato il preventivo alla firma del cliente dal Portale Cliente.",
        )
    invite_url = _public_url(f"/portale-cliente/invito/{created['token']}")
    repo.add_notification(
        tenant_id,
        client_id=client_id,
        matter_id=matter["id"],
        title="Invito al portale disponibile",
        body="Lo studio ha predisposto l'accesso alla pratica.",
        kind="invito",
        href="/portale-cliente",
    )
    _audit("client_portal.invite.create", "portale_cliente", created["invite"]["id"], f"{_actor_label()} ha creato un invito cliente.")
    return {"ok": True, "message": "Invito creato.", "invite": _public_row(created["invite"], include_private=True), "inviteUrl": invite_url, "dashboard": build_studio_dashboard_payload()}


def revoke_invite(invite_id: str, *, stato_atteso: str | None = None) -> dict[str, Any]:
    if not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    row = repo.revoke_invite(tenant_id, invite_id, actor_id=_actor_id(), stato_atteso=stato_atteso)
    _audit("client_portal.invite.revoke", "portale_cliente", invite_id, f"{_actor_label()} ha revocato un invito cliente.")
    return {"ok": True, "message": "Invito revocato.", "invite": _public_row(row, include_private=True), "dashboard": build_studio_dashboard_payload()}


def update_settings_from_payload(
    payload: dict[str, Any], *, attese: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not _can("admin.configura"):
        return {"ok": False, "code": "forbidden", "message": "Permesso admin.configura richiesto."}
    allowed: dict[str, Any] = {}
    for key in ("inviteExpiresDays", "maxUploadMb"):
        if key in payload:
            allowed[key] = int(payload.get(key) or 0)
    for key in ("notifications", "videoCalls", "signatures"):
        if isinstance(payload.get(key), dict):
            allowed[key] = dict(payload[key])
    repo = repository_for_current_request()
    try:
        settings = repo.update_settings(_current_tenant_id(), allowed, actor_id=_actor_id(), attese=attese)
    except ClientPortalError as exc:
        return {"ok": False, "code": "validation_error", "message": str(exc)}
    _audit("client_portal.settings.update", "portale_cliente", _current_tenant_id(), "Impostazioni Portale Cliente aggiornate.")
    return {"ok": True, "message": "Impostazioni aggiornate.", "settings": settings}


def studio_add_message(payload: dict[str, Any]) -> dict[str, Any]:
    if not _can("messaggi.scrivi") and not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso messaggi.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    matter_id = _text(payload.get("matterId"))
    matter = repo.get_matter(tenant_id, matter_id)
    if not matter:
        return {"ok": False, "code": "validation_error", "message": "Pratica portale non trovata."}
    message = repo.add_message(tenant_id, matter_id=matter_id, sender_type="studio", sender_id=_actor_id(), body=_text(payload.get("body")))
    repo.add_notification(tenant_id, client_id=_text(matter.get("client_id")), matter_id=matter_id, title="Nuovo messaggio dallo studio", body="Apri la chat della pratica.", kind="messaggio", href="/portale-cliente?tab=chat")
    return {"ok": True, "message": "Messaggio inviato.", "item": _public_row(message, include_private=True), "dashboard": build_studio_dashboard_payload()}


def studio_invite_link(payload: dict[str, Any]) -> dict[str, Any]:
    """Il link riservato di un invito, per l'avvocato che lo ha generato.

    Il database conserva del token solo l'impronta; il link si rimostra perche'
    accanto c'e' una copia cifrata con la chiave del server. Se manca — nessuna
    chiave configurata, oppure invito creato prima di questa protezione — si
    dice chiaramente che non e' recuperabile e va rigenerato, invece di
    mostrare un link finto.
    """
    if not _can("clienti.leggi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.leggi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    invite_id = _text(payload.get("inviteId"))
    invite = next(
        (riga for riga in (repo.dashboard_snapshot(tenant_id).get("invites") or []) if _text(riga.get("id")) == invite_id),
        None,
    ) if invite_id else None
    if not invite:
        return {"ok": False, "code": "validation_error", "message": "Invito non trovato."}
    token = repo.invite_token_in_chiaro(invite)
    if not token:
        from pct.client_portal_token_cifrato import cifratura_disponibile

        motivo = (
            "Il link non è più recuperabile: questo invito è stato creato prima che il token venisse conservato cifrato. Rigeneralo per averne uno nuovo."
            if cifratura_disponibile()
            else "Il link non è recuperabile perché il server non ha la chiave di cifratura (PCT_DOC_KEY). Rigenera l'invito quando serve inviarlo."
        )
        return {"ok": True, "available": False, "url": "", "message": motivo}
    return {
        "ok": True,
        "available": True,
        "url": _public_url(f"/portale-cliente/invito/{token}"),
        "invite": _public_row(invite, include_private=True),
    }


def studio_add_document_request(payload: dict[str, Any]) -> dict[str, Any]:
    if not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    matter_id = _text(payload.get("matterId"))
    matter = repo.get_matter(tenant_id, matter_id)
    if not matter:
        return {"ok": False, "code": "validation_error", "message": "Pratica portale non trovata."}
    item = repo.add_document_request(
        tenant_id,
        matter_id=matter_id,
        title=_text(payload.get("title")) or "Documento richiesto",
        description=_text(payload.get("description")),
        required=bool(payload.get("required", True)),
        due_at=_text(payload.get("dueAt")),
        accepted_types=[_text(item) for item in payload.get("acceptedTypes") or [] if _text(item)],
    )
    repo.add_notification(tenant_id, client_id=_text(matter.get("client_id")), matter_id=matter_id, title="Documento richiesto", body=_text(item.get("title")), kind="documento", href="/portale-cliente?tab=documenti")
    return {"ok": True, "message": "Richiesta documento aggiunta.", "item": _public_row(item, include_private=True), "dashboard": build_studio_dashboard_payload()}


def studio_add_signature_request(payload: dict[str, Any]) -> dict[str, Any]:
    if not is_feature_enabled("routes.appV2.clientPortal.signatures", current_app.config):
        return {"ok": False, "code": "feature_disabled", "message": "Firma cliente non attiva per questo studio."}
    if not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    matter_id = _text(payload.get("matterId"))
    matter = repo.get_matter(tenant_id, matter_id)
    if not matter:
        return {"ok": False, "code": "validation_error", "message": "Pratica portale non trovata."}
    document_id = _text(payload.get("documentId"))
    if document_id:
        documento = repo.get_document(tenant_id, document_id)
        if not documento or documento["matter_id"] != matter_id or documento["client_id"] != matter["client_id"]:
            return {"ok": False, "code": "validation_error", "message": "Il documento non appartiene alla pratica."}
    item = repo.add_signature_request(
        tenant_id,
        matter_id=matter_id,
        title=_text(payload.get("title")) or "Documento da firmare",
        description=_text(payload.get("description")),
        document_id=document_id,
        due_at=_text(payload.get("dueAt")),
    )
    repo.add_notification(tenant_id, client_id=_text(matter.get("client_id")), matter_id=matter_id, title="Firma richiesta", body=_text(item.get("title")), kind="firma", href="/portale-cliente?tab=firme")
    return {"ok": True, "message": "Richiesta firma aggiunta.", "item": _public_row(item, include_private=True), "dashboard": build_studio_dashboard_payload()}


def studio_upload_signature_document(file: FileStorage, payload: dict[str, Any]) -> dict[str, Any]:
    """Carica il documento da firmare e crea la richiesta firma in un solo passaggio.

    Il file viene salvato nello stesso storage degli upload del portale e collegato
    alla richiesta tramite document_id: il cliente lo scarica, lo legge e conferma
    la firma semplice con evidenza tracciata.
    """
    if not is_feature_enabled("routes.appV2.clientPortal.signatures", current_app.config):
        return {"ok": False, "code": "feature_disabled", "message": "Firma cliente non attiva per questo studio."}
    if not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    matter_id = _text(payload.get("matterId"))
    matter = repo.get_matter(tenant_id, matter_id)
    if not matter:
        return {"ok": False, "code": "validation_error", "message": "Pratica portale non trovata."}
    if file is None or not (file.filename or "").strip():
        return {"ok": False, "code": "validation_error", "message": "Seleziona il documento da far firmare (PDF)."}
    settings = repo.get_settings(tenant_id)
    limits = _upload_limits(settings)
    original_name = _safe_upload_name(file.filename or "")
    content_type = _text(file.mimetype) or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    if content_type != "application/pdf":
        return {"ok": False, "code": "validation_error", "message": "Il documento da firmare deve essere un PDF."}
    data = file.read()
    max_bytes = limits["maxUploadMb"] * 1024 * 1024
    if len(data) > max_bytes:
        actual_mb = len(data) / (1024 * 1024)
        return {
            "ok": False,
            "code": "validation_error",
            "message": f"Il PDF pesa {actual_mb:.1f} MB ma il limite è {limits['maxUploadMb']} MB.",
        }
    digest = hashlib.sha256(data).hexdigest()
    doc_id = hashlib.sha256(f"{digest}:{utc_now()}".encode("utf-8")).hexdigest()[:20]
    matter_dir = _safe_upload_name(matter_id)
    upload_root = repo.db_path.parent / "uploads"
    root = _resolved_upload_child(upload_root, matter_dir)
    root.mkdir(parents=True, exist_ok=True)
    stored_name = f"firma_{doc_id}_{original_name}"
    target = _resolved_upload_child(root, stored_name)
    target.write_bytes(data)
    document = repo.add_document(
        tenant_id,
        matter_id=matter_id,
        request_id="firma-studio",
        client_id=_text(matter.get("client_id")),
        filename=original_name,
        stored_name=f"{matter_dir}/{stored_name}",
        content_type=content_type,
        size_bytes=len(data),
        sha256=digest,
    )
    title = _text(payload.get("title")) or original_name
    item = repo.add_signature_request(
        tenant_id,
        matter_id=matter_id,
        title=title,
        description=_text(payload.get("description")),
        document_id=_text(document.get("id")),
        due_at=_text(payload.get("dueAt")),
    )
    repo.add_notification(
        tenant_id,
        client_id=_text(matter.get("client_id")),
        matter_id=matter_id,
        title="Documento da firmare",
        body=title,
        kind="firma",
        href="/portale-cliente?tab=firme",
    )
    _audit("client_portal.signature.document_upload", "signature", _text(item.get("id")), title)
    return {
        "ok": True,
        "message": f"Documento '{original_name}' allegato e richiesta firma inviata al cliente.",
        "item": _public_row(item, include_private=True),
        "document": _public_row(document, include_private=True),
        "dashboard": build_studio_dashboard_payload(),
    }


def _document_row_for_download(repo: ClientPortalRepository, tenant_id: str, document_id: str) -> dict[str, Any] | None:
    row = repo._fetchone(  # noqa: SLF001 - accesso interno consapevole, stessa classe repository
        "SELECT * FROM client_portal_documents WHERE tenant_id = ? AND id = ?",
        (tenant_id, document_id),
    )
    return row or None


def _document_download_tuple(repo: ClientPortalRepository, row: dict[str, Any]) -> tuple[Path, str, str]:
    stored = _text(row.get("stored_name"))
    upload_root = repo.db_path.parent / "uploads"
    path = _resolved_upload_child(upload_root, *stored.split("/"))
    if not path.is_file():
        raise ClientPortalError("File non più disponibile sullo storage del portale.")
    return path, _text(row.get("filename"), "documento.pdf"), _text(row.get("content_type"), "application/octet-stream")


def studio_document_download(document_id: str, *, sha_atteso: str = "") -> tuple[Path, str, str] | dict[str, Any]:
    if not _can("clienti.leggi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.leggi richiesto."}
    repo = repository_for_current_request()
    row = _document_row_for_download(repo, _current_tenant_id(), _text(document_id))
    if not row:
        return {"ok": False, "code": "not_found", "message": "Documento non trovato."}
    if sha_atteso:
        if not re.fullmatch(r"[a-f0-9]{64}", sha_atteso) or sha_atteso != _text(row.get("sha256")):
            return {"ok": False, "code": "validation_error", "message": "Il documento del portale è cambiato."}
    try:
        path, nome, mime = _document_download_tuple(repo, row)
        if sha_atteso:
            with path.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != sha_atteso:
                    return {"ok": False, "code": "validation_error", "message": "L'impronta del file non corrisponde."}
        return path, nome, mime
    except (ClientPortalError, OSError):
        return {"ok": False, "code": "not_found", "message": "Documento non disponibile."}


def client_document_download(document_id: str, *, token: str = "") -> tuple[Path, str, str] | dict[str, Any]:
    try:
        resolved = _current_client_token(token)
        invite, repo = _invite_and_repo(resolved)
        row = _document_row_for_download(repo, _text(invite.get("tenant_id")), _text(document_id))
        # il cliente può scaricare solo i documenti della propria pratica
        if not row or _text(row.get("matter_id")) != _text(invite.get("matter_id")):
            return {"ok": False, "code": "not_found", "message": "Documento non trovato."}
        return _document_download_tuple(repo, row)
    except ClientPortalError:
        return _invalid_invite_payload()


def studio_add_appointment(payload: dict[str, Any]) -> dict[str, Any]:
    if not _can("agenda.scrivi") and not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso agenda.scrivi richiesto."}
    repo = repository_for_current_request()
    tenant_id = _current_tenant_id()
    matter_id = _text(payload.get("matterId"))
    matter = repo.get_matter(tenant_id, matter_id)
    if not matter:
        return {"ok": False, "code": "validation_error", "message": "Pratica portale non trovata."}
    starts_at = _normalise_studio_datetime(payload.get("startsAt"))
    if not starts_at:
        return {"ok": False, "code": "validation_error", "message": "Indica data e ora dell'appuntamento."}
    video_url = _text(payload.get("videoUrl")) if is_feature_enabled("routes.appV2.clientPortal.videoCalls", current_app.config) else ""
    if video_url and not _is_public_http_url(video_url):
        return {"ok": False, "code": "validation_error", "message": "Link videocall non valido."}
    item = repo.add_appointment(
        tenant_id,
        matter_id=matter_id,
        title=_text(payload.get("title")) or "Appuntamento con lo studio",
        starts_at=starts_at,
        ends_at=_text(payload.get("endsAt")),
        location=_text(payload.get("location")),
        video_url=video_url,
    )
    repo.add_notification(tenant_id, client_id=_text(matter.get("client_id")), matter_id=matter_id, title="Appuntamento proposto", body=_iso_to_rome_label(item.get("starts_at")), kind="appuntamento", href="/portale-cliente?tab=appuntamenti")
    return {"ok": True, "message": "Appuntamento proposto.", "item": _public_row(item, include_private=True), "dashboard": build_studio_dashboard_payload()}


def studio_create_evidence_pack(payload: dict[str, Any]) -> dict[str, Any]:
    if not _can("clienti.scrivi"):
        return {"ok": False, "code": "forbidden", "message": "Permesso clienti.scrivi richiesto."}
    repo = repository_for_current_request()
    try:
        item = repo.create_evidence_pack(_current_tenant_id(), matter_id=_text(payload.get("matterId")), actor_id=_actor_id())
    except ClientPortalError as exc:
        return {"ok": False, "code": "validation_error", "message": str(exc)}
    return {"ok": True, "message": "Pacchetto finale preparato.", "item": _public_row(item, include_private=True), "dashboard": build_studio_dashboard_payload()}


def export_conversation(matter_id: str, *, token: str = "") -> dict[str, Any]:
    if token:
        invite, repo = _invite_and_repo(token)
        tenant_id = _text(invite.get("tenant_id"))
        if _text(invite.get("matter_id")) != matter_id:
            return {"ok": False, "code": "forbidden", "message": "Conversazione non disponibile."}
    else:
        # Senza token cliente: distinguiamo l'anonimo (nessuna sessione studio →
        # 401, coerente con client_dashboard_payload) dall'utente studio
        # autenticato ma privo di permesso (→ 403). Prima entrambi cadevano in
        # "forbidden", incoerente con la rotta gemella /public/dashboard.
        if not g.get("utente_corrente"):
            return {"ok": False, "code": "unauthorized", "message": "Accesso cliente richiesto."}
        if not _can("clienti.leggi"):
            return {"ok": False, "code": "forbidden", "message": "Permesso clienti.leggi richiesto."}
        repo = repository_for_current_request()
        tenant_id = _current_tenant_id()
    matter = repo.get_matter(tenant_id, matter_id)
    if not matter:
        return {"ok": False, "code": "validation_error", "message": "Conversazione non disponibile."}
    if not token:
        from pct.condivisione import RuoloCondivisione

        accessibile = _core_runtime_func("cliente_accessibile")
        if not callable(accessibile) or not accessibile(_text(matter.get("client_id")), RuoloCondivisione.LETTURA):
            return {"ok": False, "code": "forbidden", "message": "Conversazione non disponibile."}
    messages = _public_rows(repo.messaggi_conversazione(tenant_id, matter_id), include_private=True)
    return {
        "ok": True, "matter": _public_row(matter, include_private=True),
        "messages": messages, "generatedAt": _iso_to_rome_label(utc_now()),
    }


def _parse_datetime(value: str) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _invite_valid(invite: dict[str, Any], *, allow_accepted: bool = True) -> tuple[bool, str]:
    if not invite:
        return False, "Invito non valido."
    if _text(invite.get("revoked_at")) or _text(invite.get("status")) == "revocato":
        return False, "Invito revocato."
    status = _text(invite.get("status"))
    if status not in {"attivo", "accettato"} or (status == "accettato" and not allow_accepted):
        return False, "Invito già utilizzato."
    expires = _parse_datetime(_text(invite.get("expires_at")))
    if expires and expires < datetime.now(timezone.utc):
        return False, "Invito scaduto."
    return True, ""


def _invite_and_repo(token: str) -> tuple[dict[str, Any], ClientPortalRepository]:
    repo = repository_for_token(token)
    invite = repo.find_invite_by_token(token) or {}
    ok, message = _invite_valid(invite)
    if not ok:
        raise ClientPortalError(message)
    return invite, repo


def invite_preview_payload(token: str) -> dict[str, Any]:
    try:
        invite, repo = _invite_and_repo(token)
        snapshot = repo.client_snapshot_by_invite(invite)
        return {
            "ok": True,
            "surface": "invite",
            "invite": _public_row(invite),
            "client": _public_row(_profilo_con_scheda_studio(snapshot.get("profile", {}) or {})),
            "matter": _public_row(snapshot.get("matter", {})),
            "featureFlags": _features_payload(),
        }
    except ClientPortalError:
        return _invalid_invite_payload()


def accept_invite_token(token: str) -> dict[str, Any]:
    try:
        invite, repo = _invite_and_repo(token)
        accepted = repo.accept_invite(_text(invite.get("id")), actor_ip=_text(request.remote_addr))
        session[CLIENT_PORTAL_SESSION_TOKEN] = token
        return {"ok": True, "message": "Accesso cliente attivato.", "dashboard": client_dashboard_payload(token=token), "invite": _public_row(accepted)}
    except ClientPortalError:
        return _invalid_invite_payload()


def _current_client_token(explicit: str = "") -> str:
    return _text(explicit) or _text(request.headers.get("X-Client-Portal-Token")) or _text(session.get(CLIENT_PORTAL_SESSION_TOKEN))


def client_dashboard_payload(*, token: str = "") -> dict[str, Any]:
    resolved = _current_client_token(token)
    if not resolved:
        return {"ok": False, "code": "unauthorized", "message": "Accesso cliente richiesto."}
    try:
        invite, repo = _invite_and_repo(resolved)
        # la sessione permette di scaricare i documenti senza il codice del cliente nel link
        session[CLIENT_PORTAL_SESSION_TOKEN] = resolved
        snapshot = repo.client_snapshot_by_invite(invite)
        matter_id = _text(invite.get("matter_id"))
        documents = list(snapshot.get("documents") or [])
        document_requests = _shape_document_requests(list(snapshot.get("documentRequests") or []), documents)
        activity_count = (
            len(_pending_document_requests(document_requests, documents))
            + len([item for item in snapshot.get("signatures") or [] if _text(item.get("status")) != "firmato"])
            + len([item for item in snapshot.get("consents") or [] if not int(item.get("accepted") or 0)])
            + len([item for item in snapshot.get("questionnaires") or [] if _text(item.get("status")) == "aperto"])
        )
        return {
            "ok": True,
            "surface": "client",
            "token": resolved,
            "featureFlags": _features_payload(),
            "activityCenter": {
                "openItems": activity_count,
                "nextAction": _text((snapshot.get("matter") or {}).get("next_action")) or "Controlla documenti, privacy e messaggi.",
            },
            "invite": _public_row(invite),
            "client": _public_row(_profilo_con_scheda_studio(snapshot.get("profile", {}) or {})),
            "matter": _public_row(snapshot.get("matter", {})),
            "steps": _public_rows(snapshot.get("steps", [])),
            "documentRequests": _public_rows(document_requests),
            "documents": _public_rows(documents),
            "signatures": _public_rows(snapshot.get("signatures", [])),
            "consents": _public_rows(snapshot.get("consents", [])),
            "privacyNotice": _informativa_privacy(),
            "messages": _public_rows(snapshot.get("messages", [])),
            "appointments": _public_rows(snapshot.get("appointments", [])),
            "notifications": _public_rows(snapshot.get("notifications", [])),
            "questionnaires": _public_rows(snapshot.get("questionnaires", [])),
            "surveys": _public_rows(snapshot.get("surveys", [])),
            "evidencePacks": _public_rows(snapshot.get("evidencePacks", [])),
            "settings": snapshot.get("settings") or DEFAULT_CLIENT_PORTAL_SETTINGS,
            "uploadLimits": _upload_limits(snapshot.get("settings") or DEFAULT_CLIENT_PORTAL_SETTINGS),
            "profileCompletion": _profile_completion(_profilo_con_scheda_studio(snapshot.get("profile", {}) or {})),
            "actions": {
                "profile": "/api/v1/ui/client-portal/public/profile",
                "consent": "/api/v1/ui/client-portal/public/consents",
                "message": "/api/v1/ui/client-portal/public/messages",
                "upload": "/api/v1/ui/client-portal/public/documents",
                "signature": "/api/v1/ui/client-portal/public/signatures",
                "appointment": "/api/v1/ui/client-portal/public/appointments",
                "notification": "/api/v1/ui/client-portal/public/notifications",
                "questionnaire": "/api/v1/ui/client-portal/public/questionnaires",
                "survey": "/api/v1/ui/client-portal/public/surveys",
                "preferences": "/api/v1/ui/client-portal/public/preferences",
                "conversationExport": f"/api/v1/ui/client-portal/public/conversation-export?matterId={matter_id}",
            },
        }
    except ClientPortalError:
        return _invalid_invite_payload()


# Campi anagrafici estesi compilabili dal cliente. Vivono in
# preferences_json["anagrafica"] (nessuna migrazione schema) e vengono
# sincronizzati best-effort sulla scheda cliente dello studio.
PROFILE_EXTRA_FIELDS = (
    "birthDate",
    "birthPlace",
    "address",
    "cap",
    "city",
    "province",
    "pec",
    "vatNumber",
    "profession",
    "iban",
)

# Campi che determinano la completezza della scheda: quando sono tutti
# valorizzati lo studio riceve un messaggio in chat e una voce audit.
PROFILE_REQUIRED_FOR_COMPLETION = (
    "display_name",
    "email",
    "phone",
    "fiscal_code",
    "birthDate",
    "birthPlace",
    "address",
    "cap",
    "city",
    "province",
)


def _profile_anagrafica(profile: dict[str, Any]) -> dict[str, Any]:
    preferences = profile.get("preferences")
    if not isinstance(preferences, dict):
        preferences = json_loads(profile.get("preferences_json"), {})
    anagrafica = preferences.get("anagrafica") if isinstance(preferences, dict) else {}
    return dict(anagrafica) if isinstance(anagrafica, dict) else {}


def _informativa_privacy() -> dict[str, Any]:
    """L'informativa che il cliente deve poter leggere prima di accettare."""
    try:
        from web.services.client_portal_privacy_testi import informativa_payload

        return informativa_payload()
    except Exception:
        return {}


def _profilo_con_scheda_studio(profile: dict[str, Any]) -> dict[str, Any]:
    """Il profilo del portale completato con cio' che lo studio gia' sa.

    Non scrive nulla: e' la proiezione mostrata al cliente. Quello che il
    cliente ha scritto di suo resta la sua parola e vince; la scheda dello
    studio riempie il resto, cosi' l'interessato conferma invece di riscrivere
    dati che il fascicolo ha gia' (GDPR artt. 5 § 1 lett. d e 16).
    """
    from pct.anagrafica_cliente_portale import (
        anagrafica_dallo_studio,
        origine_dei_campi,
        unisci_anagrafica,
    )

    base = dict(profile or {})
    dal_cliente = _profile_anagrafica(base)
    for chiave, campo in (
        ("display_name", "displayName"),
        ("email", "email"),
        ("phone", "phone"),
        ("fiscal_code", "fiscalCode"),
        ("identity_expires_at", "identityExpiresAt"),
    ):
        valore = _text(base.get(chiave))
        if valore:
            dal_cliente.setdefault(campo, valore)
    try:
        dallo_studio = anagrafica_dallo_studio(_cliente_by_id(_text(base.get("client_id"))))
    except Exception:
        # La scheda dello studio e' un di piu': se non si legge, il portale
        # resta quello di prima invece di negare l'accesso all'anagrafica.
        dallo_studio = {}
    unita = unisci_anagrafica(dallo_studio=dallo_studio, dal_cliente=dal_cliente)
    base["display_name"] = unita.get("displayName") or _text(base.get("display_name"))
    base["email"] = unita.get("email", "")
    base["phone"] = unita.get("phone", "")
    base["fiscal_code"] = unita.get("fiscalCode", "")
    base["identity_expires_at"] = unita.get("identityExpiresAt", "")
    preferences = base.get("preferences")
    if not isinstance(preferences, dict):
        preferences = json_loads(base.get("preferences_json"), {})
    preferences = dict(preferences) if isinstance(preferences, dict) else {}
    preferences["anagrafica"] = unita
    base["preferences"] = preferences
    base.pop("preferences_json", None)
    base["anagrafica_origine"] = origine_dei_campi(dallo_studio=dallo_studio, dal_cliente=dal_cliente)
    return base


def _profile_completion(profile: dict[str, Any]) -> dict[str, Any]:
    anagrafica = _profile_anagrafica(profile)
    missing: list[str] = []
    for field in PROFILE_REQUIRED_FOR_COMPLETION:
        value = _text(profile.get(field)) if field in ("display_name", "email", "phone", "fiscal_code") else _text(anagrafica.get(field))
        if not value:
            missing.append(field)
    total = len(PROFILE_REQUIRED_FOR_COMPLETION)
    filled = total - len(missing)
    return {
        "complete": not missing,
        "filled": filled,
        "total": total,
        "percent": int(round(filled * 100 / total)) if total else 100,
        "missing": missing,
    }


def _campi_portale_completi(core: dict[str, str], anagrafica: dict[str, str]) -> dict[str, str]:
    """I campi dell'anagrafica del portale in un dizionario solo, come li legge
    `pct.anagrafica_cliente_portale`: i campi propri del profilo piu' quelli
    tenuti nelle preferenze."""
    campi = {chiave: _text(valore) for chiave, valore in (anagrafica or {}).items()}
    for chiave_portale, valore in (
        ("displayName", core.get("display_name")),
        ("email", core.get("email")),
        ("phone", core.get("phone")),
        ("fiscalCode", core.get("fiscal_code")),
        ("identityExpiresAt", core.get("identity_expires_at")),
    ):
        testo = _text(valore)
        if testo:
            campi[chiave_portale] = testo
    return campi


def _sync_profile_to_cliente(client_id: str, core: dict[str, str], anagrafica: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Riporta sulla scheda anagrafica dello studio quello che il cliente ha compilato.

    I dati della scheda non stanno tutti allo stesso posto: i recapiti in
    `Cliente.recapiti`, l'indirizzo in `Cliente.indirizzo_residenza`, la
    scadenza del documento in `Cliente.documento`. La mappa dei campi e i
    metodi giusti del gestore si usano qui; dove la scheda e' vuota si scrive,
    dove dice già qualcosa di diverso non si sovrascrive di nascosto: la
    divergenza torna al chiamante, che la segnala allo studio (GDPR art. 16).

    Restituisce le divergenze trovate: campo del portale -> (in scheda, dichiarato).
    """
    try:
        from pct.anagrafica_cliente_portale import aggiornamenti_per_la_scheda

        manager = _clienti_manager()
        cliente = _cliente_by_id(client_id)
        if manager is None or cliente is None:
            return {}
        aggiornamenti, divergenze = aggiornamenti_per_la_scheda(cliente, _campi_portale_completi(core, anagrafica))
        scritture = (
            ("cliente", "aggiorna", {}),
            ("recapiti", "aggiorna_recapiti", {}),
            ("indirizzo", "aggiorna_indirizzo", {"tipo": "residenza"}),
            ("documento", "aggiorna_documento", {}),
        )
        for struttura, metodo, extra in scritture:
            campi = aggiornamenti.get(struttura)
            if not campi:
                continue
            funzione = getattr(manager, metodo, None)
            if not callable(funzione):
                continue
            try:
                funzione(client_id, **extra, **campi)
            except ValueError as errore:
                # Un dato non valido (codice fiscale, partita IVA) non deve far
                # fallire il resto della scheda: si annota e si prosegue.
                current_app.logger.warning(
                    "Anagrafica portale: campo rifiutato dalla scheda cliente %s (%s): %s",
                    client_id,
                    metodo,
                    errore,
                )
        return divergenze
    except Exception:
        current_app.logger.exception("Sync anagrafica portale -> scheda cliente non riuscita per %s", client_id)
        return {}


def _segnala_divergenze_anagrafica(
    repo: Any,
    *,
    tenant_id: str,
    matter_id: str,
    client_id: str,
    display_name: str,
    divergenze: dict[str, tuple[str, str]],
) -> None:
    """Dice allo studio dove il cliente dichiara qualcosa di diverso dalla scheda.

    Il dato del fascicolo non si sovrascrive da solo: lo studio legge la
    differenza e decide se rettificare. Si scrive una volta sola per ogni
    insieme di divergenze, altrimenti ogni salvataggio ripeterebbe lo stesso
    messaggio in chat.
    """
    if not divergenze:
        return
    etichette = {
        "email": "Email",
        "phone": "Telefono",
        "pec": "PEC",
        "fiscalCode": "Codice fiscale",
        "vatNumber": "Partita IVA",
        "birthDate": "Data di nascita",
        "birthPlace": "Luogo di nascita",
        "address": "Indirizzo",
        "cap": "CAP",
        "city": "Città",
        "province": "Provincia",
        "identityExpiresAt": "Scadenza documento",
    }
    righe = [
        f"• {etichette.get(campo, campo)}: in scheda «{in_scheda}», il cliente dichiara «{dichiarato}»"
        for campo, (in_scheda, dichiarato) in sorted(divergenze.items())
    ]
    firma = "|".join(f"{campo}={dichiarato}" for campo, (_vecchio, dichiarato) in sorted(divergenze.items()))
    try:
        profilo = repo.get_profile(tenant_id, client_id) or {}
        preferenze = profilo.get("preferences")
        if not isinstance(preferenze, dict):
            preferenze = json_loads(profilo.get("preferences_json"), {})
        preferenze = dict(preferenze) if isinstance(preferenze, dict) else {}
        if _text(preferenze.get("anagrafica_divergenze_segnalate")) == firma:
            return
        nome = _text(display_name, "Il cliente")
        repo.add_message(
            tenant_id,
            matter_id=matter_id,
            sender_type="cliente",
            sender_id=client_id,
            body=(
                f"⚠️ {nome} ha dichiarato dati diversi da quelli in scheda. "
                "La scheda non è stata modificata: verificate e rettificate voi.\n" + "\n".join(righe)
            ),
        )
        repo.record_audit(
            tenant_id,
            "cliente",
            client_id,
            "client_portal.profile.divergent",
            "profile",
            _text(profilo.get("id")),
            {"campi": sorted(divergenze)},
        )
        preferenze["anagrafica_divergenze_segnalate"] = firma
        repo.update_preferences(tenant_id, client_id=client_id, preferences=preferenze)
    except Exception:
        current_app.logger.exception("Segnalazione divergenze anagrafica non riuscita per %s", client_id)


def client_update_profile(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        tenant_id = _text(invite.get("tenant_id"))
        client_id = _text(invite.get("client_id"))
        previous = repo.get_profile(tenant_id, client_id) or {}
        was_complete = _profile_completion(previous)["complete"]

        core_fields = {
            "display_name": _text(payload.get("displayName")),
            "email": _text(payload.get("email")),
            "phone": _text(payload.get("phone")),
            "fiscal_code": _text(payload.get("fiscalCode")),
            "identity_expires_at": _text(payload.get("identityExpiresAt")),
        }
        profile = repo.update_profile_fields(tenant_id, client_id=client_id, fields=core_fields)

        anagrafica = _profile_anagrafica(profile)
        for field in PROFILE_EXTRA_FIELDS:
            if field in payload:
                anagrafica[field] = _text(payload.get(field))
        profile = repo.update_preferences(tenant_id, client_id=client_id, preferences={"anagrafica": anagrafica})

        divergenze = _sync_profile_to_cliente(client_id, core_fields, anagrafica)
        _segnala_divergenze_anagrafica(
            repo,
            tenant_id=tenant_id,
            matter_id=_text(invite.get("matter_id")),
            client_id=client_id,
            display_name=_text(profile.get("display_name")),
            divergenze=divergenze,
        )

        completion = _profile_completion(profile)
        message = "Anagrafica aggiornata."
        if completion["complete"] and not was_complete:
            # Prima compilazione completa: lo studio riceve la notifica in chat
            # (visibile nel pannello /app/portale-clienti) e in audit.
            display = _text(profile.get("display_name"), "Il cliente")
            repo.add_message(
                tenant_id,
                matter_id=_text(invite.get("matter_id")),
                sender_type="cliente",
                sender_id=client_id,
                body=f"✅ {display} ha completato la scheda anagrafica: tutti i campi richiesti sono stati compilati.",
            )
            repo.record_audit(
                tenant_id,
                "cliente",
                client_id,
                "client_portal.profile.completed",
                "profile",
                _text(profile.get("id")),
                {"percent": 100},
            )
            message = "Anagrafica completata: lo studio è stato avvisato."
        elif not completion["complete"]:
            message = f"Anagrafica salvata ({completion['filled']}/{completion['total']} campi obbligatori compilati)."
        return {
            "ok": True,
            "message": message,
            "client": _public_row(_profilo_con_scheda_studio(profile)),
            "profileCompletion": completion,
            "dashboard": client_dashboard_payload(token=token),
        }
    except ClientPortalError:
        return _invalid_invite_payload()


def client_update_preferences(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        profile = repo.update_preferences(_text(invite.get("tenant_id")), client_id=_text(invite.get("client_id")), preferences=dict(payload.get("preferences") or payload))
        return {"ok": True, "message": "Preferenze aggiornate.", "client": _public_row(_profilo_con_scheda_studio(profile)), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_set_consent(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        from web.services.client_portal_privacy_testi import (
            CHIAVE_INFORMATIVA,
            DICHIARAZIONE_INFORMATIVA,
            VERSIONE_INFORMATIVA,
            testo_informativa,
        )

        chiave = _text(payload.get("key")) or CHIAVE_INFORMATIVA
        # La versione e il testo registrati sono quelli del server, mai quelli
        # arrivati dal browser: la prova del consenso deve dire che cosa
        # l'interessato aveva davanti, non che cosa il client dichiara.
        # Art. 7 § 1 GDPR: il titolare deve poter dimostrare il consenso.
        prova: dict[str, Any] = {"source": "portale_cliente"}
        versione = _text(payload.get("version")) or "1"
        if chiave == CHIAVE_INFORMATIVA:
            versione = VERSIONE_INFORMATIVA
            prova.update(
                {
                    "testo_informativa": testo_informativa(),
                    "dichiarazione": DICHIARAZIONE_INFORMATIVA,
                    "versione_informativa": VERSIONE_INFORMATIVA,
                }
            )
        consent = repo.set_consent(
            _text(invite.get("tenant_id")),
            client_id=_text(invite.get("client_id")),
            matter_id=_text(invite.get("matter_id")),
            consent_key=chiave,
            version=versione,
            accepted=bool(payload.get("accepted")),
            payload=prova,
        )
        return {"ok": True, "message": "Consenso registrato.", "item": _public_row(consent), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_send_message(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        message = repo.add_message(
            _text(invite.get("tenant_id")),
            matter_id=_text(invite.get("matter_id")),
            sender_type="cliente",
            sender_id=_text(invite.get("client_id")),
            body=_text(payload.get("body")),
        )
        return {"ok": True, "message": "Messaggio inviato.", "item": _public_row(message), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


_UPLOAD_TYPE_LABELS = {
    "application/pdf": "PDF",
    "image/jpeg": "JPG",
    "image/png": "PNG",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
    "application/msword": "DOC",
}


def _upload_types_label(types: Any) -> str:
    labels = [_UPLOAD_TYPE_LABELS.get(_text(item), _text(item).split("/")[-1].upper()) for item in (types or [])]
    return ", ".join(label for label in labels if label) or "PDF"


def _upload_limits(settings: dict[str, Any]) -> dict[str, Any]:
    allowed = list(settings.get("allowedUploadTypes") or DEFAULT_CLIENT_PORTAL_SETTINGS["allowedUploadTypes"])
    max_mb = int(settings.get("maxUploadMb") or DEFAULT_CLIENT_PORTAL_SETTINGS["maxUploadMb"])
    return {
        "maxUploadMb": max_mb,
        "allowedUploadTypes": allowed,
        "allowedLabel": _upload_types_label(allowed),
    }


def _safe_upload_name(filename: str) -> str:
    cleaned = secure_filename(filename or "")
    return cleaned or "documento_cliente"


def _resolved_upload_child(root: Path, *parts: str) -> Path:
    base = root.expanduser().resolve()
    target = base.joinpath(*parts).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ClientPortalError("Percorso documento non valido.") from exc
    return target


def _persist_client_upload(
    repo: ClientPortalRepository,
    invite: dict[str, Any],
    *,
    data: bytes,
    original_name: str,
    content_type: str,
    request_id: str,
    status: str = "caricato",
    filename_prefix: str = "",
) -> dict[str, Any]:
    """Scrive i byte nello storage tenant-aware del portale e registra la riga documento.

    Le validazioni MIME/dimensione restano a carico del chiamante: qui vivono
    solo path-safety, hash e persistenza (riusato da upload cliente, PDF
    materializzati e documenti firmati).
    """

    tenant_id = _text(invite.get("tenant_id"))
    matter_id = _text(invite.get("matter_id"))
    digest = hashlib.sha256(data).hexdigest()
    matter_dir = _safe_upload_name(matter_id)
    doc_id = hashlib.sha256(f"{digest}:{utc_now()}".encode("utf-8")).hexdigest()[:20]
    upload_root = repo.db_path.parent / "uploads"
    root = _resolved_upload_child(upload_root, matter_dir)
    root.mkdir(parents=True, exist_ok=True)
    prefix = _safe_upload_name(filename_prefix) + "_" if filename_prefix else ""
    stored_name = f"{prefix}{doc_id}_{original_name}"
    target = _resolved_upload_child(root, stored_name)
    target.write_bytes(data)
    return repo.add_document(
        tenant_id,
        matter_id=matter_id,
        request_id=_text(request_id),
        client_id=_text(invite.get("client_id")),
        filename=original_name,
        stored_name=f"{matter_dir}/{stored_name}",
        content_type=content_type,
        size_bytes=len(data),
        sha256=digest,
        status=status,
    )


def _document_bytes(repo: ClientPortalRepository, row: dict[str, Any]) -> bytes:
    """Rilegge i byte di un documento del portale dal suo storage (path-safe)."""

    path, _filename, _content_type = _document_download_tuple(repo, row)
    return path.read_bytes()


def client_upload_document(file: FileStorage, *, request_id: str = "") -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        tenant_id = _text(invite.get("tenant_id"))
        settings = repo.get_settings(tenant_id)
        allowed = set(settings.get("allowedUploadTypes") or DEFAULT_CLIENT_PORTAL_SETTINGS["allowedUploadTypes"])
        max_mb = int(settings.get("maxUploadMb") or DEFAULT_CLIENT_PORTAL_SETTINGS["maxUploadMb"])
        max_bytes = max_mb * 1024 * 1024
        original_name = _safe_upload_name(file.filename or "")
        content_type = _text(file.mimetype) or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
        if content_type not in allowed:
            return {
                "ok": False,
                "code": "validation_error",
                "message": f"Tipo file non consentito ({content_type}). Formati accettati: {_upload_types_label(allowed)}.",
            }
        data = file.read()
        if len(data) > max_bytes:
            actual_mb = len(data) / (1024 * 1024)
            return {
                "ok": False,
                "code": "validation_error",
                "message": (
                    f"Il file pesa {actual_mb:.1f} MB ma il limite dello studio è {max_mb} MB. "
                    "Riduci la dimensione (es. scansiona a risoluzione più bassa o dividi il PDF) e riprova."
                ),
            }
        item = _persist_client_upload(
            repo,
            invite,
            data=data,
            original_name=original_name,
            content_type=content_type,
            request_id=_text(request_id),
        )
        return {"ok": True, "message": "Documento caricato.", "item": _public_row(item), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_complete_signature(signature_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not is_feature_enabled("routes.appV2.clientPortal.signatures", current_app.config):
        return {"ok": False, "code": "feature_disabled", "message": "Firma cliente non attiva per questo studio."}
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        declaration = _text(payload.get("declaration")) or "Firma semplice acquisita dal Portale Cliente."
        evidence = build_signature_evidence_pack(
            signature_id=_text(signature_id),
            signature_type=SignatureType.GRAPHIC_INTERNAL,
            provider=InternalGraphicSignatureProvider.name,
            tenant_id=_text(invite.get("tenant_id")),
            client_id=_text(invite.get("client_id")),
            matter_id=_text(invite.get("matter_id")),
            consent_text=_text(payload.get("consentText")),
            consent_version=_text(payload.get("consentVersion")) or "1",
            declaration=declaration,
            ip=_text(request.remote_addr),
            user_agent=_text(request.user_agent.string if request.user_agent else ""),
            token=token,
        )
        item = repo.complete_signature(
            _text(invite.get("tenant_id")),
            signature_id,
            client_id=_text(invite.get("client_id")),
            evidence=evidence,
        )
        # _public_row(item) senza include_private rimuove l'evidence pack: al
        # cliente torna solo lo stato della firma, le evidenze restano lato studio.
        return {"ok": True, "message": "Firma registrata.", "item": _public_row(item), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_update_appointment(appointment_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        status = _text(payload.get("status"))
        if status not in {"confermato", "annullato"}:
            return {"ok": False, "code": "validation_error", "message": "Stato appuntamento non valido."}
        item = repo.update_appointment_status(
            _text(invite.get("tenant_id")),
            appointment_id,
            status=status,
            actor_id=_text(invite.get("client_id")),
            actor_type="cliente",
            matter_id=_text(invite.get("matter_id")),
        )
        return {"ok": True, "message": "Appuntamento aggiornato.", "item": _public_row(item), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_mark_notification(notification_id: str) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        item = repo.mark_notification_read(_text(invite.get("tenant_id")), notification_id, client_id=_text(invite.get("client_id")))
        return {"ok": True, "message": "Notifica aggiornata.", "item": _public_row(item), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_submit_questionnaire(questionnaire_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        item = repo.submit_questionnaire(
            _text(invite.get("tenant_id")),
            questionnaire_id,
            matter_id=_text(invite.get("matter_id")),
            responses=dict(payload.get("responses") or {}),
            client_id=_text(invite.get("client_id")),
        )
        return {"ok": True, "message": "Questionario inviato.", "item": _public_row(item), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()


def client_submit_survey(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        token = _current_client_token()
        invite, repo = _invite_and_repo(token)
        item = repo.submit_survey(
            _text(invite.get("tenant_id")),
            matter_id=_text(invite.get("matter_id")),
            rating=int(payload.get("rating") or 0),
            comment=_text(payload.get("comment")),
            client_id=_text(invite.get("client_id")),
        )
        return {"ok": True, "message": "Valutazione inviata.", "item": _public_row(item), "dashboard": client_dashboard_payload(token=token)}
    except ClientPortalError:
        return _invalid_invite_payload()
