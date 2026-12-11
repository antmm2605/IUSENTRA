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
p2=r'''
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json,os,sqlite3
from lex.retrieval.normativa_catalog import library_path
from lex.ricerca_giuridica.ibrida import cartella_vettori_predefinita
assert (os.geteuid(),os.getegid())==(100,101)
main=Path(os.environ.get("PCT_NORMATTIVA_DB") or "/data/normativa/normattiva.sqlite")
def file_info(p):
    try:
        s=p.stat()
        return [s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,os.access(p,os.R_OK),os.access(p,os.W_OK)]
    except OSError as e: return [type(e).__name__]
for label,db in (("general",main),("library",library_path(main))):
    observed={s or "db":file_info(Path(str(db)+s)) for s in ("","-wal","-shm")}
    vf=cartella_vettori_predefinita(db)/"meta.json"
    try:
        with vf.open("rb") as f: content=f.read(262145)
        if len(content)>262144: raise ValueError("large metadata")
        observed["vector_meta_sha256"]=sha256(content).hexdigest()
    except (ValueError,OSError) as exc: observed["vector_meta_error"]=type(exc).__name__
    try:
        with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=2)) as c:
            c.execute("PRAGMA query_only=ON")
            observed["public_counts"]={name:c.execute("SELECT COUNT(*) FROM "+name).fetchone()[0] for name in (
                 "normative_documents","normative_articles","normative_chunks","normative_fts_info")}
            observed["sql"]="ok"
    except (OSError,sqlite3.Error) as exc: observed["sql"]=getattr(exc,"sqlite_errorname",type(exc).__name__)
    print("LEX_REFRESH_WEB_GENERATION",label,json.dumps(observed,sort_keys=True))
'''
print(subprocess.check_output(['docker','exec','--user','100:101','-i','iusentra-app','python','-'],input=p2,text=True,timeout=120),flush=True)
print("LEX_OFFICIAL_REFRESH_SCHEDULE_AND_GENERATION_READ_ONLY_COMPLETE",flush=True)
