"""Exchange two verified public catalogue files, leaving the original recoverable."""
from __future__ import annotations

import ctypes
from hashlib import file_digest
import os
from pathlib import Path
import signal
import stat
import subprocess
import json
from contextlib import contextmanager

ROOT=Path('/opt/iusentra/data/normativa/biblioteca-20261030-1cd5fa4a')
REPO='/opt/iusentra/repo'
REV='2100ef3bff8393406fb67fe429301a804c4467de'
BASE='codici_leggi.sqlite'
STAGE='.lex-catalog-stage-2100ef3b'
ORIGINAL='1cd5fa4af99f8486df38b5feace5daa71f45830102d9fa023ebe2926d845d548'
CANDIDATE='8f819ad9b624cefe8a0d57e1fa568a9372c406fc82a33fbb25a8b341e2611655'
SAMPLE='2c217671894760c7fe0973602fb2587042f174f0580009bb82060f449c976ce1'
SIZE=780165120


def exchange(left: Path, right: Path):
    api=ctypes.CDLL(None,use_errno=True).renameat2
    api.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    api.restype=ctypes.c_int
    if api(-100,os.fsencode(left),-100,os.fsencode(right),2):
        n=ctypes.get_errno()
        raise OSError(n,os.strerror(n))


def sync_directories(*folders):
    for folder in folders:
        f=os.open(folder,os.O_DIRECTORY|os.O_NOFOLLOW)
        try: os.fsync(f)
        finally: os.close(f)


def identity(path):
    s=path.lstat()
    return (s.st_dev,s.st_ino)


@contextmanager
def verified_switch(old,new):
    a,b=identity(old),identity(new)
    exchange(old,new)
    try:
        if identity(old)!=b or identity(new)!=a:
            raise RuntimeError('unexpected catalogue identity after exchange')
        sync_directories(old.parent,new.parent)
        yield
    except BaseException:
        if identity(old)!=b or identity(new)!=a:
            raise RuntimeError('catalogue changed concurrently, manual recovery required') from None
        exchange(new,old)
        sync_directories(old.parent,new.parent)
        print('LEX_PUBLIC_LIBRARY_ATOMIC_ROLLBACK_PRESERVED',flush=True)
        raise


def cmd(*args,body=None,timeout=60):
    return subprocess.check_output(args,input=body,text=True,timeout=timeout)


def inspect_file(path,digest,header,mode,ino=None):
    if path.resolve(strict=True)!=path:
        raise ValueError('link or redirect at public catalogue')
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size!=SIZE or (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))!=(0,0,mode) or (ino and s.st_ino!=ino):
        raise ValueError('catalogue identity did not match approved staging')
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        opened=os.fstat(f.fileno())
        head=f.read(100)
        f.seek(0)
        if opened.st_ino!=s.st_ino or head[:16]!=b'SQLite format 3\x00' or tuple(head[18:20])!=header or file_digest(f,'sha256').hexdigest()!=digest:
            raise ValueError('catalogue digest/header differed')
        end=os.fstat(f.fileno())
    if (opened.st_mtime_ns,opened.st_ctime_ns)!=(end.st_mtime_ns,end.st_ctime_ns):
        raise ValueError('catalogue changed while hashing')
    return s


def no_companions(*paths):
    for p in paths:
        for suffix in ('-wal','-shm','-journal'):
            try: Path(str(p)+suffix).lstat()
            except FileNotFoundError: continue
            raise ValueError('catalogue companion reappeared')


def no_writer(paths):
    targets=set(map(str,paths))
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal(): continue
        try:
            for fd in (proc/'fd').iterdir():
                try:
                    if os.readlink(fd) not in targets: continue
                    flags=next(l.split()[1] for l in (proc/'fdinfo'/fd.name).read_text().splitlines() if l.startswith('flags:'))
                    if int(flags,8)&os.O_ACCMODE!=os.O_RDONLY:
                        raise ValueError('unexpected writer on published library')
                except (FileNotFoundError,PermissionError,ProcessLookupError,StopIteration): continue
        except (FileNotFoundError,PermissionError,ProcessLookupError): continue


def runtime():
    if cmd('git','-C',REPO,'rev-parse','HEAD').strip()!=REV:
        raise ValueError('release drift')
    status=cmd('docker','inspect','-f','{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}','iusentra-app').strip().split()
    if len(status)!=4 or status[1:]!=['healthy','iusentra-app:'+REV,'100:101']:
        raise ValueError('wrong active app identity')
    if cmd('docker','inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}','iusentra-app').strip()!='/opt/iusentra/data':
        raise ValueError('data bind drift')
    return status[0]


def prove_live(app):
    base=['docker','exec','--user','100:101','-i','iusentra-app','python']
    model=cmd('git','-C',REPO,'show',REV+':deploy/hetzner/verifica_schede_fonti.py')
    report=cmd(*base,'-',body=model,timeout=90)
    value=json.loads(next(l.split('=',1)[1] for l in report.splitlines() if l.startswith('SCHEDE_FONTI_SERVER_JSON=')))
    if not (value['modelli']==1320 and value['testi_presenti']==5 and value['impronta']==SAMPLE and value['ultimo_controllo'] and not value['scritture']):
        raise ValueError('live model or adjacent public registry differs')
    script=cmd('git','-C',REPO,'show',REV+':deploy/hetzner/verifica_fonti_lex.py')
    probe='''import json,os,sys
from pathlib import Path
from lex.ricerca_giuridica.ibrida import MotoreRicercaNormattiva
from lex.retrieval.normativa_catalog import library_path
assert (os.geteuid(),os.getegid())==(100,101)
p=library_path(Path('/data/normativa/normattiva.sqlite'))
assert str(p)=='/data/normativa/biblioteca-20261030-1cd5fa4a/codici_leggi.sqlite'
ns={'__name__':'readonly_catalogue_probe'}
exec(compile(sys.stdin.read(),'public_catalog_verify','exec'),ns)
a=ns['verifica_biblioteca_schede'](p)
b=ns['verifica_biblioteca_semantica'](p,MotoreRicercaNormattiva)
print(json.dumps([a,b]))'''
    a,b=json.loads(cmd(*base,'-c',probe,body=script,timeout=420).strip().splitlines()[-1])
    if a['stati']!={'presente':2481} or b['chunk']!=101935 or b['vettori']!=101935 or b['candidati_semantici']<1 or runtime()!=app:
        raise ValueError('live public library semantic coverage differs')
    cmd('curl','-fsS','--max-time','12','-o','/dev/null','https://app.iusentra.it/api/pronto')
    print('LEX_PUBLIC_LIBRARY_CANONICAL_LIVE_REPORT',json.dumps([value,a,b],sort_keys=True),flush=True)


def main():
    if os.geteuid()!=0 or ROOT.resolve(strict=True)!=ROOT or (ROOT/STAGE).resolve(strict=True)!=ROOT/STAGE:
        raise ValueError('requires exact production path and publisher identity')
    for p in (ROOT,ROOT/STAGE):
        s=p.lstat()
        if s.st_uid!=0 or not stat.S_ISDIR(s.st_mode) or s.st_mode&0o022:
            raise ValueError('public directory policy changed')
    app=runtime()
    old,new=ROOT/BASE,ROOT/STAGE/BASE
    before=inspect_file(old,ORIGINAL,(2,2),0o644,386929)
    staged=inspect_file(new,CANDIDATE,(1,1),0o444)
    if before.st_dev!=staged.st_dev or sorted(p.name for p in new.parent.iterdir())!=[BASE]:
        raise ValueError('not an isolated staging directory on the same filesystem')
    no_writer([old,new]); no_companions(old,new)
    with verified_switch(old,new):
        prove_live(app)
        no_companions(old,new)
        inspect_file(new,ORIGINAL,(2,2),0o644,386929)
    print('LEX_PUBLIC_LIBRARY_CANONICAL_APP_UID_VERIFIED_ORIGINAL_RETAINED',flush=True)


if __name__=='__main__':
    def interrupted(*args): raise RuntimeError('interrupted during public catalogue switch')
    signal.signal(signal.SIGTERM,interrupted)
    signal.signal(signal.SIGINT,interrupted)
    main()
