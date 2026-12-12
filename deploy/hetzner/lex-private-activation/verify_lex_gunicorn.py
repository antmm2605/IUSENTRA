"""Attest already serving Gunicorn processes; print only coarse counts."""
from pathlib import Path


def _is_gunicorn(cmdline: bytes) -> bool:
    for arg in cmdline.split(b"\0")[:3]:
        first = arg.split(b" ", 1)[0].rsplit(b"/", 1)[-1].lower()
        if first in {b"gunicorn", b"gunicorn:", b"gunicorn.py"}:
            return True
    return False


def inspect_serving_processes(proc: Path = Path("/proc")) -> tuple[int, int]:
    rows = {}
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if not _is_gunicorn((entry / "cmdline").read_bytes()[:4096]):
                continue
            status = dict(line.split(":", 1) for line in (entry / "status").read_text().splitlines()
                          if ":" in line)
            if status["State"].split()[0] in {"X", "Z"}:
                continue
            values = tuple(tuple(int(n) for n in status[key].split()) for key in ("Uid", "Gid"))
            rows[int(entry.name)] = (int(status["PPid"]), values)
        except (FileNotFoundError, ProcessLookupError):
            continue
    masters = {pid for pid, (parent, _) in rows.items() if parent not in rows}
    workers = {pid for pid, (parent, _) in rows.items() if parent in masters}
    if len(masters) != 1 or not workers or len(rows) != len(masters | workers):
        raise SystemExit("LEX_GUNICORN_MASTER_WORKERS_NOT_VERIFIED")
    if any(values != ((100,) * 4, (101,) * 4) for _, values in rows.values()):
        raise SystemExit("LEX_GUNICORN_UNEXPECTED_IDENTITY")
    return len(masters), len(workers)


if __name__ == "__main__":
    master, workers = inspect_serving_processes()
    print(f"LEX_GUNICORN_SERVING_UID_VERIFIED masters={master} workers={workers} uid=100 gid=101")
