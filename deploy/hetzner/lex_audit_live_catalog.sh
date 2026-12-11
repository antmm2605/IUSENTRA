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
import sqlite3
import time
from urllib.parse import quote

def sqlite_identity(path,label):
    path = path.resolve(strict=True)
    if not path.is_relative_to(Path("/data")) or not path.is_file():
        raise ValueError("unexpected-public-catalog-path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        head = os.read(fd, 100)
    finally:
        os.close(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or head[:16] != b"SQLite format 3\x00":
        raise ValueError("invalid-database-header")
    print("LEX_SQLITE_MAIN_HEADER", label, "version_write_read",head[18],head[19],
          "mtime",int(info.st_mtime),"ctime",int(info.st_ctime))
    sidecars=[path.with_name(path.name+ext) for ext in ("-wal","-shm","-journal")]
    if not any(os.access(p,os.W_OK) for p in (path.parent,path,*sidecars)):
        try:
            with __import__("contextlib").closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as conn:
                conn.execute("PRAGMA cache_size=-32768")
                conn.execute("SELECT id FROM normative_documents LIMIT 1").fetchone()
            print("LEX_SQLITE_EXACT_READ",label,"ok")
        except sqlite3.Error as exc:
            print("LEX_SQLITE_EXACT_READ",label,getattr(exc,"sqlite_errorname","SQLITE_ERROR"))
    else:
        print("LEX_SQLITE_EXACT_READ",label,"unexpected-write-access-not-probed")
    if label!="biblioteca":
        return
    matches={key:0 for key in ("same-directory","backup-root","normativa-backups")}
    uncertain={key:False for key in matches}
    target=tuple(path.name+ext for ext in ("-wal","-shm"))
    deadline=time.monotonic()+8
    for cat,directory,maxdepth,allowbase in [
        ("same-directory",path.parent,0,False),
        ("backup-root",Path("/opt/iusentra/backups"),4,True),
        ("normativa-backups",Path("/data/normativa/backups"),2,True)]:
        queue=[(directory,0)]; examined=0
        while queue:
            if time.monotonic()>deadline or examined>2500:
                uncertain[cat]=True
                break
            current,depth=queue.pop()
            try:
                if current.is_symlink(): continue
                with os.scandir(current) as walk:
                    for entry in walk:
                        examined+=1
                        if time.monotonic()>deadline or examined>2500:
                            uncertain[cat]=True
                            break
                        if entry.is_file(follow_symlinks=False) and any(
                            (allowbase and entry.name==stem) or entry.name.startswith(stem+".") or entry.name.startswith(stem+"-")
                            for stem in target):
                            matches[cat]+=1
                        elif depth<maxdepth and entry.is_dir(follow_symlinks=False):
                            queue.append((Path(entry.path),depth+1))
            except FileNotFoundError:
                if depth!=0: uncertain[cat]=True
            except PermissionError:
                uncertain[cat]=True
        print("LEX_SQLITE_SIDECAR_SEARCH",cat,"matches",matches[cat],"coverage_partial",uncertain[cat])
for label,db in (("normattiva",general),("biblioteca",library_path(general))):
    sqlite_identity(db,label)
print('LEX_PUBLIC_CATALOG_SIDECAR_TRACE_COMPLETE_NO_WRITES',flush=True)
PY
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
