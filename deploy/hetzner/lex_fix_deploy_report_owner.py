"""One legacy release report, ownership only, with rollback on failed verification."""
import os
from pathlib import Path
import stat
import sys
import tempfile

PARTS = ("backup", "fascicoli-list-query-20261016")
NAME = "deploy-report.jsonl"
WEB = (100, 101)
D = os.O_DIRECTORY | os.O_NOFOLLOW
F = os.O_NOFOLLOW | os.O_NONBLOCK

def stable(i):
    return i.st_dev, i.st_ino, i.st_nlink, i.st_mode, i.st_size, i.st_mtime_ns

def can_open(directory, expected):
    child = os.fork()
    if child == 0:
        try:
            os.setgroups([])
            os.setgid(WEB[1])
            os.setuid(WEB[0])
            fd = os.open(NAME, os.O_APPEND | os.O_WRONLY | F, dir_fd=directory)
            succeeded = stable(os.fstat(fd)) == expected
            os.close(fd)
            os._exit(0 if succeeded else 1)
        except BaseException:
            os._exit(1)
    return os.waitpid(child, 0)[1] == 0

def repair(root, *, force_failure=False):
    stages = []
    f = None
    try:
        stages.append(os.open(root, D))
        for part in PARTS:
            stages.append(os.open(part, D, dir_fd=stages[-1]))
        fd = os.open(NAME, F | os.O_RDONLY, dir_fd=stages[-1])
        try:
            f = fd
            original = os.fstat(fd)
            if (not stat.S_ISREG(original.st_mode) or original.st_nlink != 1
                or (original.st_uid, original.st_gid) != (0, 0)
                or stat.S_IMODE(original.st_mode) != 0o644):
                raise ValueError("unexpected-report-metadata")
            if can_open(stages[-1], stable(original)):
                raise ValueError("report-already-writable")
            print("JOURNAL_BEFORE", original.st_dev, original.st_ino, original.st_uid,
                  original.st_gid, stat.S_IMODE(original.st_mode), flush=True)
            os.fchown(fd, *WEB)
            try:
                now = os.fstat(fd)
                named = os.stat(NAME, dir_fd=stages[-1], follow_symlinks=False)
                if force_failure or stable(now) != stable(original) or stable(named) != stable(original):
                    raise ValueError("post-check-inode-or-metadata-mismatch")
                if (now.st_uid, now.st_gid) != WEB or not can_open(stages[-1], stable(original)):
                    raise ValueError("web-append-open-not-verified")
                os.fsync(fd)
            except BaseException:
                os.fchown(fd, original.st_uid, original.st_gid)
                os.fsync(fd)
                print("JOURNAL_ROLLED_BACK", flush=True)
                raise
            print("LEX_REPORT_OWNER_FIXED_APPEND_OPEN_NO_CONTENT_CHANGE", flush=True)
        finally:
            os.close(fd)
    finally:
        for fd in reversed(stages):
            os.close(fd)

def fixture():
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        root.chmod(0o755)
        parent = root.joinpath(*PARTS)
        parent.mkdir(parents=True, mode=0o755)
        report = parent / NAME
        report.write_bytes(b"synthetic immutable content\n")
        report.chmod(0o644)
        try:
            repair(root, force_failure=True)
        except ValueError:
            assert report.stat().st_uid == 0
        else:
            raise AssertionError("rollback not exercised")
        repair(root)
        assert (report.stat().st_uid, report.stat().st_gid) == WEB
        assert report.read_bytes() == b"synthetic immutable content\n"
    print("LEX_REPORT_FIXTURE_OK")

try:
    if sys.argv[1:] == ["--fixture"]:
        fixture()
    elif sys.argv[1:] == []:
        assert os.geteuid() == 0
        repair("/data")
    else:
        raise ValueError("unknown-mode")
except Exception as error:
    print("LEX_REPORT_OWNER_REPAIR_REFUSED", type(error).__name__, flush=True)
    raise SystemExit(1) from None
