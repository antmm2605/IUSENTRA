"""Bootstrap della ricerca: stessa autorizzazione e lettura delle statistiche."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import g, jsonify, make_response


def risposta_bootstrap_ricerca():
    """Nessun archivio aperto prima del permesso di configurazione dello studio."""
    user = g.get("utente_corrente")
    if user is None or not user.ha_permesso("admin.configura"):
        return jsonify({"ok": False, "error": "Permesso di configurazione dello studio richiesto."}), 403
    from web.blueprints.global_search import api_stats

    response = make_response(api_stats())
    payload = response.get_json()
    if response.status_code == 200 and isinstance(payload, dict) and payload.get("ok"):
        payload.update(
            source="repository_reali",
            generated_at=datetime.now(timezone.utc).isoformat(),
            actions={"search": "/api/global-search", "stats": "/api/global-search/stats",
                     "reindex": "/api/global-search/reindex"},
        )
        return jsonify(payload)
    return response
