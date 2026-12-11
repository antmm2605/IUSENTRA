"""Exact, verified legacy lock-file ownership repair; never truncate or write."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

STUDIOS = ['collaudo-replica', 'antonella-mammola', 'studio-legale-giuseppe-montagnese']
FRAGMENTS = ("studio.db", "intelligence/registro_letture.db", "email/pec_audit.sqlite")
WEB = (100, 101)
D = os.O_DIRECTORY | os.O_NOFOLLOW
F = os.O_NOFOLLOW | os.O_NONBLOCK

def paths(root):
    registry = root / "tenants.json"
    if root.resolve(strict=True) != root or registry.resolve(strict=True) != registry:
        raise ValueError("unexpected-data-root")
    with registry.open("r", encoding="utf-8") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4_000_000:
            raise ValueError("unexpected-registry")
        rows = json.load(f)
    if not isinstance(rows, dict) or not 1 <= len(rows) <= 64:
        raise ValueError("unexpected-registry-shape")
    if {s for s,v in rows.items() if v.get("stato") != "SOSPESO"} != set(STUDIOS):
        raise ValueError("unexpected-studio-set")
    bases = []
    for studio in STUDIOS:
        row = rows[studio]
        key = row.get("storage_key") or (row.get("db_config") or {}).get("directory_dati") or studio
        if not isinstance(key, str):
            raise ValueError("unexpected-key")
        b = root / "tenants" / key if re.fullmatch(r"[A-Za-z0-9_-]{1,120}",key) else Path(key)
        if b.parent != root/"tenants" or b.resolve(strict=True) != b or not b.is_dir() or b in bases:
            raise ValueError("unexpected-tenant-root")
        bases.append(b)
    return [b/f for b in bases for f in FRAGMENTS]

def stable(s):
    return s.st_dev,s.st_ino,s.st_mode,s.st_nlink,s.st_size,s.st_mtime_ns

def can_open(d, name, expected):
    child = os.fork()
    if child == 0:
        try:
            os.setgroups([])
            os.setgid(WEB[1])
            os.setuid(WEB[0])
            fd = os.open(name, F|os.O_APPEND|os.O_WRONLY, dir_fd=d)
            succeeded = stable(os.fstat(fd)) == expected
            os.close(fd)
            os._exit(0 if succeeded else 1)
        except BaseException:
            os._exit(1)
    return os.waitpid(child,0)[1] == 0

def repair(dbpaths, *, inject=False):
    if len(dbpaths) != 9 or len(set(dbpaths)) != 9:
        raise ValueError("unexpected-target-count")
    handles, changed = [], []
    try:
        for db in dbpaths:
            if db.parent.resolve(strict=True) != db.parent:
                raise ValueError("parent-link")
            d = os.open(db.parent,D)
            handles.append(d)
            p = os.fstat(d)
            dbs = os.stat(db.name,dir_fd=d,follow_symlinks=False)
            if ((p.st_uid,p.st_gid)!=WEB or p.st_mode & 0o300 != 0o300
                    or not stat.S_ISREG(dbs.st_mode) or (dbs.st_uid,dbs.st_gid)!=WEB):
                raise ValueError("unexpected-database-or-parent")
            name = db.name+".pannelli-pronti.lock"
            fd = os.open(name,F|os.O_RDONLY,dir_fd=d)
            handles.append(fd)
            old = os.fstat(fd)
            if (not stat.S_ISREG(old.st_mode) or old.st_size!=0 or old.st_nlink!=1
                    or (old.st_uid,old.st_gid,stat.S_IMODE(old.st_mode))!=(0,0,0o644)):
                raise ValueError("unexpected-lock-metadata")
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if can_open(d,name,stable(old)):
                raise ValueError("already-writable")
            changed.append((d,name,fd,old,False))
        for idx,(d,name,fd,old,_) in enumerate(changed):
            if stable(os.stat(name,dir_fd=d,follow_symlinks=False)) != stable(old):
                raise ValueError("lock-raced")
            print("JOURNAL_BEFORE",idx,str(dbpaths[idx])+".pannelli-pronti.lock",
                  old.st_dev,old.st_ino,old.st_uid,old.st_gid,flush=True)
            os.fchown(fd,*WEB)
            changed[idx] = (d,name,fd,old,True)
            new = os.fstat(fd)
            if (stable(new)!=stable(old) or (new.st_uid,new.st_gid)!=WEB or not can_open(d,name,stable(old))
                    or (inject and idx==2)):
                raise ValueError("post-check-failed")
            os.fsync(fd)
        print("LEX_PANEL_LOCK_OWNER_EXACT_NINE_VERIFIED_NO_CONTENT_CHANGE", flush=True)
    except BaseException:
        for d,name,fd,old,applied in reversed(changed):
            if applied:
                os.fchown(fd,old.st_uid,old.st_gid)
                os.fsync(fd)
        if any(c[4] for c in changed):
            print("JOURNAL_ROLLED_BACK",flush=True)
        raise
    finally:
        for fd in reversed(handles):
            os.close(fd)

def fixture():
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        root.chmod(0o755)
        targets=[]
        for i in range(9):
            directory = root / str(i)
            directory.mkdir(mode=0o700)
            os.chown(directory,*WEB)
            db=directory/"studio.db"
            db.write_bytes(b"fixture database")
            os.chown(db,*WEB)
            target=db.with_name(db.name+".pannelli-pronti.lock")
            target.touch(mode=0o644)
            targets.append(db)
        try:
            repair(targets,inject=True)
        except ValueError:
            assert all(p.with_name(p.name+".pannelli-pronti.lock").stat().st_uid==0 for p in targets)
        else:
            raise AssertionError("rollback-not-exercised")
        repair(targets)
        assert all(p.read_bytes()==b"fixture database" for p in targets)
    print("LEX_PANEL_LOCK_FIXTURE_PASSED")

try:
    if sys.argv[1:] == ["--fixture"]:
        fixture()
    elif sys.argv[1:] == []:
        assert os.geteuid()==0
        repair(paths(Path("/data")))
    else:
        raise ValueError("unknown-mode")
except Exception as e:
    print("LEX_PANEL_LOCK_REPAIR_REFUSED",type(e).__name__,flush=True)
    raise SystemExit(1) from None
