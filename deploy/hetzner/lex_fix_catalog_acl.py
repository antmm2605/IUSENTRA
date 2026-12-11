"""Exact named-user read ACL on the root-owned Normattiva catalogue files."""
import errno, os, sqlite3, stat, struct, sys, tempfile
from pathlib import Path
FILE="normattiva.sqlite"
NAMES=(FILE,FILE+"-wal",FILE+"-shm")
ACL="system.posix_acl_access"
USER,GROUP=100,101
DIR=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
OPEN=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
U=0xffffffff
EXACT=struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,uid) for tag,perm,uid in
    ((1,6,U),(2,4,USER),(4,0,U),(16,4,U),(32,0,U)))

def proof(root,d):
    child=os.fork()
    if child==0:
        try:
            os.setgroups([])
            os.setgid(GROUP)
            os.setuid(USER)
            for name in NAMES:
                if not os.access(name,os.R_OK,dir_fd=d) or os.access(name,os.W_OK,dir_fd=d):
                    os._exit(1)
            with sqlite3.connect((root/FILE).as_uri()+"?mode=ro",uri=True,timeout=2) as conn:
                if conn.execute("SELECT 1 FROM sqlite_schema WHERE name='normative_documents'").fetchone()!=(1,):
                    os._exit(1)
            os._exit(0)
        except BaseException:
            os._exit(1)
    return os.waitpid(child,0)[1]==0

def identity(s):
    return s.st_dev,s.st_ino,s.st_nlink,s.st_uid,s.st_gid

def repair(root,inject=False):
    if root.resolve(strict=True)!=root:
        raise ValueError("unexpected-catalogue-directory")
    d=os.open(root,DIR)
    opened=[]
    changed=[]
    try:
        if root == Path("/data/normativa"):
            if Path(os.environ.get("PCT_NORMATTIVA_DB") or str(root/FILE))!=root/FILE:
                raise ValueError("catalogue-config-changed")
        for name in NAMES:
            fd=os.open(name,OPEN,dir_fd=d)
            s=os.fstat(fd)
            opened.append((name,fd,s))
            if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1
                    or (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))!=(0,0,0o600)):
                raise ValueError("catalogue-metadata-changed")
            try:
                os.getxattr(fd,ACL)
            except OSError as e:
                if e.errno != errno.ENODATA:
                    raise
            else:
                raise ValueError("existing-acl-not-modified")
        for name,fd,s in opened:
            cur=os.stat(name,dir_fd=d,follow_symlinks=False)
            if identity(s)!=identity(cur) or stat.S_IMODE(cur.st_mode)!=0o600:
                raise ValueError("catalogue-entry-raced")
            print("JOURNAL_BEFORE",name,*identity(s),flush=True)
            os.setxattr(fd,ACL,EXACT,os.XATTR_CREATE)
            changed.append(fd)
            if identity(s)!=identity(os.fstat(fd)) or os.getxattr(fd,ACL)!=EXACT or inject:
                raise ValueError("catalogue-acl-verification-failed")
        if not proof(root,d):
            raise ValueError("catalogue-mode-ro-test-failed")
        for name,fd,s in opened:
            if identity(s)!=identity(os.stat(name,dir_fd=d,follow_symlinks=False)):
                raise ValueError("catalogue-name-replaced")
            os.fsync(fd)
        print("LEX_CATALOG_ACL_EXACT_READ_ONLY_SQL_VERIFIED",flush=True)
    except BaseException:
        for fd in reversed(changed):
            if os.getxattr(fd,ACL)==EXACT:
                os.removexattr(fd,ACL)
                os.fchmod(fd,0o600)
                os.fsync(fd)
        if changed:
            print("JOURNAL_ROLLED_BACK",flush=True)
        raise
    finally:
        for _,fd,_ in opened: os.close(fd)
        os.close(d)

def fixture():
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        root.chmod(0o755)
        with sqlite3.connect(root/FILE) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE normative_documents (id int)")
            conn.commit()
            for n in NAMES: (root/n).chmod(0o600)
            try:
                repair(root,inject=True)
            except ValueError:
                assert all(stat.S_IMODE((root/n).stat().st_mode)==0o600 for n in NAMES)
            else: raise AssertionError("rollback-not-tested")
            repair(root)
        print("LEX_CATALOG_READ_ONLY_FIXTURE_PASSED")

try:
    if sys.argv[1:]==["--fixture"]: fixture()
    elif sys.argv[1:]==[]:
        assert os.geteuid()==0
        repair(Path("/data/normativa"))
    else: raise ValueError("bad-mode")
except Exception as e:
    print("LEX_CATALOG_ACL_REPAIR_REFUSED",type(e).__name__,flush=True)
    raise SystemExit(1) from None
