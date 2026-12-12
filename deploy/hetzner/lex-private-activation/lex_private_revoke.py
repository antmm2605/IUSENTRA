"""Revoke only the exact, verified pilot grant created by this transaction."""
import os
import stat

_NAME = "enrollment.json"


def identify(control_fd, uid, gid):
    directory = os.fstat(control_fd)
    if (directory.st_uid, directory.st_gid, stat.S_IMODE(directory.st_mode)) != (uid, gid, 0o700):
        raise ValueError("unverified-control-directory")
    fd = os.open(_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=control_fd)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (
            info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)
        ) != (uid, gid, 0o600) or not 1 <= info.st_size <= 1024:
            raise ValueError("unverified-grant-object")
        verified = f.read(1025)
        if len(verified) != info.st_size:
            raise ValueError("unstable-grant-size")
    return (info.st_dev, info.st_ino, info.st_ctime_ns, verified)


def revoke_created_grant(control_fd, uid, gid, expected):
    try:
        actual = identify(control_fd, uid, gid)
    except FileNotFoundError:
        return False
    if actual != expected:
        raise ValueError("grant-changed-no-deletion")
    # Call under the same operator lock as enrollment. Recheck the directory
    # entry itself before unlink; never follow a link or delete a replacement.
    current = os.stat(_NAME, dir_fd=control_fd, follow_symlinks=False)
    if (current.st_dev, current.st_ino, current.st_ctime_ns) != expected[:3]:
        raise ValueError("grant-changed-no-deletion")
    os.unlink(_NAME, dir_fd=control_fd)
    os.fsync(control_fd)
    return True
