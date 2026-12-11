import json,subprocess
sha='2100ef3bff8393406fb67fe429301a804c4467de'
stat=subprocess.check_output(['docker','inspect','-f','{{.State.Health.Status}} {{.Config.Image}}','iusentra-scheduler-worker'],text=True,timeout=10).strip()
if stat!="healthy iusentra-app:"+sha: raise ValueError("unexpected worker health or revision")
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
    last=db.execute("SELECT status, scheduled_at, started_at, finished_at FROM scheduled_job_runs WHERE job_id=? ORDER BY id DESC LIMIT 3",(job,)).fetchall()
print("LEX_OFFICIAL_REFRESH_REGISTRY",json.dumps({"schedule":record,"recent_runs":last}))
'''
out=subprocess.check_output(['docker','exec','-i','iusentra-scheduler-worker','python','-'],input=p,text=True,timeout=20)
assert "LEX_OFFICIAL_REFRESH_REGISTRY" in out
print(out,flush=True)
print("LEX_OFFICIAL_REFRESH_SCHEDULE_READ_ONLY_COMPLETE",flush=True)
