"""Bounded restoration of public read access for the current Normattiva companion inodes.

This is containment only. Recreated sidecars are not covered by this access ACL.
"""
from __future__ import annotations
from contextlib import contextmanager, ExitStack, closing
import errno
import os
from pathlib import Path
import sqlite3
import struct
import stat

SIDES = (('normattiva.sqlite-wal', 386716),('normattiva.sqlite-shm',396270))
ACL='system.posix_acl_access'
UINT=2**32-1


def current_acl(fd):
    try: return os.getxattr(fd,ACL)
    except OSError as e:
        if e.errno==errno.ENODATA: return None
        raise


def plan(fd, reader_uid):
    file=os.fstat(fd)
    mode=stat.S_IMODE(file.st_mode)
    if mode!=0o640 or not stat.S_ISREG(file.st_mode) or file.st_nlink!=1:
        raise ValueError('unexpected public companion file')
    if current_acl(fd) is not None:
        raise ValueError('preexisting ACL: review rather than widening')
    original=(mode>>6&7,mode>>3&7,mode&7)
    if original!=(6,4,0): raise ValueError('unexpected mode')
    return struct.pack('<I',2)+b''.join(struct.pack('<HHI',*v) for v in
        ((1,original[0],UINT),(2,4,reader_uid),(4,original[1],UINT),(16,4,UINT),(32,original[2],UINT)))


def anchor(s): return s.st_dev,s.st_ino,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns


@contextmanager
def restore_companions(folder: Path, pairs, *, owner, reader):
    if folder.resolve(strict=True)!=folder:
        raise ValueError('catalogue directory not canonical')
    with ExitStack() as stack:
        directory=os.open(folder,os.O_DIRECTORY|os.O_NOFOLLOW)
        stack.callback(os.close,directory)
        opened=[]; granted=[]
        for name,inode in pairs:
            if name not in {x[0] for x in SIDES} or not inode:
                raise ValueError('unapproved companion')
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
            stack.callback(os.close,fd)
            s=os.fstat(fd)
            if (s.st_ino,s.st_uid,s.st_gid)!=(inode,*owner):
                raise ValueError('companion rotated or owner differs')
            opened.append((name,fd,anchor(s),plan(fd,reader)))
        try:
            for name,fd,original,new in opened:
                if anchor(os.stat(name,dir_fd=directory,follow_symlinks=False))!=original:
                    raise ValueError('catalogue companion changed before applying named ACL')
                os.setxattr(fd,ACL,new,os.XATTR_CREATE)
                granted.append((fd,new))
                os.fsync(fd)
            yield
            for name,fd,original,new in opened:
                if (anchor(os.stat(name,dir_fd=directory,follow_symlinks=False))!=original or current_acl(fd)!=new):
                    raise ValueError('catalogue companion changed during validation')
        except BaseException:
            for fd,new in reversed(granted):
                if current_acl(fd)!=new:
                    raise RuntimeError('operator review required: intervening ACL change') from None
                os.removexattr(fd,ACL)
                os.fchmod(fd,0o640)
                os.fsync(fd)
            raise


def linux_fixture():
    import tempfile
    with tempfile.TemporaryDirectory() as work:
        folder=Path(work)
        folder.chmod(0o755)
        db=folder/'normattiva.sqlite'
        with closing(sqlite3.connect(db)) as writer:
            writer.executescript('PRAGMA journal_mode=WAL; CREATE TABLE normative_documents (id); INSERT INTO normative_documents VALUES (7);')
            db.chmod(0o644)
            pairs=[]
            for name,_ in SIDES:
                p=folder/name; p.chmod(0o640); pairs.append((name,p.stat().st_ino))
            def as_reader():
                child=os.fork()
                if child==0:
                    try:
                        os.setgroups([]); os.setgid(101); os.setuid(100)
                        for n,_ in pairs:
                            if not os.access(folder/n,os.R_OK) or os.access(folder/n,os.W_OK):
                                os._exit(10)
                        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
                            assert c.execute('SELECT id FROM normative_documents').fetchall()==[(7,)]
                        os._exit(0)
                    except BaseException: os._exit(11)
                return os.waitpid(child,0)[1]==0
            try:
                with restore_companions(folder,pairs,owner=(0,0),reader=100):
                    assert as_reader(), 'real uid cannot read synthetic WAL'
                    raise RuntimeError('forced rollback fixture')
            except RuntimeError as e:
                if str(e)!='forced rollback fixture': raise
            else: raise RuntimeError('rollback was not executed')
            assert not as_reader()
            with restore_companions(folder,pairs,owner=(0,0),reader=100):
                assert as_reader()
        print('LEX_NORMATTIVA_NAMED_READ_ACL_REAL_WAL_FIXTURE_OK',flush=True)


def live():
    import json
    import subprocess
    folder=Path('/opt/iusentra/data/normativa')
    repo='/opt/iusentra/repo'
    sha='2100ef3bff8393406fb67fe429301a804c4467de'
    def cmd(*a,body=None,timeout=30):
        return subprocess.check_output(a,input=body,text=True,timeout=timeout)
    def identity():
        info=cmd('docker','inspect','-f','{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}','iusentra-app').strip().split()
        if len(info)!=4 or info[1:]!=['healthy','iusentra-app:'+sha,'100:101']:
            raise ValueError('app identity or health mismatch')
        return info[0]
    app=identity()
    if cmd('git','-C',repo,'rev-parse','HEAD').strip()!=sha:
        raise ValueError('release drift')
    if cmd('docker','inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}','iusentra-app').strip()!='/opt/iusentra/data':
        raise ValueError('runtime mount drift')
    main=folder/'normattiva.sqlite'
    if main.resolve(strict=True)!=main or main.stat().st_ino!=396610:
        raise ValueError('general source was replaced')
    pre=cmd('docker','exec','--user','100:101','iusentra-app','python','-c',
        'import os; from pathlib import Path; p=Path(os.environ.get("PCT_NORMATTIVA_DB") or "/data/normativa/normattiva.sqlite"); assert (os.geteuid(),os.getegid())==(100,101) and str(p)=="/data/normativa/normattiva.sqlite" and os.access(p,os.R_OK) and not os.access(p,os.W_OK); print("LEX_EXACT_NORMATTIVA_APP_IDENTITY_CONFIRMED")')
    if pre.strip()!='LEX_EXACT_NORMATTIVA_APP_IDENTITY_CONFIRMED': raise ValueError('unknown app preflight')
    official=cmd('git','-C',repo,'show',sha+':deploy/hetzner/verifica_fonti_lex.py')
    with restore_companions(folder,SIDES,owner=(0,0),reader=100):
        check=cmd('docker','exec','--user','100:101','iusentra-app','python','-c',
            'import os; from pathlib import Path; p=Path("/data/normativa/normattiva.sqlite"); assert all(os.access(str(p)+s,os.R_OK) and not os.access(str(p)+s,os.W_OK) for s in ("","-wal","-shm")); print("LEX_NORMATTIVA_COMPANIONS_APP_READ_NOT_WRITE")')
        assert check.strip()=='LEX_NORMATTIVA_COMPANIONS_APP_READ_NOT_WRITE'
        report=cmd('docker','exec','--user','100:101','-i','iusentra-app','python','-',body=official,timeout=400)
        for wanted in ('BIBLIOTECA_SCHEDE_SERVER_JSON=','BIBLIOTECA_SEMANTICA_SERVER_JSON=','OK archivio Normattiva verificato'):
            if not any(l.startswith(wanted) for l in report.splitlines()): raise ValueError('official combined catalogue result incomplete')
        if identity()!=app: raise ValueError('live app changed')
        cmd('curl','-fsS','--max-time','12','-o','/dev/null','https://app.iusentra.it/api/pronto')
    print(report,flush=True)
    print('LEX_NORMATTIVA_CONTAINMENT_EXACT_CURRENT_INODES_AND_OFFICIAL_CATALOG_VERIFIED',flush=True)


if __name__=='__main__':
    import sys
    if os.geteuid()!=0 or sys.argv[1:] not in ([],['--fixture']):
        raise SystemExit('requires approved host maintenance identity')
    if sys.argv[1:]: linux_fixture()
    else: live()
