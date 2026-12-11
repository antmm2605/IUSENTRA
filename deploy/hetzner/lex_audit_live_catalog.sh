#!/usr/bin/env bash
set -euo pipefail
version=2100ef3bff8393406fb67fe429301a804c4467de
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
[[ "$(docker inspect -f '{{.Config.Image}}' "$app")" == "iusentra-app:$version" ]]
[[ "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "iusentra-app:$version")" == "$version" ]]
[[ "$(docker inspect -f '{{.Config.User}}' "$app")" == "100:101" ]]
docker exec -i "$app" python - <<'PY'
import os
import stat
from pathlib import Path
assert (os.geteuid(), os.getegid()) == (100,101)
from lex.retrieval.normativa_catalog import library_path
general=Path(os.environ.get("PCT_NORMATTIVA_DB") or "/data/normativa/normattiva.sqlite")
def check(path,label,require_file=False):
    try:
        s=path.lstat()
        if path.resolve(strict=True)!=path or not path.is_relative_to(Path("/data")):
            print(label,'outside-canonical-or-link')
            return
        d,f=stat.S_ISDIR(s.st_mode),stat.S_ISREG(s.st_mode)
        opened=False
        if f and require_file:
            try:
                fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
                opened=(os.fstat(fd).st_ino==s.st_ino)
                os.close(fd)
            except PermissionError:
                pass
        print(label,'dir' if d else 'file' if f else 'unexpected','uid',s.st_uid,'gid',s.st_gid,
              'mode',oct(stat.S_IMODE(s.st_mode)),'nlink',s.st_nlink if f else '-',
              'readable',os.access(path,os.R_OK),'write',os.access(path,os.W_OK),
              'traverse',d and os.access(path,os.X_OK),'open',opened)
    except FileNotFoundError:
        print(label,'absent')
    except PermissionError:
        print(label,'not-traversable')
for label,db in (("normattiva",general),("biblioteca",library_path(general))):
    if not db.is_absolute() or not db.is_relative_to(Path("/data")):
        print(label,'unexpected-config-path')
        continue
    print(label,'canonical-default',db in (Path("/data/normativa/normattiva.sqlite"),Path("/data/normativa/codici_leggi.sqlite")))
    check(db.parent,label+"/parent")
    for ending in ("","-wal","-shm"):
        check(db.with_name(db.name+ending),label+(ending or "/db"),True)
print('LEX_DEPLOYED_ROOTLESS_AND_CATALOG_METADATA_ONLY_DONE',flush=True)
PY
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
