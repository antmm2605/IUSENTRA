"""Read the Portainer pilot control from two dedicated read-only binds."""

from __future__ import annotations

import os
from pathlib import Path
import stat

HOST_DEMO_ROOT = Path("/run/iusentra-lex-voice-private")
ENROLLMENT_FILE = HOST_DEMO_ROOT / "control" / "enrollment.json"
WORKER_SOCKET = HOST_DEMO_ROOT / "socket" / "speech.sock"


def _private_directory(path: Path, uid: int) -> bool:
    info = path.lstat()
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == uid
            and stat.S_IMODE(info.st_mode) == 0o700)


def read_enrollment(path: Path, uid: int) -> str:
    """Fail closed on root, symlinks, overbroad permissions, and nonregular input."""
    if uid <= 0 or not hasattr(os, "O_NOFOLLOW"):
        return ""
    try:
        if not _private_directory(path.parent, uid):
            return ""
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        with os.fdopen(os.open(path, flags), "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                    or not 1 <= info.st_size <= 1024):
                return ""
            raw = handle.read(1025)
            if len(raw) != info.st_size or len(raw) > 1024:
                return ""
        return raw.decode("utf-8")
    except (OSError, UnicodeError):
        return ""


def private_socket_ready(path: Path, uid: int, *, allow_root: bool = False) -> bool:
    """Socket del processo audio: cartella 0700 e socket 0600 dello stesso utente dell'applicazione.

    L'utente root è rifiutato (in produzione l'applicazione non gira mai come root). ``allow_root`` vale solo
    per l'installazione sul PC dello studio, dove il container gira come root: lo chiede esplicitamente chi
    chiama (``web/services/lex_colloquio_audio.py`` con ``IUSENTRA_LEX_VOICE_LOCAL_ROOT=1``) e i controlli su
    proprietario e permessi restano identici. La prova privata non lo usa mai.
    """
    if uid < 0 or (uid == 0 and not allow_root):
        return False
    try:
        info = path.lstat()
        return (_private_directory(path.parent, uid)
                and stat.S_ISSOCK(info.st_mode) and info.st_uid == uid
                and stat.S_IMODE(info.st_mode) == 0o600)
    except OSError:
        return False
