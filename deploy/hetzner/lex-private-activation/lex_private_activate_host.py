"""One-account synthetic pilot on the exact live Portainer release."""
import fcntl, hashlib, json, os, re, runpy, signal, stat, subprocess, sys, tempfile, time
from pathlib import Path
from lex_private_activation_gate import REVISION, SERVICES, must, stack_fingerprint, verify_services
from lex_private_portainer_transaction import stage
from lex_private_revoke import identify, revoke_created_grant
from prepare_enrollment import VerifiedActor, prepare_enrollment

HOME=Path("/opt/iusentra")
ROOT=HOME/"lex-voice-private"
REPO=HOME/"repo"
HERE=Path(__file__).parent
IMAGE="iusentra-app:"+REVISION

def call(args, *, source=None, timeout=15):
    return subprocess.check_output(args, input=source, text=True, timeout=timeout, stderr=subprocess.DEVNULL).strip()

def inspect(name):
    rows=json.loads(call(["docker","inspect",name]))
    must(len(rows)==1,"container-ambiguous")
    return rows[0]

def service_map():
    result={}
    for service in SERVICES:
        ids=call(["docker","ps","-q","--filter","label=com.docker.compose.project=iusentra",
                  "--filter","label=com.docker.compose.service="+service]).splitlines()
        must(len(ids)==1,"expected-service-count")
        result[service]=inspect(ids[0])
    return result

def worker_proof(expected=None):
    row=inspect("lex-voice-private")
    host,cfg=row["HostConfig"],row["Config"]
    mounts=[m for m in row["Mounts"] if not (m["Type"]=="tmpfs" and m["Destination"]=="/tmp")]
    image=cfg.get("Image","")
    stage_label=cfg.get("Labels",{}).get("it.iusentra.lex.private_stage","")
    must(row["State"]["Running"] and cfg["User"]=="100:101" and host["ReadonlyRootfs"]
         and host["NetworkMode"]=="none" and set(host["CapDrop"] or [])=={"ALL"}
         and not host.get("Privileged") and not host.get("PortBindings") and set(host.get("Tmpfs") or {})=={"/tmp"}
         and any(opt.startswith("no-new-privileges") for opt in host.get("SecurityOpt",[]))
         and re.fullmatch(r"[a-f0-9]{32}",stage_label)
         and (image=="iusentra-lex-voice-private:40df13b0f955" or image==row["Image"])
         and len(mounts)==1 and mounts[0]["Type"]=="bind"
         and mounts[0]["Source"]==str(ROOT/"socket") and mounts[0]["Destination"]=="/run/iusentra-lex-voice",
         "isolated-worker-not-verified")
    must(expected is None or row["Id"]==expected,"worker-replaced")
    return row["Id"]

def probe_url(path):
    value=call(["curl","-sS","--max-time","8","--proto","=https","-D","-","-o","/dev/null",
                "https://app.iusentra.it"+path])
    lines=value.splitlines()
    must(lines and len(lines)<60,"https-missing")
    return int(lines[0].split()[1]), value

def public_proof():
    health,_=probe_url("/api/pronto")
    login,login_headers=probe_url("/login")
    route,route_headers=probe_url("/lex-operativo")
    private,private_headers=probe_url("/api/assistente/voce-demo/stato?case=demo-lex-voce")
    redir=lambda v: bool(re.search(r"^location:\s*(https://app\.iusentra\.it)?/login(?:[?\s]|$)",v,re.I|re.M))
    must(health==200 and login==200 and re.search(r"^permissions-policy:.*microphone=\(self\)",login_headers,re.I|re.M)
         and route in {302,303} and redir(route_headers)
         and (private==404 or (private in {302,303} and redir(private_headers))),
         "public-https-gate")

def resolve_actor(app_id):
    resolver=(HERE/"resolve_pilot_actor.py").read_text() + "\n" + (HERE/"resolve_live_lex_actor.py").read_text()
    out=call(["docker","exec","-i",app_id,"python","-"],source=resolver)
    values=json.loads(out)
    must(type(values) is list and len(values)==2 and all(re.fullmatch(r"[a-zA-Z0-9_-]{1,120}",v) for v in values),"actor-scope")
    return VerifiedActor(*values)

def main():
    must(os.geteuid()==0 and HOME.resolve(strict=True)==HOME,"not-host-root")
    with os.fdopen(os.open(HOME/"deploy.lock",os.O_RDONLY|os.O_NOFOLLOW),"rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        git=["git","-C",str(REPO)]
        portainer="deploy/hetzner/portainer_deploy.py"
        must(call([*git,"rev-parse","HEAD"])==REVISION and not call([*git,"status","--porcelain","--",portainer]),
             "checkout-not-pinned")
        must(call([*git,"ls-remote","--refs","origin","refs/tags/iusentra-release-"+REVISION]).split()[0]==REVISION,
             "release-tag-mismatch")
        image=json.loads(call(["docker","image","inspect",IMAGE]))[0]
        must(image["Config"]["Labels"]["org.opencontainers.image.revision"]==REVISION,"image-attestation")
        baseline_services=service_map()
        verify_services(baseline_services,image["Id"],False)
        public_proof()
        worker=worker_proof()
        actor=resolve_actor(baseline_services["app"]["Id"])
        request=runpy.run_path(str(REPO/portainer))["request"]
        folder=HOME/"portainer"
        credential=folder/"admin-password"
        must(folder.resolve(strict=True)==folder,"credential-parent")
        fd=os.open(credential,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"r") as secret:
            s=os.fstat(secret.fileno())
            must(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_mode&0o077==0 and 1<=s.st_size<=4096,
                 "credential-scope")
            token=request("/auth",payload={"Username":"admin","Password":secret.read(4096).strip()})["jwt"]
        endpoints=[e["Id"] for e in request("/endpoints",token)
                   if e.get("URL")=="unix:///var/run/docker.sock" and e.get("Type")==1]
        must(len(endpoints)==1,"local-portainer-endpoint")
        endpoint=endpoints[0]
        stacks=[s for s in request("/stacks",token) if s.get("Name")=="iusentra" and s.get("EndpointId")==endpoint]
        must(len(stacks)==1,"local-stack-scope")
        stack_id=stacks[0]["Id"]
        def get(): return request(f"/stacks/{stack_id}",token)
        def verify_stack(s,env):
            must(stack_fingerprint(s,endpoint,env)==stack_id and s.get("EntryPoint") in (None,"deploy/hetzner/docker-compose.hetzner.yml"),"stack-changed")
        def put(payload):
            data=request(f"/stacks/{stack_id}/git/redeploy?endpointId={endpoint}",token,payload,"PUT")
            must((data.get("Id") or data.get("Stack",{}).get("Id"))==stack_id,"wrong-result-stack")
        state_dir=tempfile.mkdtemp(prefix="lex-pilot-rollback-",dir=folder)
        def save_baseline(baseline):
            # Private root-only host snapshot. No token, password or user metadata.
            path=Path(state_dir)/"baseline.json"
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"w") as f:
                json.dump({"endpoint":endpoint,"stack":stack_id,"revision":REVISION,"env":baseline,"worker":worker},f)
                f.flush(); os.fsync(f.fileno())
        control=ROOT/"control"
        control_fd=os.open(control,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        expiry=None
        def create_grant():
            nonlocal expiry
            expiry=prepare_enrollment(control,actor,100,101)
            identity=identify(control_fd,100,101)
            # Root-private receipt enables later exact expiry cleanup without recording identity fields.
            try:
                path=Path(state_dir)/"grant-receipt.json"
                fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,"w") as f:
                    json.dump({"inode":identity[:3], "sha256":hashlib.sha256(identity[3]).hexdigest(),
                               "expires":expiry.isoformat()},f)
                    f.flush(); os.fsync(f.fileno())
            except BaseException:
                revoke_created_grant(control_fd,100,101,identity)
                raise
            return identity
        def revoke_grant(grant):
            return revoke_created_grant(control_fd,100,101,grant)
        def verify_live(enabled):
            for _ in range(45):
                try:
                    current=service_map()
                    verify_services(current,image["Id"],enabled,previous=baseline_services)
                    break
                except Exception:
                    time.sleep(2)
            else: raise ValueError("unhealthy-or-nonscoped-stack")
            worker_proof(worker)
            public_proof()
            if enabled:
                proc=call(["docker","exec","-i",current["app"]["Id"],"python","-"],
                          source=(HERE/"verify_lex_gunicorn.py").read_text())
                must(proc.startswith("LEX_GUNICORN_SERVING_UID_VERIFIED"),"live-uid-gid")
                source=(HERE/"verify_live_lex_admission.py").read_text()
                # Pass actor metadata in a private host-to-container pipe, never Docker args or logs.
                control_source="import io,sys\nsys.stdin=io.StringIO("+repr(json.dumps([actor.tenant_slug,actor.native_id]))+")\n"+source
                marker=call(["docker","exec","-i",current["app"]["Id"],"python","-"],source=control_source)
                must(marker=="LEX_ACTUAL_GRANT_NATIVE_BLUEPRINT_AND_SOCKET_VERIFIED","admission-readiness")
        try:
            stage(baseline=get()["Env"],save_baseline=save_baseline,create_grant=create_grant,
                  revoke_grant=revoke_grant,put=put,get=get,verify_stack=verify_stack,verify_live=verify_live)
        finally:
            os.close(control_fd)
        print("LEX_PRIVATE_NATIVE_PILOT_READY_UNTIL",expiry.isoformat(),flush=True)

if __name__=="__main__":
    def interrupted(*_): raise RuntimeError("interrupted")
    signal.signal(signal.SIGTERM,interrupted)
    try: main()
    except Exception as error:
        # Never echo Portainer responses, child outputs, secrets or actor metadata.
        safe=str(error) if type(error) is ValueError and re.fullmatch(r"[a-z-]+",str(error)) else type(error).__name__
        print("LEX_PRIVATE_NATIVE_ACTIVATION_REFUSED",safe,flush=True)
        raise SystemExit(1) from None
