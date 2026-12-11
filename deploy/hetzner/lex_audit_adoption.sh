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
ITEMS = (
    ('prima-nota','contabilita/prima_nota.json.sql-transition'),
    ('agenda','agenda/appuntamenti.json.sql-owner'),
    ('scadenziario','scadenziario/scadenze.json.sql-owner'),
    ('template-source','template_atti/templates.json'),
)
for i,studio in enumerate(studios,1):
    for category,fragment in ITEMS:
        path=storage[studio]/fragment
        label=f'studio-{i}/{category}'
        try:
            p=path.parent.lstat()
            if not stat.S_ISDIR(p.st_mode) or path.parent.resolve(strict=True)!=path.parent:
                print(label,'unexpected-parent')
                continue
            print(label+'/parent','uid',p.st_uid,'gid',p.st_gid,'mode',oct(stat.S_IMODE(p.st_mode)),
                  'traverse',os.access(path.parent,os.X_OK))
            f=path.lstat()
            if not stat.S_ISREG(f.st_mode) or f.st_nlink!=1:
                print(label,'unexpected-file')
                continue
            try:
                fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
                live=os.fstat(fd)
                os.close(fd)
                opened=(live.st_dev,live.st_ino)==(f.st_dev,f.st_ino)
            except PermissionError:
                opened=False
            print(label,'uid',f.st_uid,'gid',f.st_gid,'mode',oct(stat.S_IMODE(f.st_mode)),
                  'links',f.st_nlink,'size',f.st_size,'read-open',opened)
        except FileNotFoundError:
            print(label,'missing')
        except PermissionError:
            print(label,'not-traversable')
print('LEX_EXACT_ADOPTION_READABILITY_METADATA_ONLY_DONE',flush=True)
PY
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
