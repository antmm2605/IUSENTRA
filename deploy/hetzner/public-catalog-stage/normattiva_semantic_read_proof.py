from pathlib import Path
import subprocess, json

def run(*a,body=None,timeout=420):
    return subprocess.check_output(a,input=body,text=True,timeout=timeout)
sha='2100ef3bff8393406fb67fe429301a804c4467de'
assert run('git','-C','/opt/iusentra/repo','rev-parse','HEAD').strip()==sha
inspect=['docker','inspect','-f','{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}','iusentra-app']
app=run(*inspect).strip()
assert app.split()[1:]==['healthy','iusentra-app:'+sha,'100:101']
script=r'''
import os,json
from pathlib import Path
from lex.ricerca_giuridica.ibrida import MotoreRicercaNormattiva
assert (os.geteuid(), os.getegid())==(100,101)
db=Path(os.environ.get("PCT_NORMATTIVA_DB") or "/data/normativa/normattiva.sqlite")
assert str(db)=="/data/normativa/normattiva.sqlite"
for suffix in ("","-wal","-shm"):
    x=Path(str(db)+suffix)
    assert os.access(x,os.R_OK) and not os.access(x,os.W_OK)
m=MotoreRicercaNormattiva(db)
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
r=run('docker','exec','--user','100:101','-i','iusentra-app','python','-',body=script)
assert run(*inspect).strip()==app
run('curl','-fsS','--max-time','12','-o','/dev/null','https://app.iusentra.it/api/pronto')
assert 'LEX_NORMATTIVA_RANKS_ACTUAL' in r
print(r,flush=True)
print('LEX_NORMATTIVA_REAL_APP_SEMANTIC_QUERY_VERIFIED_NO_WRITES',flush=True)
