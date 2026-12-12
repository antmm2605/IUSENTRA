"""Read only catalogue release preconditions, without exposing other config."""
from pathlib import Path
from hashlib import sha256
import json,re,shlex,stat,subprocess
CANDIDATE="1e73d207feb40579a6df6452645cd84103567164"
BASE="2100ef3bff8393406fb67fe429301a804c4467de"
RECEIPT="1b15bba9e900938972cc9efe48e533c2e70245e57af98f808175f79b629f5a1d"
CAT="/data/normativa/biblioteca-20261030-1cd5fa4a/codici_leggi.sqlite"
APP="iusentra-app"
KEYS={"PCT_CODICI_LEGGI_DB","PCT_NORMATTIVA_DB","IUSENTRA_WEB_UID_GID","IUSENTRA_WEB_NORMATTIVA_DB","IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR","IUSENTRA_DEPLOY_DRIVER"}
def values(path):
    selected={}
    regex=re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
    with path.open(encoding="utf-8") as raw:
        for line in raw:
            match=regex.match(line)
            if not match or match[1] not in KEYS: continue
            if match[1] in selected: raise RuntimeError("duplicate catalogue configuration")
            parts=shlex.split(match[2],comments=True)
            if len(parts)>1: raise RuntimeError("unexpected catalogue value format")
            selected[match[1]]=parts[0] if parts else ""
    return selected
def run(*a,code=None):
    return subprocess.check_output(a,input=code,text=True,timeout=25).strip()
def main():
    before=run("docker","inspect","-f","{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}",APP)
    if before.split()[1:]!=["healthy","iusentra-app:"+BASE,"100:101"]:
        raise RuntimeError("unexpected app baseline")
    source=Path("/opt/iusentra/.env.hetzner")
    s=source.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=0 or stat.S_IMODE(s.st_mode)&0o027:
        raise RuntimeError("configuration is not a private regular root-owned file")
    cfg=values(source)
    lib=cfg.get("PCT_CODICI_LEGGI_DB","")
    stable=Path("/opt/iusentra/data/normativa/.lex-read-catalogue")/("gen-"+RECEIPT[:20])
    if stable.resolve(strict=True)!=stable or sha256((stable/"manifest.json").read_bytes()).hexdigest()!=RECEIPT:
        raise RuntimeError("sealed generation no longer matches")
    s_code="from lex.retrieval.normativa_catalog import library_path; from pathlib import Path; print(library_path(Path('/data/normativa/normattiva.sqlite')).resolve(strict=True)==Path("+repr(CAT)+"))"
    library_expected=run("docker","exec","--user","100:101","-i",APP,"python","-",code=s_code)=="True"
    if run("docker","inspect","-f","{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}",APP)!=before:
        raise RuntimeError("app changed during preflight")
    print("LEX_WEB_PAIR_SWITCH_PRECONDITIONS",json.dumps({
       "exact_candidate":CANDIDATE,"sealed_generation":True,
       "library_config_is_exact":lib==CAT,"library_runtime_is_exact":library_expected,
       "library_key_present":bool(lib),"stock_portainer":cfg.get("IUSENTRA_DEPLOY_DRIVER")=="portainer",
       "rootless_web":cfg.get("IUSENTRA_WEB_UID_GID")=="100:101",
       "any_web_pair_override_present":any(cfg.get(n) for n in ("IUSENTRA_WEB_NORMATTIVA_DB","IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR")),
       "env_mode":oct(stat.S_IMODE(s.st_mode)),
    },sort_keys=True),flush=True)
if __name__=="__main__":
    main()
