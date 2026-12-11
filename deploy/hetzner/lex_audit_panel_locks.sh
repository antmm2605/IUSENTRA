#!/usr/bin/env bash
set -euo pipefail
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
docker exec -i --user 0:0 "$app" python - <<'PY'
import os
import json
import re
import stat
from pathlib import Path
base = Path('/data')
if base.resolve(strict=True) != base:
    raise SystemExit('unexpected-data-root')
studios = ['collaudo-replica', 'antonella-mammola', 'studio-legale-giuseppe-montagnese']
registry = base/'tenants.json'
info = registry.lstat()
if registry.resolve(strict=True) != registry or not stat.S_ISREG(info.st_mode) or info.st_size > 4_000_000:
    raise SystemExit('unexpected-tenant-registry')
with registry.open('r', encoding='utf-8') as f:
    rows = json.load(f)
if not isinstance(rows, dict) or not 1 <= len(rows) <= 64:
    raise SystemExit('unexpected-tenant-registry-shape')
selected = {slug for slug,row in rows.items() if row.get('stato') != 'SOSPESO'}
if selected != set(studios):
    raise SystemExit('unexpected-release-studio-set')
storage = {}
for studio in studios:
    row = rows[studio]
    key = row.get('storage_key') or (row.get('db_config') or {}).get('directory_dati') or studio
    if not isinstance(key, str):
        raise SystemExit('unexpected-storage-key')
    path = base/'tenants'/key if re.fullmatch(r'[A-Za-z0-9_-]{1,120}',key) else Path(key)
    if path.parent != base/'tenants' or path.resolve(strict=True) != path or not path.is_dir() or path in storage.values():
        raise SystemExit('unexpected-storage-root')
    storage[studio] = path
del rows
os.setgroups([])
os.setgid(101)
os.setuid(100)
assert (os.geteuid(), os.getegid()) == (100, 101)
paths = [('core', 'studio.db'), ('letture', 'intelligence/registro_letture.db'),
         ('pec', 'email/pec_audit.sqlite')]
def meta(p, label):
    try:
        s = p.lstat()
    except FileNotFoundError:
        print(label, 'missing')
        return False
    except PermissionError:
        print(label, 'not-traversable')
        return False
    if stat.S_ISLNK(s.st_mode) or p.resolve(strict=True) != p:
        print(label, 'unexpected-link')
        return False
    d, f = stat.S_ISDIR(s.st_mode), stat.S_ISREG(s.st_mode)
    print(label, 'dir' if d else 'file' if f else 'unexpected', 'uid', s.st_uid, 'gid', s.st_gid,
          'mode', oct(stat.S_IMODE(s.st_mode)), 'links', s.st_nlink if f else '-', 'bytes', s.st_size if f else '-',
          'writable', (d or f) and os.access(p, os.W_OK), 'traversable', d and os.access(p, os.X_OK))
    return f or (d and os.access(p, os.X_OK))
for i, studio in enumerate(studios, 1):
    for kind, fragment in paths:
        db = storage[studio]/fragment
        label = f'studio-{i}/{kind}'
        if meta(db.parent, label+'/parent') and meta(db, label+'/db'):
            meta(db.with_name(db.name+'.pannelli-pronti.lock'), label+'/lock')
    for folder in ('pannelli-pronti', 'receipt-query-index-20261017'):
        collection = base/'backup'/folder
        if meta(collection, folder):
            study = collection/studio
            if meta(study, f'{folder}/studio-{i}') and folder.startswith('receipt'):
                for suffix in ('letture','pec'):
                    meta(study/suffix, f'{folder}/studio-{i}/{suffix}')
print('LEX_PANEL_AUTHORITATIVE_STORAGE_METADATA_ONLY_DONE', flush=True)
PY
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
