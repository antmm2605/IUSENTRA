"""Adapter from the route's native IUSENTRA login context to the demo grant."""
from __future__ import annotations

from datetime import datetime, timezone

from .voice_demo_release import DemoGrant


def authenticated_demo_owner(grant: DemoGrant | None) -> tuple[str, str] | None:
    """Return only the native ID and current tenant, never an email or request field."""
    if grant is None:
        return None

    from flask import g, has_request_context, request

    if not has_request_context() or not request.is_secure:
        return None

    from .operational_knowledge.permission_guard import resolve_query_context

    user = g.get("utente_corrente")
    if user is None:
        return None

    raw_id = getattr(user, "id", None)
    if type(raw_id) not in (int, str) or not raw_id:
        return None
    user_id = str(raw_id)
    context = resolve_query_context(user=user, studio=g.get("studio_corrente"))
    owner_tenant = getattr(user, "tenant_slug", "")
    if (context.source != "flask" or context.user is not user or not context.multi_tenant
            or not context.tenant_context_available or context.user_id != user_id
            or (owner_tenant and owner_tenant != context.tenant_id)
            or not context.has_permission("ai.usa")
            or not context.has_permission("fascicoli.leggi")):
        return None

    tenant = context.tenant_id
    if not grant.permits(session_tenant=tenant, session_user=user_id, now=datetime.now(timezone.utc)):
        return None
    return tenant, user_id
