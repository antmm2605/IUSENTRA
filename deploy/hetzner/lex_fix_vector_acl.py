import errno,os,stat,struct,sys,tempfile
from pathlib import Path
ACL='system.posix_acl_access'
UID,GID=100,101
DIR=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
READ=os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW
BASE=Path('/data/normativa')
def must(v,reason):
    if not v: raise ValueError(reason)
def sig(s):
    return s.st_dev,s.st_ino,s.st_nlink,s.st_uid,s.st_gid,s.st_size,s.st_mtime_ns
def current_acl(fd):
    try: return os.getxattr(fd,ACL)
    except OSError as e:
        if e.errno != errno.ENODATA: raise
    return None
def make_acl(mode,perm):
    all_id=0xffffffff
    owner,group,other=(mode>>6)&7,(mode>>3)&7,mode&7
    return struct.pack('<I',2)+b''.join(struct.pack('<HHI',tag,bits,user) for tag,bits,user in
      ((1,owner,all_id),(2,perm,UID),(4,group,all_id),(16,group|perm,all_id),(32,other,all_id)))
def probe(root,items,expect_access):
    pid=os.fork()
    if pid==0:
        try:
            os.setgroups([]); os.setgid(GID); os.setuid(UID)
            for relative,isdir,mode in items:
                path=root/relative
                access=os.X_OK if isdir else os.R_OK
                if os.access(path,access)!=expect_access: os._exit(1)
                if expect_access:
                    if os.access(path,os.W_OK): os._exit(1)
                    if not isdir:
                        with os.fdopen(os.open(path,READ),'rb') as f:
                            if not f.read(1): os._exit(1)
            os._exit(0)
        except BaseException: os._exit(1)
    return os.waitpid(pid,0)[1]==0
def repair(root,items,*,inject=False,also=()):
    must(root.resolve(strict=True)==root,'base-path')
    opened=[]; changed=[]
    try:
        for relative,isdir,mode in items:
            p=root/relative
            must(p.resolve(strict=True)==p,'symlink-or-path')
            # Walk with O_NOFOLLOW so the approved parent cannot be replaced by a symlink.
            d=os.open(root,DIR)
            try:
                for part in Path(relative).parts[:-1]:
                    nd=os.open(part,DIR,dir_fd=d); os.close(d); d=nd
                leaf=Path(relative).name
                fd=os.open(leaf,DIR if isdir else READ,dir_fd=d)
                s=os.fstat(fd)
                opened.append((p,fd,s,mode,make_acl(mode,1 if isdir else 4)))
                must((stat.S_ISDIR(s.st_mode) if isdir else stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size>0)
                     and (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))==(0,0,mode)
                     and current_acl(fd) is None,'unapproved-metadata')
            finally: os.close(d)
        must(probe(root,items,False),'already-accessible-or-state-changed')
        for p,fd,s,mode,acl in opened:
            cur=p.lstat()
            must(sig(cur)==sig(s) and stat.S_IMODE(cur.st_mode)==mode,'inode-changed')
            print('LEX_VECTOR_ACL_JOURNAL',p.relative_to(root),s.st_dev,s.st_ino,oct(mode),flush=True)
            os.setxattr(fd,ACL,acl,os.XATTR_CREATE); changed.append((fd,mode,acl))
            must(current_acl(fd)==acl and sig(os.fstat(fd))==sig(s),'grant-verify')
            if inject: raise ValueError('injected')
        must(probe(root,[*items,*also],True),'uid-read-proof')
        for p,fd,s,_,_ in opened:
            must(sig(p.lstat())==sig(s),'inode-or-content-changed')
            os.fsync(fd)
        print('LEX_VECTOR_EXACT_READ_ACL_VERIFIED_NO_CONTENT_CHANGE',flush=True)
    except BaseException:
        for fd,mode,acl in reversed(changed):
            if current_acl(fd)==acl:
                os.removexattr(fd,ACL); os.fchmod(fd,mode); os.fsync(fd)
        if changed: print('LEX_VECTOR_ACL_ROLLBACK',flush=True)
        raise
    finally:
        for _,fd,_,_,_ in opened: os.close(fd)
def fixture():
    with tempfile.TemporaryDirectory() as work:
        root=Path(work); root.chmod(0o755)
        (root/'index').mkdir(mode=0o700)
        f=root/'index'/'meta.json'; f.write_bytes(b'{}'); f.chmod(0o600)
        sample=[('index',True,0o700),('index/meta.json',False,0o600)]
        try: repair(root,sample,inject=True)
        except ValueError as e:
            assert str(e)=='injected' and f.read_bytes()==b'{}' and stat.S_IMODE((root/'index').stat().st_mode)==0o700
        else: raise AssertionError('missing-injection')
        repair(root,sample)
        print('LEX_VECTOR_ACL_SYNTHETIC_ROLLBACK_VERIFIED')
try:
    if sys.argv[1:]==['--fixture']: fixture()
    elif sys.argv[1:]==[]:
        assert os.geteuid()==0
        from lex.ricerca_giuridica.ibrida import cartella_vettori_predefinita
        db=Path(os.environ.get('PCT_NORMATTIVA_DB') or str(BASE/'normattiva.sqlite'))
        index=cartella_vettori_predefinita(db)
        must(db==BASE/'normattiva.sqlite' and index==BASE/'vettori_normattiva','unexpected-runtime-source')
        meta=index/'meta.json'
        m=meta.lstat()
        must(meta.resolve(strict=True)==meta and stat.S_ISREG(m.st_mode) and m.st_nlink==1
             and (m.st_uid,m.st_gid,stat.S_IMODE(m.st_mode))==(0,0,0o644),'unexpected-index-metadata')
        tasks=[('vettori_normattiva',True,0o700)]
        tasks.extend(('vettori_normattiva/'+n,False,0o600) for n in ('vettori.i8','scale.f32','ids.i64','impronte.u64'))
        repair(BASE,tasks,also=[('vettori_normattiva/meta.json',False,0o644)])
        print('LEX_NORMATTIVA_ACTUAL_VECTOR_READ_VERIFIED')
    else: raise ValueError('bad-mode')
except Exception as e:
    print('LEX_VECTOR_ACL_REFUSED',type(e).__name__,*([str(e)] if type(e) is ValueError else []),flush=True)
    raise SystemExit(1) from None
