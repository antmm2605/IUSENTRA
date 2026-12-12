"""Read-only validation of the already staged flags and accepted release."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess

BASE = "af6d62bd6ee2d35d9cc45f84576627a42ab2b2a3"
CANDIDATE = "9d06525a9f910d68d4e925fc80025d69a0b991b6"
SEAL = "1b15bba9e900938972cc9efe48e533c2e70245e57af98f808175f79b629f5a1d"
GEN = "/data/normativa/.lex-read-catalogue/gen-" + SEAL[:20]
LIB = "/data/normativa/biblioteca-20261030-1cd5fa4a/codici_leggi.sqlite"
ENV = Path("/opt/iusentra/.env.hetzner")
CATALOGUE_VALUES = {
    "IUSENTRA_WEB_NORMATTIVA_DB": GEN + "/normattiva.sqlite",
    "IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR": GEN + "/vettori_normattiva",
}
PAIR = {"IUSENTRA_WEB_LEX_PRIVATE_DEMO":"1", "IUSENTRA_WEB_LEX_PRIVATE_DEMO_DEFERRED":"1"}
CONTROL = Path("/opt/iusentra/lex-voice-private/control/enrollment.json")
EXPECTED_IMAGE = "iusentra-app:" + BASE
MAX_SIZE = 1024 * 1024


def run(*a, body=None):
    return subprocess.check_output(a, input=body, stderr=subprocess.DEVNULL,
                                   text=True, timeout=25).strip()


def app():
    info = run("docker", "inspect", "-f",
               "{{.Id}} {{.State.Health.Status}} {{.Config.Image}} {{.Config.User}}",
               "iusentra-app").split()
    if len(info) != 4 or info[1:] != ["healthy", EXPECTED_IMAGE, "100:101"]:
        raise RuntimeError("original application is not the expected healthy baseline")
    return info[0]


def check_ready():
    run("curl", "-fsS", "--max-time", "10", "--proto", "=https",
        "-o", "/dev/null", "https://app.iusentra.it/api/pronto")
    if os.path.lexists(CONTROL):
        raise RuntimeError("no prior enrollment may exist")


def prove_generation():
    code = """import os, sqlite3, sys
from pathlib import Path
from hashlib import sha256
gen=Path(sys.argv[1])
db=gen/"normattiva.sqlite"
lib=Path(sys.argv[2])
assert (os.geteuid(), os.getegid())==(100,101)
assert gen.resolve(strict=True)==gen and not os.access(gen,os.W_OK)
assert sha256((gen/"manifest.json").read_bytes()).hexdigest()==sys.argv[3]
assert all(not Path(str(db)+suffix).exists() for suffix in ("-wal","-shm","-journal"))
assert os.access(db,os.R_OK) and not os.access(db,os.W_OK)
assert all(os.access(gen/"vettori_normattiva"/name, os.R_OK)
           and not os.access(gen/"vettori_normattiva"/name,os.W_OK)
           for name in ("meta.json","vettori.i8","scale.f32","ids.i64","impronte.u64"))
assert os.getenv("PCT_CODICI_LEGGI_DB")==str(lib) and os.access(lib,os.R_OK)
with sqlite3.connect(db.as_uri()+"?mode=ro", uri=True) as conn:
    assert conn.execute("select 1 from normative_chunks limit 1").fetchone()==(1,)
"""
    run("docker", "exec", "-i", "--user", "100:101", "iusentra-app", "python",
        "-", GEN, LIB, SEAL, body=code)


def open_config(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1
                or s.st_uid != 0 or stat.S_IMODE(s.st_mode) != 0o600):
            raise RuntimeError("configuration is not the expected private file")
        data = f.read(MAX_SIZE + 1)
        if len(data) > MAX_SIZE or b"\x00" in data:
            raise RuntimeError("invalid configuration size or type")
        attrs = {key: os.getxattr(f.fileno(), key) for key in os.listxattr(f.fileno())}
    return data, s, attrs


def validate_config(data, already_staged=False):
    import re
    import shlex
    wanted = {"IUSENTRA_DEPLOY_DRIVER": "portainer", "IUSENTRA_WEB_UID_GID": "100:101",
              "PCT_CODICI_LEGGI_DB": LIB, **CATALOGUE_VALUES, **(PAIR if already_staged else {})}
    optional = {"IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT": "portainer-bind"}
    forbidden = {"IUSENTRA_LEX_PRIVATE_DEMO", "IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED",
                 "IUSENTRA_LEX_PRIVATE_DEMO_GRANT", "IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT"}
    seen = {}
    parser = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(.*)$")
    for line in data.decode().splitlines():
        m = parser.match(line)
        if m and m[1] in forbidden:
            raise ValueError("unscoped voice environment key refused")
        if not m or m[1] not in wanted.keys() | PAIR.keys() | optional.keys():
            continue
        if m[1] in seen or m[1] not in wanted.keys() | optional.keys():
            raise ValueError("existing or duplicate targeted configuration")
        seen[m[1]] = shlex.split(m[2], comments=True)
    if any(v != [optional[k]] for k, v in seen.items() if k in optional):
        raise ValueError("unexpected deferred transport")
    if {k:v for k,v in seen.items() if k not in optional} != {k: [v] for k, v in wanted.items()}:
        raise ValueError("scoped deployment settings do not match prerequisites")



def main():
    before = app()
    check_ready()
    prove_generation()
    original, st, x = open_config(ENV)
    validate_config(original, already_staged=True)
    again, state, attrs = open_config(ENV)
    if (again, state.st_ino, state.st_mtime_ns, attrs) != (original, st.st_ino, st.st_mtime_ns, x):
        raise RuntimeError("configuration changed under proof")
    if app() != before:
        raise RuntimeError("application identity changed under proof")
    check_ready()
    print("LEX_DEFERRED_EXISTING_CONFIG_VERIFIED_NO_GRANT_NO_RESTART", CANDIDATE, flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("LEX_DEFERRED_EXISTING_CONFIG_REFUSED; nothing changed")
