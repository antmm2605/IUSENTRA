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
base = Path('/data/backup')
paths = {
    'termini-sql-20261012': ['deploy-report.jsonl', 'adozione'],
    'fascicoli-clienti-index-20261014': [],
    'reading-runtime-20261020': [],
    'operational-query-index-20261016': [],
    'fascicoli-list-query-20261016': ['deploy-report.jsonl'],
    'pannelli-pronti': [],
    'receipt-query-index-20261017': [],
    'template-catalog-20261017': [],
    'incassi-sql-20261020': [],
    'tracking-proposals-sql-20261017': [],
}
def summarize(label, path, expect, parent=None):
    if parent is False:
        print(label, 'parent-not-traversable')
        return False
    try:
        p = path.lstat()
    except FileNotFoundError:
        print(label, 'missing')
        return False
    except PermissionError:
        print(label, 'not-traversable')
        return False
    kind = 'directory' if stat.S_ISDIR(p.st_mode) else 'file' if stat.S_ISREG(p.st_mode) else 'unexpected'
    print(label, kind, 'uid', p.st_uid, 'gid', p.st_gid, 'mode', oct(stat.S_IMODE(p.st_mode)),
          'links', p.st_nlink if kind == 'file' else '-', 'matches', kind == expect,
          'write', os.access(path, os.W_OK) if kind != 'unexpected' else False,
          'traverse', kind == 'directory' and os.access(path, os.X_OK))
    return kind == 'directory' and kind == expect and os.access(path, os.X_OK)
assert not Path('/data').is_symlink()
base_traversable = summarize('backup', base, 'directory')
for name, children in paths.items():
    traversable = summarize(name, base/name, 'directory', base_traversable)
    for child in children:
        summarize(f'{name}/{child}', base/name/child, 'file' if child.endswith('.jsonl') else 'directory', traversable)
print('LEX_EXACT_DEPLOY_ARTIFACT_METADATA_ONLY_DONE')
PY
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
