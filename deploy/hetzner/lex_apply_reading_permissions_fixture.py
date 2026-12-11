#!/usr/bin/env python3
"""Exercise the same fd-scoped transaction, including forced rollback."""
import os
from pathlib import Path
import sqlite3
import stat
import tempfile

shell = Path(__file__).with_name("lex_apply_reading_permissions.sh").read_text()
script = shell.split("<<'PY_APP'\n", 1)[1].split("\nPY_APP", 1)[0]
scope = {"__name__": "fixture"}
exec(script, scope)
with tempfile.TemporaryDirectory() as name:
    root = Path(name)
    root.chmod(0o755)
    tenant = root / "tenants" / "fixture"
    email = tenant / "email"
    email.mkdir(parents=True)
    email.chmod(0o777) # Synthetic control: ready and must not be changed.
    unrelated_pec = email / "pec_audit.sqlite"
    unrelated_pec.touch()
    unrelated_pec.chmod(0o666)
    parent = tenant / "intelligence"
    parent.mkdir(parents=True, mode=0o755)
    database = parent / "registro_letture.db"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE fixture (id INTEGER PRIMARY KEY)")
    c.close()
    database.chmod(0o640)
    sibling = parent / "unrelated"
    sibling.write_text("unchanged")
    rows = {"fixture":{"stato":"ATTIVO"}}
    chosen, checks = scope["plan"](root, rows)
    file_data = database.read_bytes()
    signature = {p: (p.stat().st_ino,p.stat().st_uid,p.stat().st_gid,stat.S_IMODE(p.stat().st_mode))
                 for p in (parent, database, sibling)}
    try:
        scope["apply"](root, chosen, root / "rollback-fail.json", lambda: False)
    except ValueError as exc:
        assert str(exc) == "post-check-failed"
    else:
        raise AssertionError("forced failure did not roll back")
    assert all(value == (p.stat().st_ino,p.stat().st_uid,p.stat().st_gid,stat.S_IMODE(p.stat().st_mode))
               for p,value in signature.items())
    assert scope["apply"](root, chosen, root / "rollback-ok.json", lambda: scope["as_app_report"](root,checks,database)) == 2
    assert [(p.stat().st_uid,p.stat().st_gid) for p in (parent,database)] == [(100,101),(100,101)]
    assert database.read_bytes() == file_data
    assert sibling.read_text() == "unchanged" and sibling.stat().st_uid == signature[sibling][1]
print("LEX_READING_EXACT_TWO_SYNTHETIC_SUCCESS_AND_ROLLBACK_OK")
