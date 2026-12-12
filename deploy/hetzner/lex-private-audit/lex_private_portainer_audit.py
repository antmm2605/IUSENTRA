"""Read-only scoped audit of the failed private pilot and its rollback."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
from lex_private_activate_host import service_map, IMAGE, worker_proof, public_proof
from lex_private_activation_gate import verify_services, ActivationRefused

PROJECT = "iusentra"
SERVICE_ALLOWLIST = {"app", "scheduler-worker", "ocr-worker", "static-assets"}
HOST = Path("/opt/iusentra")
START = "2026-12-12T04:06:00Z"
END = "2026-12-12T04:15:00Z"
FLAG = "IUSENTRA_LEX_PRIVATE_DEMO="


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True,
                                   stderr=subprocess.DEVNULL, timeout=15).strip()


def event_summary():
    raw = docker("events", "--since", START, "--until", END, "--filter", "type=container",
                 "--filter", "label=com.docker.compose.project="+PROJECT, "--format", "{{json .}}")
    allowed = {"create", "start", "die", "destroy", "stop", "restart", "kill", "health_status: healthy", "health_status: unhealthy"}
    result = {}
    for line in raw.splitlines():
        e = json.loads(line)
        s = e.get("Actor", {}).get("Attributes", {}).get("com.docker.compose.service")
        act = e.get("Action")
        if s in SERVICE_ALLOWLIST and act in allowed:
            data = result.setdefault(s, Counter())
            data[act] += 1
    return result


def present(name):
    try:
        name.lstat()
        return True
    except FileNotFoundError:
        return False


def compare_portainer():
    import runpy
    import stat
    from lex_private_stack_env import validated
    source = HOST / "repo"
    script = "deploy/hetzner/portainer_deploy.py"
    revision = IMAGE.removeprefix("iusentra-app:")
    raw = subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD"],
                                 text=True, timeout=8, stderr=subprocess.DEVNULL).strip()
    if raw != revision:
        return {"scope_verified":False}
    request = runpy.run_path(str(source/script))["request"]
    token_file=HOST/"portainer/admin-password"
    fd=os.open(token_file,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r") as f:
        m=os.fstat(f.fileno())
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o077 or not 1<=m.st_size<=4096:
            return {"scope_verified":False}
        token=request("/auth",payload={"Username":"admin","Password":f.read(4096).strip()})["jwt"]
    endpoints=[x["Id"] for x in request("/endpoints",token)
               if x.get("URL")=="unix:///var/run/docker.sock" and x.get("Type")==1]
    if len(endpoints)!=1: return {"scope_verified":False}
    endpoint=endpoints[0]
    stacks=[x["Id"] for x in request("/stacks",token)
            if x.get("EndpointId")==endpoint and x.get("Name")=="iusentra"]
    if len(stacks)!=1: return {"scope_verified":False}
    stack=request("/stacks/"+str(stacks[0]),token)
    env=validated(stack.get("Env"))
    flag=env.get("IUSENTRA_WEB_LEX_PRIVATE_DEMO","0").strip("'")
    t=env.get("IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT","portainer-bind").strip("'")
    git=stack.get("GitConfig") or {}
    return {"scope_verified":True, "commit_exact":git.get("ConfigHash")==revision,
            "tag_exact":git.get("ReferenceName")=="refs/tags/iusentra-release-"+revision,
            "voice_off_in_portainer":flag=="0", "dedicated_transport":t=="portainer-bind"}


def main():
    before = service_map()
    image = docker("image", "inspect", "-f", "{{.Id}}", IMAGE)
    try:
        verify_services(before, image, False)
        off_proof = "pass"
    except ActivationRefused as err:
        off_proof = str(err) if re.fullmatch(r"[a-z-]+", str(err)) else "scope-refused"
    try:
        public_proof()
        public = True
    except Exception:
        public = False
    try:
        worker_proof()
        worker = True
    except Exception:
        worker = False
    control = HOST / "lex-voice-private/control/enrollment.json"
    app = before["app"]
    status = {}
    for key, row in before.items():
        health = row["State"].get("Health", {}).get("Status", "none")
        status[key] = {"healthy": health=="healthy", "same_image": row["Image"]==image,
                       "voice_enabled": FLAG+"1" in row["Config"].get("Env", []),
                       "created_utc": row.get("Created","")[:19]+"Z",
                       "started_utc": row["State"].get("StartedAt","")[:19]+"Z"}
    same = {s: x["Id"] for s,x in before.items()} == {s:x["Id"] for s,x in service_map().items()}
    report = {"baseline_off": off_proof, "https": public, "worker_present_and_isolated": worker,
              "enrollment_present": present(control), "stack_services": status, 
              "container_ids_stable_this_check": same, "activation_window_events": event_summary(), "portainer": compare_portainer()}
    print("LEX_ACTIVATION_ROLLBACK_AUDIT", json.dumps(report, sort_keys=True), flush=True)


if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print("LEX_ACTIVATION_ROLLBACK_AUDIT_CONTROLLED_REFUSAL", type(e).__name__, flush=True)
        raise SystemExit(1) from None
