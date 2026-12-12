"""Run from a verified operator workflow under the exact deployment lock."""
import json
import subprocess
import sys
from pathlib import Path

SHA="2100ef3bff8393406fb67fe429301a804c4467de"
MODULES=("consolidate_public_catalog.py","stage_vector_generation.py",
         "attest_catalogue_pair.py","prepare_normattiva_generation.py")


INNER=r"""
from hashlib import sha256
import json,os,signal,stat,sys,tempfile
from pathlib import Path
def stop(sig,frame):
    raise KeyboardInterrupt("staging interrupted")
signal.signal(signal.SIGTERM,stop)
base=Path("/data/normativa")
if base.resolve(strict=True)!=base or os.geteuid()!=0 or os.getegid()!=0:
    raise RuntimeError("unexpected public stage writer identity or mount")
from lex.ricerca_giuridica.ibrida import cartella_vettori_predefinita
db=base/"normattiva.sqlite"
configured=Path(os.environ.get("PCT_NORMATTIVA_DB") or db)
vectors=base/"vettori_normattiva"
if configured!=db or cartella_vettori_predefinita(db).resolve(strict=True)!=vectors:
    raise RuntimeError("unexpected catalogue inputs")
if db.is_symlink() or vectors.is_symlink() or db.stat().st_ino!=396610:
    raise RuntimeError("public database changed from audited inode")
private_root=base/".lex-normattiva-read-staging"
try:
    private_root.mkdir(mode=0o700)
except FileExistsError:
    pass
s=private_root.lstat()
if not stat.S_ISDIR(s.st_mode) or stat.S_IMODE(s.st_mode)!=0o700 or s.st_uid!=0 or s.st_gid!=0:
    raise RuntimeError("staging directory is not restricted")
if any(private_root.iterdir()):
    raise RuntimeError("existing stage retained; inspect rather than repeat")
prior_umask=os.umask(0o077)
try:
    with tempfile.TemporaryDirectory(prefix="lex-stage-program-",dir="/tmp") as name:
        for key,data in PAYLOAD.items():
            (Path(name)/key).write_text(data,encoding="utf-8")
        sys.path.insert(0,name)
        from prepare_normattiva_generation import prepare
        result=prepare(db,vectors,private_root)
        manifest=(result/"manifest.json").read_bytes()
        print("LEX_NORMATTIVA_STAGED_NOT_ACTIVATED",
              json.dumps({"stage_name":result.name,"manifest_sha256":sha256(manifest).hexdigest(),
                          "proof":json.loads(manifest)["proof"]}),flush=True)
finally:
    os.umask(prior_umask)
"""


def main():
    payload=PAYLOAD
    workers=subprocess.check_output(
        ["docker","ps","--filter","label=com.docker.compose.project=iusentra",
         "--filter","label=com.docker.compose.service=scheduler-worker","-q"],
        text=True,timeout=10).split()
    if len(workers)!=1:
        raise RuntimeError("ambiguous scheduler identity")
    worker=workers[0]
    inspect=subprocess.check_output(["docker","inspect","-f","{{.State.Health.Status}} {{.Image}}",worker],
                                    text=True,timeout=10).split()
    if len(inspect)!=2 or inspect[0]!="healthy":
        raise RuntimeError("scheduler is not healthy")
    revision=subprocess.check_output(
        ["docker","image","inspect","-f",'{{index .Config.Labels "org.opencontainers.image.revision"}}',inspect[1]],
        text=True,timeout=10).strip()
    if revision!=SHA:
        raise RuntimeError("unknown scheduler revision")
    app_args=["docker","inspect","-f","{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}","iusentra-app"]
    before=subprocess.check_output(app_args,text=True,timeout=10).split()
    if len(before)!=4 or before[1:]!=["healthy","iusentra-app:"+SHA,"100:101"]:
        raise RuntimeError("unknown web app baseline")
    staged=subprocess.check_output(["docker","exec","-i",worker,"python","-"],
                                    input="PAYLOAD="+repr(payload)+"\n"+INNER,text=True,timeout=1980)
    if not staged.startswith("LEX_NORMATTIVA_STAGED_NOT_ACTIVATED "):
        raise RuntimeError("exact standalone staging receipt not found")
    if subprocess.check_output(app_args,text=True,timeout=10).split()!=before:
        raise RuntimeError("web runtime identity changed during staging, no activation")
    print(staged,flush=True)
    print("LEX_NORMATTIVA_APP_ID_HEALTH_UNCHANGED_AFTER_STAGE",flush=True)


if __name__=="__main__":
    main()
