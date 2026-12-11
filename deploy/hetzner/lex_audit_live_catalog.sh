#!/usr/bin/env bash
set -euo pipefail
version=2100ef3bff8393406fb67fe429301a804c4467de
app=$(docker ps --filter label=com.docker.compose.project=iusentra --filter label=com.docker.compose.service=app -q)
[[ "$app" =~ ^[a-f0-9]{12,64}$ ]]
[[ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" == healthy ]]
[[ "$(docker inspect -f '{{.Config.Image}}' "$app")" == "iusentra-app:$version" ]]
[[ "$(docker inspect -f '{{.Config.User}}' "$app")" == "100:101" ]]
python3 - "$app" <<'PY'
import os,json,re,stat,subprocess,sys
from pathlib import Path
app=sys.argv[1]
src=r'''
import json,os
from pathlib import Path
from lex.retrieval.normativa_catalog import library_path
assert (os.geteuid(),os.getegid())==(100,101)
g=Path(os.environ.get("PCT_NORMATTIVA_DB") or "/data/normativa/normattiva.sqlite").resolve(strict=True)
b=library_path(g).resolve(strict=True)
out={"normattiva":str(g),"library":str(b),"library_explicit":bool(os.getenv("PCT_CODICI_LEGGI_DB")),
"library_vector_explicit":bool(os.getenv("LEX_CODICI_LEGGI_VETTORI_DIR") or os.getenv("LEX_BIBLIOTECA_VETTORI_DIR"))}
print(json.dumps(out))
'''
def command(*args,input=None):
    return subprocess.check_output(args,input=input,text=True,timeout=14)
runtime=json.loads(command("docker","exec","-i",app,"python","-",input=src))
meta=json.loads(command("docker","inspect",app))[0]
links={}
for label in ("normattiva","library"):
    p=Path(runtime[label])
    if not p.is_relative_to(Path("/data")) or not re.fullmatch(r"[a-zA-Z0-9_.\-/]+",str(p)):
        raise ValueError("unexpected-catalogue-runtime-path")
    mount=max((m for m in meta["Mounts"] if p.is_relative_to(Path(m["Destination"]))),key=lambda m:len(m["Destination"]))
    if mount["Type"]!="bind":
        raise ValueError("unexpected-catalogue-mount")
    host=Path(mount["Source"])/p.relative_to(Path(mount["Destination"]))
    if host.resolve(strict=True)!=host or not host.is_relative_to(Path("/opt/iusentra")):
        raise ValueError("unexpected-catalogue-host-path")
    facts=[]
    for suffix in ("","-wal","-shm"):
        f=Path(str(host)+suffix)
        try:
            s=f.lstat()
        except FileNotFoundError:
            facts.append([suffix,"absent"])
            continue
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:
            raise ValueError("unexpected-catalogue-object")
        facts.append([suffix,s.st_size,s.st_uid,s.st_gid,s.st_ino,s.st_mtime_ns,s.st_ctime_ns])
        links[str(f)]=(label,suffix)
    fs=os.statvfs(host.parent)
    print("LEX_CATALOG_PUBLIC_PREFLIGHT",label,str(p),str(host),"bytes_free",fs.f_bavail*fs.f_frsize,"facts",json.dumps(facts))
holds={}
for proc in Path("/proc").iterdir():
    if not proc.name.isdecimal(): continue
    try:
        uid=proc.stat().st_uid
        for fd in (proc/"fd").iterdir():
            try:
                link=os.readlink(fd)
                if link not in links: continue
                packed=(proc/"fdinfo"/fd.name).read_text().splitlines()
                flag=next(l.split()[1] for l in packed if l.startswith("flags:"))
                key=(*links[link],uid,int(flag,8)&os.O_ACCMODE)
                holds[str(key)]=holds.get(str(key),0)+1
            except (FileNotFoundError,PermissionError,StopIteration,ProcessLookupError): continue
    except (FileNotFoundError,PermissionError,ProcessLookupError): continue
print("LEX_CATALOG_PUBLIC_HOLDERS_SNAPSHOT",json.dumps(holds))
print("LEX_CATALOG_PUBLIC_LIBRARY_OVERRIDES",runtime["library_explicit"],runtime["library_vector_explicit"])
print("LEX_CATALOG_PUBLIC_PREFLIGHT_COMPLETE_NO_WRITES")
PY
