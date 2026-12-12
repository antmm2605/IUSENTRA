import json,subprocess
sha='2100ef3bff8393406fb67fe429301a804c4467de'
ids=subprocess.check_output(['docker','ps','--filter','label=com.docker.compose.project=iusentra','--filter','label=com.docker.compose.service=scheduler-worker','-q'],text=True,timeout=10).split()
if len(ids)!=1: raise ValueError("scheduler identity is not unique")
worker=ids[0]
status=subprocess.check_output(['docker','inspect','-f','{{.State.Health.Status}} {{.Image}}',worker],text=True,timeout=10).strip().split()
if len(status)!=2 or status[0]!="healthy": raise ValueError("unexpected worker health")
revision=subprocess.check_output(['docker','image','inspect','-f','{{index .Config.Labels "org.opencontainers.image.revision"}}',status[1]],text=True,timeout=10).strip()
if revision!=sha: raise ValueError("unknown scheduler revision")

p=r'''
from contextlib import closing
import json,sqlite3
from pathlib import Path
from pct.scheduler_registry import _runtime_registry_db_path
src=_runtime_registry_db_path().resolve(strict=True)
assert src.is_relative_to(Path("/data")) and src.name.endswith(".sqlite")
uri=src.as_uri()+"?mode=ro"
job="legal_official_archives_daily"
with closing(sqlite3.connect(uri,uri=True,timeout=4)) as db:
    db.execute("PRAGMA query_only=ON")
    record=db.execute("SELECT enabled, trigger_kind, hour, minute, day_of_week FROM scheduled_jobs WHERE job_id=?",(job,)).fetchone()
    last=db.execute("SELECT status, scheduled_at, started_at, finished_at, result_json FROM scheduled_job_runs WHERE job_id=? ORDER BY id DESC LIMIT 3",(job,)).fetchall()
summary=[]
for status,scheduled,started,finished,result in last:
    try: data=json.loads(result)
    except (TypeError,ValueError): data={}
    flags={k:data[k] for k in ("ok","status","completati","incompleti","errori") if isinstance(data,dict) and k in data and isinstance(data[k],(bool,int,str))}
    summary.append([status,scheduled,started,finished,flags])
print("LEX_OFFICIAL_REFRESH_REGISTRY",json.dumps({"schedule":record,"recent_runs":summary}))
'''
out=subprocess.check_output(['docker','exec','-i',worker,'python','-'],input=p,text=True,timeout=20)
assert "LEX_OFFICIAL_REFRESH_REGISTRY" in out
print(out,flush=True)
app=subprocess.check_output(['docker','inspect','-f','{{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}','iusentra-app'],text=True,timeout=10).strip()
if app!="healthy iusentra-app:"+sha+" 100:101": raise ValueError("unexpected web health or revision")

probe=r'''
from contextlib import closing
from pathlib import Path
import json,os,stat
from lex.retrieval.normativa_catalog import library_path
from lex.ricerca_giuridica.ibrida import cartella_vettori_predefinita
from lex.ricerca_giuridica.costruzione_iniziale import disponibile
root=Path("/data/normativa").resolve(strict=True)
base=Path(os.environ.get("PCT_NORMATTIVA_DB") or "/data/normativa/normattiva.sqlite").resolve(strict=True)
def exact(p, names, may_miss=False):
    if p.name not in names or not p.parent.resolve(strict=True).is_relative_to(root):
        raise ValueError("outside public catalogue")
    if p.is_symlink(): raise ValueError("unexpected linked catalogue component")
    return p
def mode(p):
    try:
        s=p.stat()
        return [s.st_uid,s.st_gid,oct(stat.S_IMODE(s.st_mode)),s.st_size,os.access(p,os.R_OK),os.access(p,os.W_OK)]
    except OSError as e: return [type(e).__name__]
for label, raw in (("general",base),("library",library_path(base))):
    db=exact(raw,{"normattiva.sqlite","codici_leggi.sqlite","biblioteca-storica.sqlite"})
    candidate=cartella_vettori_predefinita(db)
    if not candidate.resolve(strict=True).is_relative_to(root):
        raise ValueError("outside public vector scope")
    index=candidate.resolve(strict=True)
    name=exact(index/"meta.json",{"meta.json"})
    with name.open("rb") as f: content=f.read(262145)
    if len(content)>262144: raise ValueError("oversized metadata")
    m=json.loads(content)
    files=("vettori.i8","scale.f32","ids.i64","impronte.u64")
    d=os.statvfs(root)
    state=m.get("prima_costruzione")
    print("LEX_PUBLIC_PAIR_PREFLIGHT",label,json.dumps({
        "uid":os.geteuid(),"gid":os.getegid(),"db_dir":str(db.parent.relative_to(root)),
        "db":mode(db),"wal":mode(exact(db.with_name(db.name+"-wal"),{db.name+"-wal"})),
        "shm":mode(exact(db.with_name(db.name+"-shm"),{db.name+"-shm"})),
        "vector_dir":str(index.relative_to(root)),"native_available":disponibile(m),
        "native_format":m.get("formato")=="iusentra-vettori-int8-v1",
        "model_configured":bool(m.get("modello")),"model_digest_configured":bool(m.get("modello_versione")),
        "initial_state": "legacy" if state is None else bool(state.get("completa")),
        "revalidation_required":bool(m.get("riconvalida_finale_richiesta")),
        "rows":int(m.get("righe") or 0),"dimensions":int(m.get("dimensioni") or 0),
        "vector_files":{f:mode(exact(index/f,{f})) for f in files},
        "free_bytes":d.f_bavail*d.f_frsize},sort_keys=True))
'''
for label,args in (("scheduler",[worker]),("web",["--user","100:101","iusentra-app"])):
    # docker exec options go before the container ID.
    out=subprocess.check_output(['docker','exec','-i',*args,'python','-'],input=probe,text=True,timeout=35)
    if out.count("LEX_PUBLIC_PAIR_PREFLIGHT")!=2: raise ValueError("expected two public pairs")
    print("LEX_PUBLIC_PAIR_IDENTITY",label,flush=True)
    print(out,flush=True)
print("LEX_PUBLIC_PAIR_PREFLIGHT_READ_ONLY_COMPLETE",flush=True)
