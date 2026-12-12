"""Runs as the actual app UID. Output is a pipe consumed locally by the host."""
import json, os, sqlite3
from pathlib import Path
from pct.auth import RuoloUtente, Utente

def metadata():
    assert (os.geteuid(), os.getegid()) == (100, 101)
    root = Path(os.environ.get("PCT_DATA_ROOT") or "/data").resolve(strict=True)
    tenants = Path(os.environ.get("PCT_TENANTS_REGISTRY") or root / "tenants.json")
    index = (tenants.parent / "tenant_user_directory.json").resolve(strict=True)
    assert index.is_relative_to(root)
    actor = resolve_participant(root=root, index=index, username="admin")
    snapshot = json.loads(index.read_text(encoding="utf-8"))
    row = snapshot["users"]["admin"]
    key = _identity(row.get("tenant_storage_key") or actor.tenant_slug)
    db = _bound_path(root, root / "tenants" / key / "studio.db")
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1) as conn:
        rows = conn.execute("SELECT ruolo,permessi_extra,permessi_negati FROM utenti "
                            "WHERE id=? AND tenant_slug=? AND attivo=1 LIMIT 2",
                            (actor.native_id, actor.tenant_slug)).fetchall()
    assert len(rows) == 1 and rows[0][0] == row["ruolo"]
    role, extra, denied = rows[0]
    extra, denied = json.loads(extra or "[]"), json.loads(denied or "[]")
    assert type(extra) is list and type(denied) is list
    user = Utente(ruolo=RuoloUtente(role), permessi_extra=extra, permessi_negati=denied)
    assert user.ha_permesso("ai.usa") and user.ha_permesso("fascicoli.leggi")
    return actor.tenant_slug, actor.native_id

if __name__ == "__main__":
    try:
        values = metadata()
    except Exception:
        raise SystemExit("LEX_NATIVE_ACTOR_PERMISSION_METADATA_NOT_VERIFIED") from None
    print(json.dumps(values), flush=True)
