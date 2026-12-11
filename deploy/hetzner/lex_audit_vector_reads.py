import json,os,stat
from pathlib import Path
from lex.ricerca_giuridica.ibrida import cartella_vettori_predefinita
from lex.retrieval.normativa_catalog import library_path
base=Path('/data/normativa')
db=base/'normattiva.sqlite'
lib=library_path(db)
paths=[cartella_vettori_predefinita(db),cartella_vettori_predefinita(lib)]
assert paths[0]==base/'vettori_normattiva'
if not (lib.is_relative_to(base) and paths[1].is_relative_to(base)
        and '..' not in paths[1].parts and paths[1].name in {'vettori_codici_leggi','vettori_biblioteca','vettori_normattiva'}):
    paths=paths[:1]
    print('LEX_VECTOR_LIBRARY_OUTSIDE_KNOWN_PUBLIC_SCOPE')
result=[]
for index, d in enumerate(paths):
    for name in ('', 'meta.json','vettori.i8','scale.f32','ids.i64','impronte.u64'):
        p=d/name
        try:
            s=p.lstat()
        except FileNotFoundError:
            result.append((index,name or 'directory','absent'))
            continue
        if p.resolve(strict=True)!=p: raise SystemExit('unexpected-symlink')
        try: os.getxattr(p,'system.posix_acl_access'); acl=True
        except OSError as e:
            if e.errno != 61: raise
            acl=False
        result.append((index,name or 'directory',str(p),stat.S_IMODE(s.st_mode),s.st_uid,s.st_gid,s.st_nlink,acl))
os.setgroups([]); os.setgid(101); os.setuid(100)
for item in result:
    print('LEX_VECTOR_AUDIT', json.dumps(item if len(item)==3 else [*item[:2],oct(item[3]),*item[4:],os.access(item[2],os.R_OK),os.access(item[2],os.X_OK if item[1]=='directory' else os.W_OK)]))
