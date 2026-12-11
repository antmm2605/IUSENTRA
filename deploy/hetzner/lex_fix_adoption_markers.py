"""Exact, verified legacy lock-file ownership repair; never truncate or write."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

STUDIOS = ['collaudo-replica', 'antonella-mammola', 'studio-legale-giuseppe-montagnese']
MARKER = "contabilita/prima_nota.json.sql-transition"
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
    return [b/MARKER for b in bases]

def stable(s):
    return s.st_dev,s.st_ino,s.st_mode,s.st_nlink,s.st_size,s.st_mtime_ns


def proof(d,name,identity):
    child=os.fork()
    if child==0:
        try:
            os.setgroups([])
            os.setgid(WEB[1])
            os.setuid(WEB[0])
            fd=os.open(name,F|os.O_RDONLY,dir_fd=d)
            ok=stable(os.fstat(fd))==identity
            os.close(fd)
            os._exit(0 if ok else 1)
        except BaseException:
            os._exit(1)
    return os.waitpid(child,0)[1]==0

def digest(fd):
    return hashlib.sha256(os.pread(fd,1024,0)).digest()

def repair(markers,*,inject=False):
    if len(markers)!=3 or len(set(markers))!=3:
        raise ValueError("unexpected-markers")
    handles=[]
    changed=[]
    try:
        plan=[]
        for i,path in enumerate(markers):
            if path.parent.resolve(strict=True)!=path.parent:
                raise ValueError("unexpected-parent")
            d=os.open(path.parent,D)
            handles.append(d)
            p=os.fstat(d)
            if (p.st_uid,p.st_gid,stat.S_IMODE(p.st_mode))!=(0,0,0o755):
                raise ValueError("changed-parent")
            fd=os.open(path.name,F|os.O_RDONLY,dir_fd=d)
            handles.append(fd)
            s=os.fstat(fd)
            expected= (0,0) if i<2 else WEB
            if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or not 1<=s.st_size<=1024
                    or (s.st_uid,s.st_gid)!=expected or stat.S_IMODE(s.st_mode)!=0o600):
                raise ValueError("changed-marker")
            if proof(d,path.name,stable(s)) != (i==2):
                raise ValueError("readability-out-of-scope")
            if i<2:
                plan.append((i,d,path.name,fd,s,digest(fd)))
        for i,d,name,fd,s,sha in plan:
            if stable(os.stat(name,dir_fd=d,follow_symlinks=False)) != stable(s) or digest(fd) != sha:
                raise ValueError("marker-raced")
            print("JOURNAL_BEFORE",str(markers[i]),s.st_dev,s.st_ino,s.st_uid,s.st_gid,flush=True)
            os.fchown(fd,*WEB)
            changed.append((fd,s))
            now=os.fstat(fd)
            if ((now.st_uid,now.st_gid)!=WEB or stable(now)!=stable(s) or digest(fd)!=sha
                    or not proof(d,name,stable(s)) or (inject and i==0)):
                raise ValueError("marker-postcheck")
            os.fsync(fd)
        print("LEX_PRIMA_NOTA_MARKERS_EXACT_TWO_READABLE_UNCHANGED",flush=True)
    except BaseException:
        for fd,s in reversed(changed):
            os.fchown(fd,s.st_uid,s.st_gid)
            os.fsync(fd)
        if changed:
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
        for i in range(3):
            directory=root/str(i)
            directory.mkdir(mode=0o755)
            marker=directory/"prima_nota.json.sql-transition"
            marker.write_bytes(b"fixture provenance")
            marker.chmod(0o600)
            if i==2:
                os.chown(marker,*WEB)
            targets.append(marker)
        try:
            repair(targets,inject=True)
        except ValueError:
            assert all(p.stat().st_uid==0 for p in targets[:2])
        else:
            raise AssertionError("rollback-not-tested")
        repair(targets)
        assert all(p.read_bytes()==b"fixture provenance" for p in targets)
    print("LEX_PRIMA_NOTA_FIXTURE_PASSED")

try:
    if sys.argv[1:] == ["--fixture"]:
        fixture()
    elif sys.argv[1:] == []:
        assert os.geteuid()==0
        repair(paths(Path("/data")))
    else:
        raise ValueError("bad-mode")
except Exception as e:
    print("LEX_PRIMA_NOTA_REPAIR_REFUSED",type(e).__name__,flush=True)
    raise SystemExit(1) from None
