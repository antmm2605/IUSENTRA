"""Read-only, bounded checks of known IUSENTRA web storage roles."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import stat

UID, GID = 100, 101
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
R, W, X = os.R_OK, os.W_OK, os.X_OK


def safe(root, path):
    return path != root and path.is_relative_to(root) and path.resolve(strict=False) == path


def tenant_bases(root, rows):
    if not isinstance(rows, dict) or not 1 <= len(rows) <= 64:
        raise ValueError("registry-shape")
    bases = []
    for slug, row in rows.items():
        state = row.get("stato")
        if state in {"SOSPESO", "SCADUTO"}:
            continue
        if state not in {"ATTIVO", "TRIAL"} or not TOKEN.fullmatch(slug):
            raise ValueError("tenant-state")
        config = row.get("db_config") or {}
        key = row.get("storage_key") or config.get("directory_dati") or slug
        if not isinstance(key, str):
            raise ValueError("tenant-key")
        base = root / "tenants" / key if TOKEN.fullmatch(key) else Path(key)
        if base.parent != root / "tenants" or not safe(root, base) or base in bases:
            raise ValueError("tenant-storage-unverified")
        if not base.is_dir():
            raise ValueError("tenant-storage-absent")
        bases.append(base)
    if not bases:
        raise ValueError("no-active-scope")
    return bases


def requirements(base):
    items = [
        ("studio-storage-parent", base, W | X, "dir"),
        ("studio-sqlite", base / "studio.db", R | W, "file"),
        ("auth-parent", base / "auth", W | X, "dir"),
        ("auth-snapshot", base / "auth/utenti.json", R, "file"),
        ("auth-audit-snapshot", base / "auth/audit.json", R, "file"),
        ("fascicoli-mirror-parent", base / "fascicoli", W | X, "dir"),
    ]
    for suffix in ("-wal", "-shm"):
        marker = base / ("studio.db" + suffix)
        if os.path.lexists(marker):
            items.append(("sqlite-sidecar", marker, R | W, "file"))
    # Calendar can be SQL-owned. A historical mirror must not be made writable
    # merely to satisfy the audit. If no owner marker exists, classify legacy.
    for domain, rel in (("agenda", "agenda/appuntamenti.json"), ("scadenziario", "scadenziario/scadenze.json")):
        source = base / rel
        owner = source.with_name(source.name + ".sql-owner")
        if os.path.lexists(owner):
            items.append((domain + "-sql-owner", owner, R, "file"))
        else:
            items.append((domain + "-legacy-parent", source.parent, W | X, "dir"))
    return items


def check(root, path, mode, kind):
    if not safe(root, path):
        return "unexpected-path"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "missing"
    except PermissionError:
        return "inaccessible-parent"
    if kind == "dir":
        if not stat.S_ISDIR(info.st_mode):
            return "unexpected-type"
        if info.st_mode & stat.S_ISVTX and info.st_uid != UID:
            return "sticky-review"
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return "unexpected-type"
    if os.access(path, mode):
        return "ready"
    if (info.st_uid, info.st_gid) == (0, 0):
        return "blocked-root-owned"
    return "blocked-other"


"""Non-recursive correction for the six active writers attested by live preflight."""
from collections import Counter
import json
import os
from pathlib import Path
import stat
import time

UID, GID = 100, 101
EXPECTED = Counter({
    "studio-storage-parent": 1, "studio-sqlite": 1, "sqlite-sidecar": 2,
    "auth-parent": 1, "fascicoli-mirror-parent": 1,
})
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def open_exact(root, path, kind):
    fd = os.open(root, DIR_FLAGS)
    try:
        parts = path.relative_to(root).parts
        if not parts or any(part in ('', '.', '..') for part in parts):
            raise ValueError("invalid-target")
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            flags = DIR_FLAGS if not last or kind == "dir" else (
                os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
            nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        result, fd = fd, -1
        return result
    finally:
        if fd >= 0:
            os.close(fd)


def metadata(fd):
    s = os.fstat(fd)
    return (s.st_dev, s.st_ino, s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode))


def verify_candidate(fd, kind, expected_root_dev):
    s = os.fstat(fd)
    mode = stat.S_IMODE(s.st_mode)
    stable = s.st_dev == expected_root_dev and (s.st_uid, s.st_gid) == (0, 0)
    if kind == 'dir':
        stable = stable and stat.S_ISDIR(s.st_mode) and mode in (0o750, 0o755)
    else:
        stable = stable and stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and mode in (0o640, 0o644)
    if not stable or any(x.startswith("system.posix_acl_") or x == "security.capability"
                         for x in os.listxattr(fd)):
        raise ValueError("unsupported-metadata")
    return metadata(fd)


def verify_name(root, path, kind, expected):
    probe = open_exact(root, path, kind)
    try:
        if metadata(probe) != expected:
            raise ValueError("inode-or-permissions-changed")
    finally:
        os.close(probe)


def apply(root, selections, rollback, verify):
    if Counter(role for role, _, _ in selections) != EXPECTED:
        raise ValueError("exact-scope-mismatch")
    fds = []
    changed = []
    try:
        for role, path, kind in selections:
            fd = open_exact(root, path, kind)
            try:
                before = verify_candidate(fd, kind, root.stat().st_dev)
            except BaseException:
                os.close(fd)
                raise
            fds.append((role, path, kind, fd, before))
        if len({old[:2] for _, _, _, _, old in fds}) != len(fds):
            raise ValueError("duplicate-inodes")
        entries = [dict(role=role, path=str(path.relative_to(root)), old=old,
                        new=(old[0], old[1], UID, GID, old[4]))
                   for role, path, _, _, old in fds]
        file_flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_EXCL | os.O_CREAT | os.O_CLOEXEC
        with os.fdopen(os.open(rollback, file_flags, 0o600), 'w') as stream:
            json.dump(entries, stream)
            stream.flush()
            os.fsync(stream.fileno())
        parent_fd = os.open(rollback.parent, DIR_FLAGS)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
        for role, path, kind, fd, before in fds:
            verify_name(root, path, kind, before)
            os.fchown(fd, UID, GID)
            changed.append((fd, before))
            verify_name(root, path, kind, (*before[:2], UID, GID, before[4]))
        if not verify():
            raise ValueError("post-check-failed")
        return len(changed)
    except BaseException:
        rollback_failed = False
        for fd, before in reversed(changed):
            try:
                os.fchown(fd, before[2], before[3])
                if metadata(fd) != before:
                    rollback_failed = True
            except OSError:
                rollback_failed = True
        if changed:
            print("LEX_CHOWN_ROLLBACK", "review-needed" if rollback_failed else "verified")
        if rollback_failed:
            raise RuntimeError("rollback-verification-failed") from None
        raise
    finally:
        for _, _, _, fd, _ in fds:
            os.close(fd)


def as_app_report(root, checks):
    pid = os.fork()
    if pid == 0:
        try:
            os.setgroups([])
            os.setgid(GID)
            os.setuid(UID)
            ok = all(check(root, path, mask, kind) == "ready" for _, path, mask, kind in checks)
        except BaseException:
            ok = False
        os._exit(0 if ok else 1)
    return os.waitpid(pid, 0)[1] == 0


def plan(root, rows):
    bases = tenant_bases(root, rows)
    checks = [(base, item) for base in bases for item in requirements(base)]
    pid_r, pid_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(pid_r)
        try:
            os.setgroups([])
            os.setgid(GID)
            os.setuid(UID)
            data = [check(root, path, mask, kind) for _, (_, path, mask, kind) in checks]
            with os.fdopen(pid_w, 'w') as pipe:
                json.dump(data, pipe)
        except BaseException:
            os._exit(1)
        os._exit(0)
    os.close(pid_w)
    with os.fdopen(pid_r) as pipe:
        outcomes = json.load(pipe)
    if os.waitpid(pid, 0)[1] or len(outcomes) != len(checks):
        raise ValueError("probe-incomplete")
    if any(v not in ('ready', 'blocked-root-owned') for v in outcomes):
        raise ValueError("unexpected-permission-class")
    blocked = [(base, (role, p, k)) for (base, (role, p, m, k)), status in zip(checks, outcomes)
               if status == 'blocked-root-owned' and m & os.W_OK]
    if sum(v != 'ready' for v in outcomes) != len(blocked):
        raise ValueError("read-only-target-blocked")
    if len({base for base, _ in blocked}) != 1:
        raise ValueError("affected-tenant-scope-changed")
    selected = [item for _, item in blocked]
    if Counter(role for role, _, _ in selected) != EXPECTED:
        raise ValueError("exact-scope-mismatch")
    all_checks = [item for _, item in checks]
    return selected, all_checks

if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as t:
        root = Path(t)
        root.chmod(0o755)
        b = root / "tenant"
        a, f = b / "auth", b / "fascicoli"
        a.mkdir(parents=True)
        f.mkdir()
        paths = {r: p for r,p in zip(('studio-db','wal','shm'),
                                      (b/'studio.db', b/'studio.db-wal', b/'studio.db-shm'))}
        for path in paths.values():
            path.write_bytes(b'untouched')
            path.chmod(0o644)
        untouched = a/'utenti.json'
        untouched.write_bytes(b'untouched')
        labels = [('studio-storage-parent', b, 'dir'), ('auth-parent', a, 'dir'),
                  ('fascicoli-mirror-parent', f, 'dir'),
                  ('studio-sqlite', paths['studio-db'], 'file'),
                  ('sqlite-sidecar', paths['wal'], 'file'),
                  ('sqlite-sidecar', paths['shm'], 'file')]
        originals = {p: p.stat() for _,p,_ in labels}
        try:
            apply(root, labels, root/'rollback-failed.json', lambda: False)
        except ValueError:
            pass
        else:
            raise AssertionError("post-check failure not detected")
        assert all(p.stat().st_uid == 0 for _,p,_ in labels)
        n = apply(root, labels, root/'rollback-ok.json', lambda: True)
        assert n == 6 and all((p.stat().st_uid,p.stat().st_gid)==(UID,GID) for _,p,_ in labels)
        assert all((p.stat().st_ino,p.stat().st_mode)==(s.st_ino,s.st_mode) for p,s in originals.items())
        assert untouched.stat().st_uid==0
        assert all(p.read_bytes()==b'untouched' for p in [untouched,*paths.values()])
        print('LEX_CHOWN_SYNTHETIC_SUCCESS_AND_ROLLBACK_OK')
