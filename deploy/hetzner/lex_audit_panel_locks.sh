#!/usr/bin/env bash
set -euo pipefail
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
docker exec -i --user 100:101 "$app" python - <<'PY'
import os
import stat
from pathlib import Path
assert (os.geteuid(), os.getegid()) == (100, 101)
base = Path('/data')
if base.resolve(strict=True) != base:
    raise SystemExit('unexpected-data-root')
studios = ['collaudo-replica', 'antonella-mammola', 'studio-legale-giuseppe-montagnese']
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
        db = base/'tenants'/studio/fragment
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
print('LEX_PANEL_AND_RECEIPT_EXACT_METADATA_ONLY_DONE', flush=True)
PY
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
