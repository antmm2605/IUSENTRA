"""Generate one isolated Docker worker invocation, without executing it."""
import os
from pathlib import Path
import re
import stat

_NAME = "lex-voice-private"
_DST = "/run/iusentra-lex-voice"
_EXPECTED = Path("/opt/iusentra/lex-voice-private/socket")


def build_worker_args(image_id, socket_dir, *, expected_dir=_EXPECTED):
    if not isinstance(image_id, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError("unverified immutable image identity")
    socket_dir = Path(socket_dir)
    if socket_dir != expected_dir or socket_dir.resolve(strict=True) != socket_dir:
        raise ValueError("socket directory outside explicit scope")
    info = socket_dir.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 100 or info.st_gid != 101
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("socket directory not privately owned")
    if any(socket_dir.iterdir()):
        raise ValueError("socket directory is not empty")
    return [
        "docker", "run", "--detach", "--name", _NAME, "--pull=never", "--init",
        "--user", "100:101", "--network", "none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true", "--restart=no",
        "--cpus=2", "--memory=2g", "--pids-limit=192",
        "--env", "HOME=/tmp", "--env", "OMP_NUM_THREADS=2",
        "--env", "OPENBLAS_NUM_THREADS=1",
        "--env", f"LEX_VOICE_AUDIO_SOCKET={_DST}/speech.sock",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--mount", f"type=bind,source={socket_dir},target={_DST}",
        image_id, "python", "/app/audio_ipc.py"
    ]
