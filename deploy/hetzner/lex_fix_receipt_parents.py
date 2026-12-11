"""Only two empty receipt-backup parents, exact ownership repair, never delete."""
import os
from pathlib import Path
import stat
import sys
import tempfile

PARTS=("backup","receipt-query-index-20261017")
NAMES=("antonella-mammola","studio-legale-giuseppe-montagnese")
WEB=(100,101)
D=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
MARK="LEX_RECEIPT_EMPTY_PARENTS_EXACT_TWO_VERIFIED"

def child_access(parent, names):
    f=os.fork()
    if not f:
        try:
            os.setgroups([])
            os.setgid(WEB[1])
            os.setuid(WEB[0])
            ok=all(os.access(n,os.W_OK|os.X_OK,dir_fd=parent,follow_symlinks=False) for n in names)
            os._exit(0 if ok else 1)
        except BaseException:
            os._exit(1)
    return os.waitpid(f,0)[1] == 0

def stable(s):
    return s.st_dev,s.st_ino,s.st_mode,s.st_nlink,s.st_size,s.st_mtime_ns

def repair(root, *, inject=False):
    stack=[]
    changed=[]
    try:
        stack.append(os.open(root,D))
        for part in PARTS:
            stack.append(os.open(part,D,dir_fd=stack[-1]))
        parent=stack[-1]
        plan=[]
        for n in NAMES:
            d=os.open(n,D,dir_fd=parent)
            stack.append(d)
            s=os.fstat(d)
            if (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode)) != (0,0,0o755) or os.listdir(d):
                raise ValueError("not-an-empty-audited-root-directory")
            if child_access(parent,[n]):
                raise ValueError("already-writable")
            plan.append((n,d,s))
        for i,(n,d,s) in enumerate(plan):
            if stable(os.stat(n,dir_fd=parent,follow_symlinks=False)) != stable(s) or os.listdir(d):
                raise ValueError("directory-changed")
            print("JOURNAL_BEFORE",n,s.st_dev,s.st_ino,s.st_uid,s.st_gid,flush=True)
            os.fchown(d,*WEB)
            changed.append((d,s))
            now=os.fstat(d)
            if ((now.st_uid,now.st_gid)!=WEB or stable(now)!=stable(s) or os.listdir(d)
                    or not child_access(parent,[n]) or (inject and i==0)):
                raise ValueError("owner-post-check-failed")
            os.fsync(d)
        print(MARK,flush=True)
    except BaseException:
        for fd,s in reversed(changed):
            os.fchown(fd,s.st_uid,s.st_gid)
            os.fsync(fd)
        if changed:
            print("JOURNAL_ROLLED_BACK",flush=True)
        raise
    finally:
        for d in reversed(stack):
            os.close(d)

def fixture():
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        root.chmod(0o755)
        parent=root.joinpath(*PARTS)
        parent.mkdir(parents=True,mode=0o755)
        sibling=parent/"untouched"
        sibling.mkdir(mode=0o755)
        (sibling/"sample.txt").write_text("fictional",encoding="utf-8")
        for name in NAMES:
            (parent/name).mkdir(mode=0o755)
        try:
            repair(root,inject=True)
        except ValueError:
            assert all((parent/n).stat().st_uid==0 for n in NAMES)
        else:
            raise AssertionError("rollback-not-tested")
        repair(root)
        assert sibling.stat().st_uid==0 and (sibling/"sample.txt").read_text()=="fictional"
    print("LEX_RECEIPT_FIXTURE_PASSED")

try:
    if sys.argv[1:] == ["--fixture"]:
        fixture()
    elif sys.argv[1:] == []:
        assert os.geteuid()==0
        repair(Path("/data"))
    else:
        raise ValueError("bad-mode")
except Exception as e:
    print("LEX_RECEIPT_EXACT_REPAIR_REFUSED",type(e).__name__,flush=True)
    raise SystemExit(1) from None
