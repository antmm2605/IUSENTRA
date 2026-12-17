"""Proiezione esplicita di una pratica Windows nel portale dello studio autenticato."""
import hashlib
import json
import re
from datetime import datetime, timezone

from web.services.react_client_portal_bridge import (
    _actor_id, _can, _current_tenant_id, _public_url, make_invite_token,
    repository_for_current_request,
)


def sync_selection(payload):
    denied = dict(ok=False, code="forbidden", message="Verifica lo studio e i permessi di accesso.")
    if not all(_can(key) for key in ("clienti.scrivi", "fascicoli.leggi")):
        return denied
    tenant = _current_tenant_id()
    if tenant != "qa-portale-753":
        return denied
    if payload is None:
        return dict(ok=True, destination=tenant)
    if payload.get("destination") != tenant:
        return denied

    def field(key):
        value = payload.get(key)
        return value.strip() if isinstance(value, str) else ""

    invalid = dict(ok=False, code="validation_error", message="Controlla cliente, identificativo fiscale e fascicolo.")
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", field(k)) for k in ("client", "matter")):
        return invalid
    cf = field("fiscalCode").upper()
    if not re.fullmatch(r"(?:[A-Z0-9]{16}|[0-9]{11})", cf):
        return invalid
    if not field("name") or not field("title") or any(len(field(k)) > 500 for k in payload):
        return invalid

    def key(*parts):
        return "win_" + hashlib.sha256(json.dumps([tenant, *parts]).encode()).hexdigest()[:32]

    repo = repository_for_current_request()
    cid = key(field("client"), cf)
    fid = key("matter", field("matter"))
    profile = repo.get_profile(tenant, cid)
    if profile and (profile["fiscal_code"] != cf or profile["display_name"] != field("name")):
        return invalid
    previous = repo._fetchone(
        "SELECT * FROM client_portal_matters WHERE tenant_id = ? AND fascicolo_id = ?", (tenant, fid)
    )
    if previous and previous["client_id"] != cid:
        return denied
    if not profile:
        repo.ensure_profile(tenant, client_id=cid, display_name=field("name"), fiscal_code=cf)
    data = {k: field(k) for k in ("number", "court", "registryNumber", "year")}
    status = field("status") or "attiva"
    changed = (not previous or previous["title"] != field("title") or previous["status"] != status
               or json.loads(previous["data_json"] or "{}") != data)
    matter = previous
    if changed:
        matter = repo.ensure_matter(tenant, client_id=cid, fascicolo_id=fid,
                                    title=field("title"), status=status, data=data)
        repo.record_audit(tenant, "studio", _actor_id(), "windows.sync", "matter", matter["id"])
    result = dict(ok=True, changed=changed, id=matter["id"])
    if payload.get("invite") is not True:
        return result
    for row in repo.inviti_studio(tenant, cliente_id=cid):
        if (row["matter_id"] == matter["id"] and row["status"] in ("attivo", "accettato")
                and datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc)):
            return dict(result, message="Accesso presente. Gestisci il link dal portale.")
    created = repo.create_invite(
        tenant, client_id=cid, matter_id=matter["id"], actor_id=_actor_id(),
        expires_days=repo.get_settings(tenant).get("inviteExpiresDays") or 14,
        token_value=make_invite_token(tenant), channel="link",
        metadata={"matterTitle": field("title"), "clientName": field("name")},
    )
    return dict(result, inviteId=created["invite"]["id"],
                inviteUrl=_public_url("/portale-cliente/invito/" + created["token"]))
