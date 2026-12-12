"""Arm only the exact deferred voice release config; never create a grant or restart."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tempfile

BASE = "1e73d207feb40579a6df6452645cd84103567164"
CANDIDATE = "23c5183b63e2893fd085254939541b9d54af09bd"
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


def digest(data):
    return hashlib.sha256(data).hexdigest()


def block(data):
    if data and (not data.endswith(b"\n") or data.rstrip(b"\n").endswith(b"\\")):
        raise ValueError("configuration has no safe append boundary")
    lines = ["", "# Lex web-only deferred pilot; prior file sha256=" + digest(data)]
    lines.extend(key + "=" + value for key, value in PAIR.items())
    lines.extend(["# End Lex web-only deferred pilot " + CANDIDATE, ""])
    return "\n".join(lines).encode()


def prior_payload(data):
    i = data.rfind(b"\n# Lex web-only deferred pilot; prior file sha256=")
    if i < 0 or data[i:] != block(data[:i]):
        raise ValueError("exact original bytes cannot be reconstructed")
    return data[:i]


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


def install_payload(path, old, baseline, attrs, updated):
    fd, filename = tempfile.mkstemp(prefix=".lex-public-catalogue-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchown(f.fileno(), baseline.st_uid, baseline.st_gid)
            os.fchmod(f.fileno(), stat.S_IMODE(baseline.st_mode))
            for key, value in attrs.items():
                os.setxattr(f.fileno(), key, value)
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        run("bash", "-n", filename)
        actual, st, x = open_config(path)
        keys = "st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_mtime_ns", "st_ctime_ns"
        if (actual != old or x != attrs
                or any(getattr(st, k) != getattr(baseline, k) for k in keys)):
            raise RuntimeError("configuration changed under the standard deploy lock")
        os.replace(filename, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(filename).unlink(missing_ok=True)


def main():
    if os.geteuid() != 0:
        raise RuntimeError("run as operator under the standard deploy lock")
    before = app()
    check_ready()
    prove_generation()
    original, st, x = open_config(ENV)
    validate_config(original)
    target = original + block(original)
    validate_config(target, True)
    if prior_payload(target) != original:
        raise RuntimeError("rollback cannot reconstruct original bytes")
    if app() != before:
        raise RuntimeError("application identity changed before staging")
    try:
        install_payload(ENV, original, st, x, target)
        current, staged_st, staged_x = open_config(ENV)
        if current != target or staged_x != x or app() != before:
            raise RuntimeError("staged state differs or app identity changed")
        check_ready()
    except Exception:
        current, staged_st, staged_x = open_config(ENV)
        if current == target and staged_x == x:
            install_payload(ENV, current, staged_st, staged_x, prior_payload(current))
        raise
    print("LEX_DEFERRED_CONFIG_STAGED_NO_GRANT_NO_RESTART", CANDIDATE, flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("LEX_DEFERRED_CONFIG_REFUSED_OR_ROLLED_BACK; no unscoped values logged")
