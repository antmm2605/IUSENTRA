"""Stage the pinned networkless Lex worker, without enrollment or web changes."""
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import time

BASE = Path("/opt/iusentra")
ROOT = BASE / "lex-voice-private"
WEB = "2100ef3bff8393406fb67fe429301a804c4467de"

def verify(condition):
    if not condition:
        raise ValueError("isolated_worker_guard_failed")

def docker(args, timeout=10):
    try:
        return subprocess.check_output(["docker", *args], timeout=timeout, stderr=subprocess.PIPE, text=True).strip()
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or "").lower()
        reason = next((name for name, tokens in {
            "unknown-flag": ("unknown flag", "unknown shorthand"),
            "image-not-found": ("no such image", "unable to find image", "image not found"),
            "container-name-in-use": ("already in use", "is already used"),
            "container-not-found": ("no such container", "is not running"),
            "socket-connection": ("connectionrefusederror", "socket", "brokenpipeerror"),
            "permission": ("permission denied", "permissionerror", "operation not permitted"),
            "audio-timeout": ("timeouterror", "timeout"),
            "audio-fixture-assertion": ("assertionerror",),
            "module-import": ("modulenotfounderror", "importerror"),
            "runtime-resource": ("no space left", "memory", "oom"),
            "oci-runtime": ("oci runtime", "failed to create task"),
            "command-usage": ("usage:",),
        }.items() if any(t in msg for t in tokens)), "unclassified")
        verb = args[0]
        if verb == "image":
            verb = "image-" + args[1]
        print("LEX_WORKER_DOCKER_FAILURE", verb, e.returncode, reason, flush=True)
        raise

def mode(path, owner, perms, *, is_dir=True):
    info = path.lstat()
    verify(((stat.S_ISDIR(info.st_mode) if is_dir else stat.S_ISSOCK(info.st_mode)))
           and (info.st_uid, info.st_gid) == owner and stat.S_IMODE(info.st_mode) == perms)

def stage(expected_fs, expected_process):
    verify(os.geteuid() == 0 and BASE.resolve(strict=True) == BASE)
    verify(all(re.fullmatch(r"[a-f0-9]{64}", s) for s in (expected_fs, expected_process)))
    with os.fdopen(os.open(BASE / "deploy.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ids = docker(["ps","-q","--filter","label=com.docker.compose.project=iusentra",
                      "--filter","label=com.docker.compose.service=app"]).splitlines()
        verify(len(ids) == 1)
        app = json.loads(docker(["inspect",ids[0]]))[0]
        verify(app["State"]["Health"]["Status"] == "healthy" and app["Config"]["User"] == "100:101"
               and app["Config"]["Image"] == "iusentra-app:" + WEB
               and "IUSENTRA_LEX_PRIVATE_DEMO=1" not in app["Config"].get("Env", [])
               and any(m["Source"] == str(BASE) and m["Destination"] == "/host/opt/iusentra"
                   and m["Type"] == "bind" and not m["RW"] for m in app["Mounts"]))
        verify(not docker(["ps","-aq","--filter","name=^/lex-voice-private$"]))
        verify(not os.path.lexists(ROOT))
        # The same verifier used by the exact worker artifact gate is inlined.
        verify(src_match and fs == expected_fs and config == expected_process)
        verify(docker(["image","inspect","-f","{{.Id}}",image_id]) == image_id)
        verify(int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                        if line.startswith("MemAvailable:"))) >= 5 * 1024 * 1024)
        control, sockdir = ROOT / "control", ROOT / "socket"
        marker = secrets.token_hex(16)
        owned = []
        try:
            ROOT.mkdir(mode=0o711)
            owned.append(ROOT)
            # Apply the exact mode only to the directory just created.
            ROOT.chmod(0o711)
            mode(ROOT, (0,0), 0o711)
            for path in (control, sockdir):
                path.mkdir(mode=0o700)
                owned.append(path)
                os.chown(path, 100,101)
                mode(path, (100,101), 0o700)
            args = build_worker_args(image_id, sockdir)
            args[2:2] = ["--label","it.iusentra.lex.private_stage=" + marker, "--env","PYTHONPATH=/app"]
            cid = docker(args[1:], timeout=30)
            verify(re.fullmatch(r"[a-f0-9]{64}", cid))
            row = json.loads(docker(["inspect",cid]))[0]
            host, cfg = row["HostConfig"], row["Config"]
            verify(row["Image"] == image_id and cfg["User"] == "100:101"
                   and host["NetworkMode"] == "none" and host["ReadonlyRootfs"]
                   and not host["Privileged"] and host["CapDrop"] == ["ALL"]
                   and host["SecurityOpt"] == ["no-new-privileges:true"]
                   and not host.get("PortBindings") and host["Memory"] == 2 * 1024**3)
            visible = [m for m in row["Mounts"] if not (m["Type"] == "tmpfs" and m["Destination"] == "/tmp")]
            verify(len(visible) == 1 and visible[0]["Source"] == str(sockdir)
                   and visible[0]["Destination"] == "/run/iusentra-lex-voice"
                   and visible[0]["Type"] == "bind" and visible[0]["RW"]
                   and set(host.get("Tmpfs") or {}) == {"/tmp"})
            for i in range(36):
                if os.path.lexists(sockdir / "speech.sock"):
                    mode(sockdir / "speech.sock", (100,101), 0o600, is_dir=False)
                    break
                verify(docker(["inspect","-f","{{.State.Running}}",cid]) == "true")
                time.sleep(2)
            else:
                raise TimeoutError("socket_not_ready")
            probe = """import io, os, wave
import numpy as np
from experiments.lex_voice.audio_ipc import AudioClient
from pathlib import Path
assert (os.geteuid(), os.getegid()) == (100, 101)
client = AudioClient(Path('/host/opt/iusentra/lex-voice-private/socket/speech.sock'))
audio = client.synthesize('Quando ho la prossima udienza?')
assert audio[:4] == b'RIFF' and len(audio) > 1024
with wave.open(io.BytesIO(audio), 'rb') as wav:
    assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
    data = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2')
    rate = wav.getframerate()
points = np.arange(int(len(data) * 16000 / rate)) * rate / 16000
pcm = np.interp(points, np.arange(len(data)), data).astype('<i2')
output = io.BytesIO()
with wave.open(output, 'wb') as wav:
    wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
    wav.writeframes(pcm.tobytes())
assert 'udienza' in client.transcribe(output.getvalue()).casefold()
print('LEX_STAGED_NATIVE_APP_SOCKET_FIXTURE_OK')
"""
            try:
                verify(docker(["exec", ids[0], "python", "-c", probe], timeout=85)
                       == "LEX_STAGED_NATIVE_APP_SOCKET_FIXTURE_OK")
            except subprocess.CalledProcessError:
                diag = """import errno,os,socket,stat
from pathlib import Path
paths=['/host','/host/opt','/host/opt/iusentra','/host/opt/iusentra/lex-voice-private',
       '/host/opt/iusentra/lex-voice-private/socket','/host/opt/iusentra/lex-voice-private/socket/speech.sock']
print('LEX_SOCKET_PROBE_RUNTIME_UID',os.geteuid(),os.getegid())
for i,p in enumerate(paths):
    try:
        info=Path(p).lstat()
        print('LEX_SOCKET_PATH_METADATA',i,oct(stat.S_IMODE(info.st_mode)),info.st_uid,info.st_gid,
              os.access(p,os.X_OK if i<5 else os.W_OK))
    except OSError as e: print('LEX_SOCKET_PATH_REFUSED',i,errno.errorcode.get(e.errno,'unknown'))
s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
s.settimeout(2)
try:
    s.connect(paths[-1])
    print('LEX_SOCKET_CONNECT_OK')
except OSError as e:
    print('LEX_SOCKET_CONNECT_REFUSED',errno.errorcode.get(e.errno,'unknown'))
finally: s.close()
"""
                print(docker(["exec",ids[0],"python","-c",diag],timeout=12),flush=True)
                raise
            print("LEX_HOST_ISOLATED_WORKER_SOCKET_READY_NO_ENROLLMENT", flush=True)
        except BaseException:
            try:
                own_id = docker(["ps","-aq","--filter","name=^/lex-voice-private$",
                                "--filter","label=it.iusentra.lex.private_stage=" + marker])
                if re.fullmatch(r"[a-f0-9]{12,64}", own_id):
                    docker(["rm","-f",own_id])
                if sockdir in owned:
                    socket = sockdir / "speech.sock"
                    if os.path.lexists(socket):
                        mode(socket, (100,101), 0o600, is_dir=False)
                        socket.unlink()
                for path in reversed(owned):
                    path.rmdir()
            except Exception:
                print("LEX_WORKER_STAGING_CLEANUP_NEEDS_REVIEW", flush=True)
            raise

if __name__ == "__main__":
    import sys
    try:
        stage(*sys.argv[1:])
    except Exception as error:
        print("LEX_WORKER_STAGING_REFUSED", type(error).__name__, flush=True)
        raise SystemExit(1) from None
