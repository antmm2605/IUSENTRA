import os,subprocess
from pathlib import Path
STAGE="/opt/iusentra/data/normativa/.lex-normattiva-read-staging/.normattiva-e_4yr8r3"
PUBLISHED="/opt/iusentra/data/normativa/.lex-read-catalogue"
RECEIPT="1b15bba9e900938972cc9efe48e533c2e70245e57af98f808175f79b629f5a1d"
SHA="2100ef3bff8393406fb67fe429301a804c4467de"
BIND='{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}'
inspect=['docker','inspect','-f','{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}','iusentra-app']
def run(*a,body=None,timeout=420):
    return subprocess.check_output(a,input=body,text=True,timeout=timeout)
def main():
    if os.getuid()!=0 or Path(STAGE).resolve(strict=True)!=Path(STAGE):
        raise RuntimeError("stage identity or real path mismatch")
    if run('git','-C','/opt/iusentra/repo','rev-parse','HEAD').strip()!=SHA:
        raise RuntimeError("unexpected live checkout")
    if run('docker','inspect','-f',BIND,'iusentra-app').strip()!='/opt/iusentra/data':
        raise RuntimeError("web data bind differs")
    before=run(*inspect).strip()
    if before.split()[1:]!=['healthy','iusentra-app:'+SHA,'100:101']:
        raise RuntimeError("unexpected app baseline")
    def prove(target):
        if (target.parent/"current").exists() or (target.parent/"current").is_symlink():
            raise RuntimeError("refuse mutation while reader pointer exists")
        path="/data/normativa/.lex-read-catalogue/"+target.name
        proof=run('docker','exec','--user','100:101','-i','iusentra-app','python','-',body="PAIR="+repr(path)+"\n"+CHECK)
        if "LEX_NORMATTIVA_RANKS_ACTUAL" not in proof or run(*inspect).strip()!=before:
            raise RuntimeError("no scoped runtime check")
        run('curl','-fsS','--max-time','12','-o','/dev/null','https://app.iusentra.it/api/pronto')
        return proof
    target,proof=seal(Path(STAGE),Path(PUBLISHED),RECEIPT,prove)
    print(proof,flush=True)
    print("LEX_NORMATTIVA_GENERATION_VERIFIED_WITHOUT_ACTIVATION",target.name,RECEIPT,flush=True)

CHECK=r'''
import os,json
from pathlib import Path
from lex.ricerca_giuridica.ibrida import MotoreRicercaNormattiva
assert (os.geteuid(), os.getegid())==(100,101)
db=Path(PAIR)/"normattiva.sqlite"
assert db.parent.parent==Path("/data/normativa/.lex-read-catalogue")
assert not os.access(db.parent,os.W_OK)
assert not os.access(Path("/data/normativa/.lex-normattiva-read-staging"),os.X_OK)
assert os.access(db,os.R_OK) and not os.access(db,os.W_OK)
for suffix in ("-wal","-shm","-journal"):
    assert not Path(str(db)+suffix).exists()
from contextlib import closing
import sqlite3
with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as c:
    assert c.execute("PRAGMA journal_mode").fetchone()[0]=="delete"
    assert c.execute("SELECT COUNT(*) FROM normative_chunks").fetchone()[0]==1040775
v=db.parent/"vettori_normattiva"
for f in ("meta.json","vettori.i8","scale.f32","ids.i64","impronte.u64"):
    assert os.access(v/f,os.R_OK) and not os.access(v/f,os.W_OK)
m=MotoreRicercaNormattiva(db,cartella_vettori=v)
status=m.stato()
assert status.get("semantica_attiva")
questions=("risarcimento danno ingiusto responsabilità civile","notificazione a mezzo posta elettronica certificata")
totals=[]
for q in questions:
    for retry in range(3):
        if not m.riscalda(timeout=90):
            raise RuntimeError("model warm-up did not complete")
        rows=m.cerca(q,limite=5,modalita="semantica")
        ranks=[r.get("ricerca",{}).get("rango_semantico",0) for r in rows]
        ranks=[x for x in ranks if x>0]
        if ranks:
            totals.append(len(ranks))
            break
    else:
        raise RuntimeError("no actual semantic rank on Normattiva")
print("LEX_NORMATTIVA_RANKS_ACTUAL",json.dumps({"queries":len(totals),"positive":totals,"vector_rows":status["righe_vettori"]}))
'''
if __name__=="__main__":
    main()
