"""Provision the narrow read-only Lex bind sources without enabling the pilot."""
from pathlib import Path
import os
import stat

FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
HOME = Path("/opt/iusentra")


def _exact(parent_fd: int, name: str, mode: int, uid: int, gid: int) -> int:
    try:
        os.mkdir(name, mode=mode, dir_fd=parent_fd)
        created = True
    except FileExistsError:
        created = False
    fd = os.open(name, FLAGS, dir_fd=parent_fd)
    try:
        if created:
            os.fchown(fd, uid, gid)
            os.fchmod(fd, mode)
        info = os.fstat(fd)
        current = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if ((info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)
                or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (uid, gid, mode)):
            raise ValueError("Unexpected Lex private bind directory")
        return fd
    except BaseException:
        os.close(fd)
        raise


def prepare(home: Path, web_identity: tuple[int, int] = (100, 101)) -> None:
    if os.geteuid() != 0 or home.resolve(strict=True) != home:
        raise ValueError("Verified Lex bind preparation needs local host root")
    parent = os.open(home, FLAGS)
    try:
        root = _exact(parent, "lex-voice-private", 0o711, 0, 0)
        try:
            for leaf in ("control", "socket"):
                os.close(_exact(root, leaf, 0o700, *web_identity))
        finally:
            os.close(root)
    finally:
        os.close(parent)


if __name__ == "__main__":
    prepare(HOME)
    print("LEX_DEDICATED_READ_ONLY_BIND_SOURCES_READY")
