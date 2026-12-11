#!/usr/bin/env bash
set -euo pipefail
exec 8>/opt/iusentra/deploy.lock
flock -n 8
python3 - <<'PY'
import json
import re
import subprocess
from urllib.parse import urlparse
CID="a787daa2df81984a89a1f97c201ffc4e8a6eefa44116db50ebf0c2aa5ce1033e"
REV="2100ef3bff8393406fb67fe429301a804c4467de"
RELEASE_NAME="iusentra-openga-"+REV[:12]
CANDIDATE=RELEASE_NAME
# Keep a unique Docker name and satisfy the stock inventory grammar; image and revision stay original.
PRESERVED="iusentra-openga-"+CID[:12]
assert PRESERVED != RELEASE_NAME and re.fullmatch(r"iusentra-openga-[0-9a-f]{12}",PRESERVED)
ACTIVE="iusentra-openga-e7ae75e4de70"
def docker(args):
    return subprocess.check_output(["docker",*args],text=True,timeout=12,stderr=subprocess.DEVNULL)
def one(container):
    r=json.loads(docker(["inspect",container]))
    if len(r)!=1: raise ValueError("not-unique")
    return r[0]
def proof():
    app=one("iusentra-app")
    old=one(ACTIVE)
    if (app["Config"]["Image"]!="iusentra-app:"+REV or app["State"]["Health"]["Status"]!="healthy"
            or old["State"]["Running"] is not True):
        raise ValueError("release-or-worker-not-healthy")
    view=old["NetworkSettings"]["Networks"].get("iusentra_default",{})
    if "openga-search" not in (view.get("Aliases") or []):
        raise ValueError("active-alias-not-verified")
    q="import json,urllib.request; x=json.load(urllib.request.urlopen('http://openga-search:8092/inventory',timeout=5)); assert x.get('ok') is True and x.get('evidence_scope')=='metadata_only'; print('LEX_OPENGA_ACTIVE_INVENTORY_OK')"
    if docker(["exec","iusentra-app","python","-c",q]).strip()!="LEX_OPENGA_ACTIVE_INVENTORY_OK":
        raise ValueError("inventory-not-healthy")
    return app["Id"],old["Id"],view
def inspect_stopped(name):
    item=one(CID)
    labels=item["Config"].get("Labels",{})
    if (item["Id"]!=CID or item["Name"]!="/"+name or item["State"]["Status"]!="exited"
            or item["State"]["Running"] is not False or item["State"].get("Restarting")
            or item["Config"]["Image"]!="iusentra-openga:"+REV
            or labels.get("com.docker.compose.project")
            or labels.get("io.iusentra.component")!="openga"
            or labels.get("org.opencontainers.image.revision")!=REV
            or any("openga-search" in (n.get("Aliases") or []) for n in item["NetworkSettings"]["Networks"].values())):
        raise ValueError("candidate-state-or-scope-changed")
    return item["Image"],item["Mounts"]
try:
    before=proof()
    try:
        candidate=inspect_stopped(CANDIDATE)
    except ValueError:
        candidate=inspect_stopped(PRESERVED)
        if proof()!=before:
            raise ValueError('live-state-changed')
        print('LEX_STOPPED_OPENGA_PRESERVED_STOCK_INVENTORY_NAME_ACTIVE_UNCHANGED')
        raise SystemExit(0)
    # Docker rename fails without changing source if the destination already exists.
    docker(["rename",CID,PRESERVED])
    try:
        if inspect_stopped(PRESERVED)!=candidate or proof()!=before:
            raise ValueError("live-or-preserved-state-changed")
    except BaseException:
        docker(["rename",CID,CANDIDATE])
        raise
    print("LEX_STOPPED_OPENGA_PRESERVED_STOCK_INVENTORY_NAME_ACTIVE_UNCHANGED")
except Exception as e:
    print("LEX_OPENGA_RESERVATION_REPAIR_REFUSED",type(e).__name__)
    raise SystemExit(1) from None
PY
